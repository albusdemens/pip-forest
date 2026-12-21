"""Local HTTP/WebSocket control plane; simulation keeps its own clock."""

from __future__ import annotations

import asyncio
import heapq
import json
import logging
import math
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from fastapi import FastAPI, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse

from .commands import CommandError, Intent, RaonInterpreter, yaw_from_quaternion
from .vision import CameraControl, CameraFrame, VisionError, VisionPipeline, visual_target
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


class Navigator:
    """Conservative grid planner using the same trunks as MuJoCo and Godot."""

    def __init__(self, world: dict, resolution: float = 0.5):
        self.world = world
        self.resolution = resolution
        self.limit = int((world.get("size_m", 100) / 2 - 0.5) / resolution)
        self.blocked = set()
        self.tree_cells = {}
        for tree in world.get("trees", []):
            x, y = tree["x"], tree["y"]
            # Map each trunk's contact area into every 1 m cell it touches.
            # This keeps the 50 Hz swept checks exact without scanning the entire forest.
            margin = tree["radius"] + 0.18
            for i in range(math.floor(x - margin), math.floor(x + margin) + 1):
                for j in range(math.floor(y - margin), math.floor(y + margin) + 1):
                    self.tree_cells.setdefault((i, j), []).append((x, y, margin))
            radius = tree["radius"] + 0.25 + resolution * 0.71
            for ix in range(
                math.floor((x - radius) / resolution), math.ceil((x + radius) / resolution) + 1
            ):
                for iy in range(
                    math.floor((y - radius) / resolution), math.ceil((y + radius) / resolution) + 1
                ):
                    if math.hypot(ix * resolution - x, iy * resolution - y) < radius:
                        self.blocked.add((ix, iy))

    def near_trunk(self, x, y):
        nearby = self.tree_cells.get((math.floor(x), math.floor(y)), ())
        return any(math.hypot(x - tx, y - ty) < radius for tx, ty, radius in nearby)

    def free(self, p):
        return max(abs(p[0]), abs(p[1])) <= self.limit and p not in self.blocked

    def path(self, start, end):
        r = self.resolution
        source = (round(start[0] / r), round(start[1] / r))
        goal = (round(end[0] / r), round(end[1] / r))
        if not self.free(source) or not self.free(goal):
            raise CommandError("Destination or current position is too close to an obstacle")
        frontier = [(0.0, source)]
        costs, previous = {source: 0.0}, {}
        while frontier:
            _, current = heapq.heappop(frontier)
            if current == goal:
                route = [goal]
                while route[-1] != source:
                    route.append(previous[route[-1]])
                points = [(p[0] * r, p[1] * r) for p in reversed(route[:-1])]
                points.append(tuple(end))
                return points
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                nxt = (current[0] + dx, current[1] + dy)
                if not self.free(nxt):
                    continue
                if (
                    dx
                    and dy
                    and (
                        not self.free((current[0] + dx, current[1]))
                        or not self.free((current[0], current[1] + dy))
                    )
                ):
                    continue
                cost = costs[current] + math.hypot(dx, dy)
                if cost < costs.get(nxt, math.inf):
                    costs[nxt] = cost
                    previous[nxt] = current
                    h = math.hypot(goal[0] - nxt[0], goal[1] - nxt[1])
                    heapq.heappush(frontier, (cost + h, nxt))
        raise CommandError("No clear route to that destination")


@dataclass
class ActiveCommand:
    intent: Intent
    expires: float
    route: list
    target_position: list | None = None
    target_frame: int = -1


