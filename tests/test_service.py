import asyncio
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from microduck.commands import CommandError, Intent
from microduck.service import Navigator, Runtime, create_app

WORLD = {"size_m": 100, "trees": [], "landmarks": {"clearing": [1, 0]}}


class FakeSimulation:
    def __init__(self, **kwargs):
        self.time = 0
        self.commands = []

    def step(self, command, dt=0.02):
        self.commands.append(command)
        self.time += dt

    def reset(self):
        self.time = 0

    def state(self):
        return {
            "time": self.time,
            "position": [0, 0, 0.12],
            "quaternion": [1, 0, 0, 0],
            "velocity": [0, 0, 0],
            "upright": True,
            "bodies": {},
        }


class FakeVoice:
    recording = False
    max_seconds = 20

    def cancel(self):
        self.recording = False


class ImmediateInterpreter:
    async def interpret(self, text, world):
        return Intent(action="walk", vx=0.15, duration=2)


def make_app(tmp_path, interpreter=None, voice=None):
    return create_app(
        tmp_path,
        world=WORLD,
        simulation_factory=FakeSimulation,
        interpreter=interpreter or ImmediateInterpreter(),
        voice=voice or FakeVoice(),
    )


async def test_command_executes_then_stop_clears_motion(tmp_path):
    app = make_app(tmp_path)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as c,
    ):
        result = await c.post("/command", json={"text": "forward"})
        assert result.status_code == 200
        assert app.state.runtime.active.intent.vx == 0.15
        assert (await c.post("/stop")).status_code == 200
        assert app.state.runtime.active is None
        assert (await c.get("/health")).json()["ok"]


async def test_stop_cancels_inflight_raon_and_delayed_result_cannot_restart(tmp_path):
    started, cancelled = asyncio.Event(), asyncio.Event()

    class SlowInterpreter:
        async def interpret(self, text, world):
            started.set()
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                cancelled.set()
                # Model adapters can suppress cancellation; epoch still vetoes result.
            return Intent(action="walk", vx=0.15)

    app = make_app(tmp_path, SlowInterpreter())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as c,
    ):
        pending = asyncio.create_task(c.post("/command", json={"text": "forward"}))
        await started.wait()
        assert (await c.post("/stop")).status_code == 200
        await cancelled.wait()
        result = await pending
        assert result.status_code in (409, 422)
        assert app.state.runtime.active is None
        assert app.state.runtime.status == "Stopped"


async def test_invalid_intent_keeps_robot_stopped_and_reports_error(tmp_path):
    class Invalid:
        async def interpret(self, text, world):
            raise CommandError("Bad JSON")

    app = make_app(tmp_path, Invalid())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as c,
    ):
        assert (await c.post("/command", json={"text": "forward"})).status_code == 422
        assert app.state.runtime.active is None
        assert (await c.get("/state")).json()["error"] == "Bad JSON"


def test_expiry_uses_wall_clock_even_if_simulation_is_slow():
    runtime = Runtime(FakeSimulation(), WORLD)
    runtime.apply(Intent(action="walk", vx=0.15), runtime.epoch, "forward")
    runtime.active.expires = time.monotonic() - 1
    runtime.tick()
    assert runtime.simulation.commands[-1] == [0, 0, 0]
    assert runtime.active is None


def test_boundary_and_trunks_prevent_motion():
    runtime = Runtime(FakeSimulation(), {**WORLD, "trees": [{"x": 0.2, "y": 0, "radius": 0.1}]})
    runtime.apply(Intent(action="walk", vx=0.3), runtime.epoch, "forward")
    runtime.tick()
    assert runtime.simulation.commands[-1] == [0, 0, 0]
    assert "obstacle" in runtime.status


def test_grid_routes_around_tree_and_rejects_outside_world():
    nav = Navigator({**WORLD, "trees": [{"x": 2, "y": 0, "radius": 0.5}]})
    route = nav.path([0, 0], [4, 0])
    assert any(abs(y) > 1 for x, y in route)
    assert route[-1] == (4, 0)
    with pytest.raises(CommandError):
        nav.path([0, 0], [60, 0])


