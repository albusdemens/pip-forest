"""Local HTTP/WebSocket control plane; simulation keeps its own clock."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import ClassVar

from fastapi import FastAPI, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse

from .commands import (
    STOP_REASONS,
    CommandError,
    Intent,
    Plan,
    RaonInterpreter,
    is_direct_stop,
    steps_for,
    yaw_from_quaternion,
)
from .motion import ActiveCommand, describe_step
from .navigation import Navigator
from .vision import CameraControl, CameraFrame, VisionError, VisionPipeline
from .voice import VoiceError, VoiceInput, read_wav

LOG = logging.getLogger(__name__)


class LocalClients:
    """Native loopback clients only. Refuse browser origins before accepting any data."""

    hosts: ClassVar = {"127.0.0.1", "localhost", "127.0.0.1:8765", "localhost:8765"}
    limits: ClassVar = {"/voice": 4_100_000, "/vision/frame": 360_000, "/command": 32_000}

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        if headers.get("host", "").lower() not in self.hosts or "origin" in headers:
            if kind == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            return await PlainTextResponse("Local clients only", 403)(scope, receive, send)
        if kind == "http" and scope["method"] == "POST":
            # Native clients send a length. Uvicorn enforces that length on the wire.
            # Block unbounded/chunked bodies before JSON or multipart parsing.
            length = headers.get("content-length", "")
            if "transfer-encoding" in headers or not length.isascii() or not length.isdigit():
                return await PlainTextResponse("Content-Length required", 411)(scope, receive, send)
            if len(length) > 9 or int(length) > self.limits.get(scope["path"], 4096):
                return await PlainTextResponse("Request too large", 413)(scope, receive, send)
        await self.app(scope, receive, send)


class TextCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)


class Runtime:
    def __init__(
        self,
        simulation,
        world: dict,
        vision: VisionPipeline | None = None,
        *,
        interpreter="Local",
        clock=time.monotonic,
    ):
        self.clock = clock
        self.simulation = simulation
        self.interpreter = interpreter
        self.world = world
        self.vision = vision
        self.navigator = Navigator(world)
        self.lock = threading.RLock()
        self.halt = threading.Event()
        self.thread = None
        self.epoch = 0
        self.active: ActiveCommand | None = None
        self.reset_requested = False
        self.snapshot = simulation.state()
        self.status = "Ready — standing"
        self.transcript = ""
        self.error = ""
        self.simulation_error = ""
        self.last_intent = None
        self.steps = 0
        self.overruns = 0

    def stop(self, status="Stopped") -> int:
        with self.lock:
            self.epoch += 1
            self.active = None
            self.status = status
            self.last_intent = None
            self.transcript = ""
            self.error = ""
            return self.epoch

    def _activate(self, steps, index):
        step = steps[index]
        if step.action == "stop":
            self.active = None
            self.status = STOP_REASONS.get(step.reason, "Stopped")
        else:
            self.active = ActiveCommand.start(
                steps, index, self.clock(), self.snapshot, self.navigator, self.vision
            )
            self.status = self.active.status
        self.last_intent = step.model_dump(exclude_none=True)

    def apply(self, command: Intent | Plan, epoch: int, transcript: str):
        with self.lock:
            if self.simulation_error:
                raise CommandError("Simulation is unavailable. Restart the service.")
            if epoch != self.epoch:
                raise CommandError("Command was cancelled by a newer instruction")
            if self.reset_requested:
                raise CommandError("Reset in progress. Try again in a moment.")
            steps = steps_for(command)
            self._activate(steps, 0)
            if (
                self.interpreter == "Raon"
                and steps[0].action == "stop"
                and not steps[0].reason
                and not is_direct_stop(transcript)
            ):
                self.status = "Raon chose Stop · no movement planned. Try a direction or place."
            self.transcript = transcript
            self.error = ""

    def context(self):
        with self.lock:
            return {
                "landmarks": self.world.get("landmarks", {}),
                "navigation": self.navigator.describe(
                    self.snapshot["position"], yaw_from_quaternion(self.snapshot["quaternion"])
                ),
                "vision": self.vision.state() if self.vision else {},
            }

    def state(self):
        with self.lock:
            active = self.active
            current = active.index + 1 if active else 0
            count = len(active.steps) if active else 0
            return {
                **self.snapshot,
                "state_timestamp": time.time(),
                "status": self.status,
                "transcript": self.transcript,
                "error": self.simulation_error or self.error,
                "simulation_running": bool(self.thread and self.thread.is_alive()),
                "intent": self.last_intent,
                "command_remaining": max(0, active.expires - self.clock()) if active else 0.0,
                "plan_step": current,
                "plan_length": count,
                "next_action": describe_step(active.steps[current]) if current < count else "",
                "route": active.route[:16] if active else [],
                "control_hz": 50,
                "interpreter": self.interpreter,
                "steps": self.steps,
                "overruns": self.overruns,
                "vision": self.vision.state()
                if self.vision
                else {"enabled": False, "fresh": False},
            }

    def _command(self):
        active = self.active
        if active is None:
            return [0.0, 0.0, 0.0]
        try:
            cmd = active.drive(self.snapshot, self.vision, self.clock())
            self.status = active.status
            if cmd is None:
                self.active = None
                if active.index + 1 < len(active.steps):
                    self._activate(active.steps, active.index + 1)
                return [0.0, 0.0, 0.0]
        except CommandError as exc:
            self.active = None
            self.status = f"Stopped · {exc}"
            return [0.0, 0.0, 0.0]
        position = self.snapshot["position"]
        heading = yaw_from_quaternion(self.snapshot["quaternion"])
        # Check the swept near-future path, including the current position.
        vx = math.cos(heading) * cmd[0] - math.sin(heading) * cmd[1]
        vy = math.sin(heading) * cmd[0] + math.cos(heading) * cmd[1]
        limit = self.world.get("size_m", 100) / 2 - 0.3
        for dt in (0.0, 0.25, 0.5, 0.75):
            x, y = position[0] + vx * dt, position[1] + vy * dt
            if max(abs(x), abs(y)) > limit or self.navigator.near_trunk(x, y):
                self.active = None
                self.status = "Stopped at an obstacle or forest boundary"
                return [0.0, 0.0, 0.0]
        return cmd

    def tick(self):
        with self.lock:
            if self.reset_requested:
                self.simulation.reset()
                self.snapshot = self.simulation.state()
                if self.vision:
                    self.vision.invalidate("Robot reset — waiting for a new camera image")
                self.reset_requested = False
                self.status = "Reset — standing"
            command = self._command()
        # Only this worker accesses MuJoCo. HTTP stop can update epoch immediately.
        self.simulation.step(command, dt=0.02)
        snapshot = self.simulation.state()
        with self.lock:
            self.snapshot = snapshot
            self.steps += 1
            if not snapshot.get("upright", True) and self.active:
                self.active = None
                self.status = "Lost balance — stopped; use Reset"

    def _run(self):
        deadline = time.monotonic()
        while not self.halt.is_set():
            try:
                self.tick()
            except Exception as exc:
                LOG.exception("Simulation failed")
                with self.lock:
                    self.active = None
                    self.simulation_error = str(exc)
                    self.status = "Simulation error — stopped"
                break
            deadline += 0.02
            delay = deadline - time.monotonic()
            if delay < -0.1:
                self.overruns += 1
                deadline = time.monotonic()
            self.halt.wait(max(0, delay))

    def start(self):
        self.thread = threading.Thread(target=self._run, name="microduck-physics", daemon=True)
        self.thread.start()

    def close(self):
        self.halt.set()
        if self.thread:
            self.thread.join(timeout=5)


def create_app(
    root: Path | str | None = None,
    *,
    simulation_factory=None,
    interpreter=None,
    voice=None,
    vision_model=None,
    world: dict | None = None,
) -> FastAPI:
    root = Path(root or Path(__file__).resolve().parents[2]).resolve()
    if world is None:
        world = json.loads((root / "godot" / "assets" / "world.json").read_text())
    if interpreter is None:
        interpreter = RaonInterpreter(root)
    if voice is None:
        voice = VoiceInput(root)

    @asynccontextmanager
    async def lifespan(app):
        factory = simulation_factory
        if factory is None:
            from .physics import Simulation

            factory = Simulation
        adapter_file = root / "artifacts" / "training" / "adapter.json"
        adapter = json.loads(adapter_file.read_text()) if adapter_file.exists() else None
        sim = await asyncio.to_thread(factory, world=world, adapter=adapter)
        vision = VisionPipeline(root, model=vision_model)
        runtime = Runtime(sim, world, vision, interpreter=getattr(interpreter, "name", "Custom"))
        app.state.capture_lock = asyncio.Lock()
        app.state.runtime = runtime
        app.state.pending = None
        app.state.voice_epoch = None
        app.state.viewers = 0
        app.state.vision = vision
        vision.start()
        runtime.start()
        try:
            yield
        finally:
            cancel_pending()
            await asyncio.to_thread(voice.cancel)
            await asyncio.to_thread(runtime.close)
            await asyncio.to_thread(vision.close)

    app = FastAPI(
        title="Pip Forest", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None
    )
    app.add_middleware(LocalClients)

    def cancel_pending():
        pending = app.state.pending
        if pending and not pending.done():
            pending.cancel()
        app.state.pending = None

    def begin(status):
        cancel_pending()
        return app.state.runtime.stop(status)

    async def cancel_capture():
        app.state.voice_epoch = None
        async with app.state.capture_lock:
            if voice.recording:
                await asyncio.to_thread(voice.cancel)

    def fail(exc, epoch):
        runtime = app.state.runtime
        with runtime.lock:
            if epoch == runtime.epoch:
                runtime.active = None
                runtime.error = str(exc)
                runtime.status = "Command rejected — stopped"
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    async def interpret(text, epoch):
        runtime = app.state.runtime
        if epoch != runtime.epoch:
            raise HTTPException(status_code=409, detail="Command cancelled")
        with runtime.lock:
            runtime.transcript = text
            runtime.status = (
                "Raon is interpreting…" if runtime.interpreter == "Raon" else "Reading command…"
            )
        # Every command receives the latest model-produced scene description.
        # The world animal manifest is never used to resolve visual targets.
        context = runtime.context()
        task = asyncio.create_task(interpreter.interpret(text, context))
        app.state.pending = task
        try:
            command = await task
            runtime.apply(command, epoch, text)
            steps = [s.model_dump(exclude_none=True) for s in steps_for(command)]
            return {
                "ok": "reason" not in steps[0],
                "transcript": text,
                "intent": steps[0],
                "steps": steps,
                "status": runtime.status,
            }
        except asyncio.CancelledError as exc:
            raise HTTPException(status_code=409, detail="Command cancelled") from exc
        except CommandError as exc:
            fail(exc, epoch)
        finally:
            if app.state.pending is task:
                app.state.pending = None

    async def transcribe(audio, epoch):
        if epoch != app.state.runtime.epoch:
            raise HTTPException(status_code=409, detail="Recording cancelled")
        try:
            text = await asyncio.to_thread(voice.transcribe, audio)
            return await interpret(text, epoch)
        except VoiceError as exc:
            fail(exc, epoch)

    @app.get("/health")
    async def health():
        state = app.state.runtime.state()
        return {
            "ok": not bool(state["error"]),
            "simulation_time": state["time"],
            "interpreter": state["interpreter"],
            "status": state["status"],
            "recording": voice.recording,
            "landmarks": list(world.get("landmarks", {})),
        }

    @app.get("/state")
    async def state():
        return app.state.runtime.state()

    @app.get("/vision")
    async def vision_state():
        return app.state.vision.state()

    @app.post("/vision/control")
    async def vision_control(payload: CameraControl):
        app.state.vision.control(payload.enabled)
        if not payload.enabled:
            runtime = app.state.runtime
            had_pending = app.state.pending is not None
            cancel_pending()
            with runtime.lock:
                # Off→on cannot revive an old text/voice approach decision.
                runtime.epoch += 1
                active = runtime.active
                if active and any(s.action == "approach" for s in active.steps[active.index :]):
                    runtime.active = None
                    runtime.status = "Camera disabled — visual approach plan stopped"
                elif had_pending or app.state.voice_epoch is not None:
                    runtime.status = "Camera disabled — pending command cancelled"
            await cancel_capture()
        return {"ok": True, "vision": app.state.vision.state()}

    @app.post("/vision/frame")
    async def vision_frame(payload: CameraFrame):
        try:
            runtime = app.state.runtime
            with runtime.lock:
                epoch = runtime.epoch
                generation = app.state.vision.generation_token()
            raw = await asyncio.to_thread(payload.decode)
            # Recheck the current epoch and clock after decoding, atomically
            # with enqueue. Reset also invalidates when the physical reset runs.
            with runtime.lock:
                if epoch != runtime.epoch or runtime.reset_requested:
                    raise VisionError("Camera observation was cancelled by a control change")
                app.state.vision.submit(
                    payload, runtime.snapshot["time"], image=raw, expected_generation=generation
                )
            return {"ok": True, "accepted_frame": payload.frame_id}
        except VisionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/command")
    async def command(payload: TextCommand):
        epoch = begin("Interpreting…")
        await cancel_capture()
        return await interpret(payload.text, epoch)

    @app.post("/stop")
    async def stop():
        begin("Stopped")
        await cancel_capture()
        return {"ok": True, "status": "Stopped"}

    @app.post("/reset")
    async def reset():
        begin("Resetting…")
        app.state.vision.invalidate("Robot reset — waiting for a new camera image")
        with app.state.runtime.lock:
            app.state.runtime.reset_requested = True
        await cancel_capture()
        return {"ok": True, "status": "Resetting"}

    @app.post("/voice/start")
    async def voice_start():
        epoch = begin("Listening… release Talk to send")
        try:
            async with app.state.capture_lock:
                if epoch != app.state.runtime.epoch:
                    raise HTTPException(status_code=409, detail="Recording cancelled")
                if voice.recording:
                    await asyncio.to_thread(voice.cancel)
                app.state.voice_epoch = None
                await asyncio.to_thread(voice.start)
                if epoch != app.state.runtime.epoch:
                    await asyncio.to_thread(voice.cancel)
                    raise HTTPException(status_code=409, detail="Recording cancelled")
                app.state.voice_epoch = epoch
            return {"ok": True, "recording": True, "max_seconds": voice.max_seconds}
        except VoiceError as exc:
            fail(exc, epoch)

    @app.post("/voice/stop")
    async def voice_stop():
        epoch = app.state.voice_epoch
        if epoch is None:
            raise HTTPException(status_code=409, detail="No active recording")
        app.state.voice_epoch = None
        try:
            async with app.state.capture_lock:
                if epoch != app.state.runtime.epoch:
                    raise HTTPException(status_code=409, detail="Recording cancelled")
                audio = await asyncio.to_thread(voice.finish)
            with app.state.runtime.lock:
                if epoch == app.state.runtime.epoch:
                    app.state.runtime.status = "Whisper is transcribing…"
            return await transcribe(audio, epoch)
        except VoiceError as exc:
            fail(exc, epoch)

    @app.post("/voice")
    async def voice_upload(file: UploadFile):
        epoch = begin("Whisper is transcribing…")
        try:
            await cancel_capture()
            raw = await file.read(4_000_001)
            if len(raw) > 4_000_000:
                raise VoiceError("Audio upload exceeds 4 MB")
            audio = await asyncio.to_thread(read_wav, raw)
            return await transcribe(audio, epoch)
        except VoiceError as exc:
            fail(exc, epoch)
        finally:
            await file.close()

    @app.websocket("/ws")
    async def websocket(ws: WebSocket):
        await ws.accept()
        app.state.viewers += 1
        with app.state.runtime.lock:
            if app.state.runtime.status == "Viewer disconnected — stopped":
                app.state.runtime.status = "Ready — standing"
        try:
            while True:
                async with asyncio.timeout(2.0):
                    await ws.send_json(app.state.runtime.state())
                await asyncio.sleep(0.02)
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass
        finally:
            app.state.viewers -= 1
            if app.state.viewers == 0:
                begin("Viewer disconnected — stopped")
                app.state.vision.invalidate("Viewer disconnected — waiting for camera")
                # The ASGI server may cancel a disconnected socket handler while
                # the recorder is still live. Let cleanup finish independently.
                await asyncio.shield(cancel_capture())

    return app