class Runtime:
    def __init__(
        self, simulation, world: dict, vision: VisionPipeline | None = None, *, interpreter="Local"
    ):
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
            self.error = ""
            return self.epoch

    def apply(self, intent: Intent, epoch: int, transcript: str):
        with self.lock:
            if self.simulation_error:
                raise CommandError("Simulation is unavailable; restart the service")
            if epoch != self.epoch:
                raise CommandError("Command was cancelled by a newer instruction")
            route = []
            target_position = None
            target_frame = -1
            if intent.action == "goto":
                route = self.navigator.path(
                    self.snapshot["position"], self.world["landmarks"][intent.target]
                )
            if intent.action == "approach":
                scene = self.vision.state() if self.vision else {}
                target = visual_target(scene, intent.target, self.snapshot["position"])
                if target is None:
                    raise CommandError(
                        f"No fresh camera view of a {intent.target}; enable the camera and look toward it"
                    )
                target_position = target["position"]
                target_frame = scene["frame_id"]
            self.transcript = transcript
            self.last_intent = intent.model_dump()
            if intent.action == "stop":
                self.active = None
                self.status = "Stopped"
            else:
                self.active = ActiveCommand(
                    intent, time.monotonic() + intent.duration, route, target_position, target_frame
                )
                self.status = f"{intent.action.capitalize()} {intent.target or ''}".strip()
            self.error = ""

    def state(self):
        with self.lock:
            return {
                **self.snapshot,
                "state_timestamp": time.time(),
                "status": self.status,
                "transcript": self.transcript,
                "error": self.simulation_error or self.error,
                "simulation_running": bool(self.thread and self.thread.is_alive()),
                "intent": self.last_intent,
                "command_remaining": max(0, self.active.expires - time.monotonic())
                if self.active
                else 0.0,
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
        if time.monotonic() >= active.expires:
            self.active = None
            self.status = "Command complete — standing"
            return [0.0, 0.0, 0.0]
        intent = active.intent
        position = self.snapshot["position"]
        heading = yaw_from_quaternion(self.snapshot["quaternion"])
        if intent.action == "approach":
            scene = self.vision.state() if self.vision else {}
            target = visual_target(scene, intent.target, position, active.target_position)
            if target is None:
                self.active = None
                self.status = f"{intent.target.capitalize()} is no longer visible — stopped"
                return [0.0, 0.0, 0.0]
            if scene["frame_id"] != active.target_frame:
                active.target_position = [
                    0.6 * new + 0.4 * old
                    for new, old in zip(target["position"], active.target_position, strict=True)
                ]
                active.target_frame = scene["frame_id"]
            destination = active.target_position
            distance = math.dist(position[:2], destination)
            if distance <= 0.65:
                self.active = None
                self.status = f"Near the {intent.target} — stopped at camera-estimated stand-off"
                return [0.0, 0.0, 0.0]
            angle = math.atan2(destination[1] - position[1], destination[0] - position[0]) - heading
            angle = math.atan2(math.sin(angle), math.cos(angle))
            if abs(angle) > 0.2:
                # The measured gait has a yaw-command deadband. Use the separately
                # calibrated stationary turn input while aligning to the visual ray.
                cmd = [0.0, 0.0, math.copysign(0.5, angle)]
            else:
                cmd = [0.15, 0.0, 0.0]
            self.status = f"Approaching {intent.target} · estimated {distance:.1f} m"
        elif intent.action == "goto":
            while active.route and math.dist(position[:2], active.route[0]) < 0.23:
                active.route.pop(0)
            if not active.route:
                self.active = None
                self.status = f"Arrived at {intent.target}"
                return [0.0, 0.0, 0.0]
            destination = active.route[0]
            angle = math.atan2(destination[1] - position[1], destination[0] - position[0]) - heading
            angle = math.atan2(math.sin(angle), math.cos(angle))
            cmd = [0.15 * max(0.0, math.cos(angle)), 0.0, max(-0.75, min(0.75, angle * 1.5))]
        else:
            cmd = [intent.vx, intent.vy, intent.yaw]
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
        context = {"landmarks": world.get("landmarks", {}), "vision": runtime.vision.state()}
        task = asyncio.create_task(interpreter.interpret(text, context))
        app.state.pending = task
        try:
            intent = await task
            runtime.apply(intent, epoch, text)
            return {"ok": True, "transcript": text, "intent": intent.model_dump()}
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
                if runtime.active and runtime.active.intent.action == "approach":
                    runtime.active = None
                    runtime.status = "Camera disabled — visual approach stopped"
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