async def test_audio_upload_validation_runs_before_model(tmp_path):
    app = make_app(tmp_path)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as c,
    ):
        result = await c.post("/voice", files={"file": ("bad.wav", b"bad", "audio/wav")})
        assert result.status_code == 422
        assert app.state.runtime.active is None


async def test_stop_while_whisper_runs_vetoes_delayed_transcription(tmp_path):
    started, release = threading.Event(), threading.Event()

    class SlowVoice(FakeVoice):
        def start(self):
            self.recording = True

        def finish(self):
            self.recording = False
            return b"fixture"

        def transcribe(self, audio):
            started.set()
            release.wait(timeout=2)
            return "walk forward"

    app = make_app(tmp_path, voice=SlowVoice())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as c,
    ):
        assert (await c.post("/voice/start")).status_code == 200
        pending = asyncio.create_task(c.post("/voice/stop"))
        await asyncio.to_thread(started.wait, 1)
        assert (await c.post("/stop")).status_code == 200
        release.set()
        assert (await pending).status_code == 409
        assert app.state.runtime.active is None
        assert app.state.runtime.status == "Stopped"


def test_viewer_disconnect_stops_current_command(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        with client.websocket_connect("ws://127.0.0.1:8765/ws") as socket:
            assert socket.receive_json()["control_hz"] == 50
            assert client.post("/command", json={"text": "forward"}).status_code == 200
            assert app.state.runtime.active is not None
        for _ in range(20):
            if app.state.runtime.active is None:
                break
            time.sleep(0.01)
        assert app.state.runtime.active is None


def test_simulation_failure_cannot_be_cleared_by_stop():
    runtime = Runtime(FakeSimulation(), WORLD)
    runtime.simulation_error = "Physics failed"
    runtime.stop()
    assert runtime.state()["error"] == "Physics failed"
    with pytest.raises(CommandError, match="unavailable"):
        runtime.apply(Intent(action="walk", vx=0.15), runtime.epoch, "forward")


def test_trunk_index_matches_direct_geometry_at_cell_boundaries():
    import math
    import random

    from microduck.world import generate_world

    world = generate_world()
    trees = world["trees"]
    rng = random.Random(187)
    nav = Navigator(world)
    points = [(rng.uniform(-50, 50), rng.uniform(-50, 50)) for _ in range(400)]
    for tree in trees:
        x, y = tree["x"], tree["y"]
        points.extend(
            [(x, y), (math.floor(x), y), (x, math.ceil(y)), (x + tree["radius"] + 0.179, y)]
        )
    for x, y in points:
        assert nav.near_trunk(x, y) == any(
            math.hypot(x - tree["x"], y - tree["y"]) < tree["radius"] + 0.18 for tree in trees
        )


def test_local_clients_and_upload_limits(tmp_path):
    from starlette.websockets import WebSocketDisconnect

    app = make_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        for headers in (
            {"origin": "https://other.example"},
            {"origin": "null"},
            {"host": "other.example"},
        ):
            assert client.post("/voice/start", headers=headers).status_code == 403
            with (
                pytest.raises(WebSocketDisconnect) as exc,
                client.websocket_connect("ws://127.0.0.1:8765/ws", headers=headers),
            ):
                pytest.fail("External WebSocket accepted")
            assert exc.value.code == 1008
        assert client.post("/command", content=b"x" * 32001).status_code == 413
        assert client.post("/vision/frame", content=b"x" * 360001).status_code == 413
        assert client.post("/voice", content=b"x" * 4100001).status_code == 413
        assert client.post("/voice", content=iter([b"a", b"b"])).status_code == 411
        assert client.post("/stop").status_code == 200


def test_last_viewer_disconnect_cancels_the_microphone(tmp_path):
    class Recorder(FakeVoice):
        def start(self):
            self.recording = True

    voice = Recorder()
    app = make_app(tmp_path, voice=voice)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        with client.websocket_connect("ws://127.0.0.1:8765/ws") as first:
            first.receive_json()
            with client.websocket_connect("ws://127.0.0.1:8765/ws") as second:
                second.receive_json()
                assert client.post("/voice/start").status_code == 200
                assert voice.recording
            assert voice.recording
        for _ in range(50):
            if not voice.recording:
                break
            time.sleep(0.01)
        assert not voice.recording
        assert app.state.voice_epoch is None
        assert client.post("/voice/stop").status_code == 409
