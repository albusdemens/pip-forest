import asyncio
import base64
import io
import math
import threading
import time
from typing import ClassVar

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError

from microduck.commands import CommandError, Intent, parse_intent
from microduck.service import Runtime, create_app
from microduck.vision import (
    CameraFrame,
    CameraPose,
    VisionError,
    VisionPipeline,
    ground_position,
    visual_target,
)


def image_data(color=100):
    out = io.BytesIO()
    Image.new("RGB", (320, 240), (color, color, color)).save(out, format="JPEG")
    return out.getvalue()


def camera():
    return CameraPose(
        position=(0, 0, 0.25),
        forward=(1, 0, 0),
        right=(0, -1, 0),
        up=(0, 0, 1),
        vertical_fov_deg=70,
    )


def rabbit_box(distance=2):
    bottom = 0.5 + 0.25 / (2 * distance * math.tan(math.radians(35)))
    return [0.45, 0.30, 0.55, bottom]


def frame(index=1, stamp=0, color=100):
    return CameraFrame(
        frame_id=index,
        stream_id="camera-a",
        simulation_time=stamp,
        image_base64=base64.b64encode(image_data(color)).decode(),
        camera=camera(),
    )


def result():
    return {
        "description": "A rabbit stands ahead between trees.",
        "detections": [{"label": "rabbit", "confidence": 0.9, "bbox": rabbit_box()}],
        "model": "pixel-fixture-test",
    }


def wait_until(predicate, timeout=1):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("Timed out waiting for worker")
        time.sleep(0.005)


class Model:
    def describe(self, image):
        assert image.startswith(b"\xff\xd8")
        return result()


class Sim:
    def __init__(self, **kwargs):
        self.time = 0
        self.commands = []

    def state(self):
        return {
            "time": self.time,
            "position": [0, 0, 0.12],
            "quaternion": [1, 0, 0, 0],
            "velocity": [0, 0, 0],
            "upright": True,
            "bodies": {},
        }

    def step(self, command, dt=0.02):
        self.time += dt
        self.commands.append(command)

    def reset(self):
        self.time = 0


class Voice:
    recording = False

    def cancel(self):
        pass


class Interpreter:
    context = None

    async def interpret(self, text, context):
        self.context = context
        return Intent(action="approach", target="rabbit", duration=10)


def test_ground_projection_matches_known_distance_and_image_direction():
    assert ground_position(rabbit_box(2), camera()) == pytest.approx([2, 0])
    left = rabbit_box(2)
    left[0], left[2] = 0.2, 0.3
    target = ground_position(left, camera())
    assert target[0] == pytest.approx(2)
    assert target[1] > 0  # Image-left is robot-left in MuJoCo coordinates.
    assert ground_position([0.4, 0.2, 0.6, 0.4], camera()) is None  # Above horizon.
    assert ground_position([0.4, 0.2, 0.6, 1], camera()) is None  # Cropped contact point.


def test_camera_axes_and_pixel_dimensions_are_validated():
    with pytest.raises(ValidationError):
        CameraPose(**(camera().model_dump() | {"right": [0, 1, 0]}))
    with pytest.raises(ValidationError):
        CameraPose(**(camera().model_dump() | {"position": [math.nan, 0, 0.25]}))
    invalid = frame().model_copy(
        update={"image_base64": base64.b64encode(b"not an image").decode()}
    )
    with pytest.raises(VisionError, match="Invalid camera"):
        invalid.decode()
    with pytest.raises(ValidationError):
        CameraFrame(**(frame().model_dump() | {"width": 1920}))


def test_pipeline_publishes_real_model_result_with_capture_age(tmp_path):
    clock = [10.0]
    pipeline = VisionPipeline(tmp_path, Model(), clock=lambda: clock[0])
    pipeline.start()
    try:
        pipeline.control(True)
        pipeline.submit(frame(stamp=8.5), simulation_time=10)
        wait_until(lambda: pipeline.state()["fresh"])
        scene = pipeline.state()
        assert scene["target_labels"] == ["rabbit"]
        assert scene["detections"][0]["position"] == pytest.approx([2, 0])
        assert scene["age_seconds"] == 1.5
        clock[0] += 2.1
        assert not pipeline.state()["fresh"]
        assert pipeline.state()["detections"] == []
    finally:
        pipeline.close()


def test_pending_frames_replace_old_frames_and_disable_vetoes_completion(tmp_path):
    entered, release = threading.Event(), threading.Event()
    calls = []

    class SlowModel:
        def describe(self, image):
            calls.append(image)
            if len(calls) == 1:
                entered.set()
                release.wait(timeout=2)
            return result()

    pipeline = VisionPipeline(tmp_path, SlowModel())
    pipeline.start()
    try:
        pipeline.control(True)
        pipeline.submit(frame(1, color=10), 0)
        assert entered.wait(timeout=1)
        pipeline.submit(frame(2, color=20), 0)
        pipeline.submit(frame(3, color=30), 0)
        release.set()
        wait_until(lambda: pipeline.state()["frame_id"] == 3)
        assert calls == [image_data(10), image_data(30)]
        pipeline.control(False)
        assert pipeline.state()["detections"] == []
        assert not pipeline.state()["fresh"]
    finally:
        release.set()
        pipeline.close()


def test_reset_vetoes_running_inference_and_old_timestamps(tmp_path):
    entered, release = threading.Event(), threading.Event()

    class SlowModel:
        def describe(self, image):
            entered.set()
            release.wait(timeout=1)
            return result()

    pipeline = VisionPipeline(tmp_path, SlowModel())
    pipeline.start()
    try:
        pipeline.control(True)
        pipeline.submit(frame(stamp=10), 10)
        assert entered.wait(timeout=1)
        pipeline.invalidate("Reset")
        release.set()
        time.sleep(0.03)
        assert not pipeline.state()["fresh"]
        with pytest.raises(VisionError, match="old or future"):
            pipeline.submit(frame(2, stamp=10), 0)
    finally:
        release.set()
        pipeline.close()


def test_out_of_order_and_conflicting_streams_rejected(tmp_path):
    pipeline = VisionPipeline(tmp_path, Model())
    pipeline.control(True)
    pipeline.submit(frame(2), 0)
    with pytest.raises(VisionError, match="out of order"):
        pipeline.submit(frame(1), 0)
    with pytest.raises(VisionError, match="Another viewer"):
        pipeline.submit(frame(3).model_copy(update={"stream_id": "camera-b"}), 0)


def test_approach_requires_seen_class_and_keeps_target_identity():
    with pytest.raises(CommandError, match="No fresh visible"):
        parse_intent('{"action":"approach","target":"rabbit"}', {})
    assert (
        parse_intent('{"action":"approach","target":"rabbit"}', {}, ["rabbit"]).target == "rabbit"
    )
    scene = {
        "fresh": True,
        "detections": [
            {"label": "rabbit", "position": [1, 0]},
            {"label": "rabbit", "position": [3, 2]},
        ],
    }
    assert visual_target(scene, "rabbit", [0, 0])["position"] == [1, 0]
    assert visual_target(scene, "rabbit", [0, 0], [3.1, 2])["position"] == [3, 2]
    assert visual_target(scene, "rabbit", [0, 0], [8, 8]) is None


def test_visual_approach_stops_on_loss_and_ignores_hidden_world_animals(tmp_path):
    class Scene:
        current: ClassVar[dict] = {
            "fresh": True,
            "frame_id": 1,
            "detections": [{"label": "rabbit", "position": [2, 0]}],
        }

        def state(self):
            return self.current

    vision = Scene()
    runtime = Runtime(
        Sim(), {"size_m": 100, "trees": [], "animals": [{"kind": "rabbit", "x": 1, "y": 0}]}, vision
    )
    runtime.apply(Intent(action="approach", target="rabbit"), 0, "rabbit")
    runtime.tick()
    assert runtime.simulation.commands[-1][0] > 0
    vision.current = {"fresh": False, "detections": []}
    runtime.tick()
    assert runtime.simulation.commands[-1] == [0, 0, 0]
    assert runtime.active is None
    with pytest.raises(CommandError, match="No fresh camera"):
        runtime.apply(Intent(action="approach", target="rabbit"), 0, "rabbit")


def test_visual_approach_uses_standoff_and_calibrated_turn_input():
    class Scene:
        point: ClassVar[list] = [0.5, 0]

        def state(self):
            return {
                "fresh": True,
                "frame_id": 1,
                "detections": [{"label": "rabbit", "position": self.point}],
            }

    vision = Scene()
    runtime = Runtime(Sim(), {"size_m": 100, "trees": []}, vision)
    runtime.apply(Intent(action="approach", target="rabbit"), 0, "rabbit")
    runtime.tick()
    assert runtime.active is None
    assert "stand-off" in runtime.status
    vision.point = [2, 1]
    runtime.apply(Intent(action="approach", target="rabbit"), 0, "rabbit")
    runtime.tick()
    assert runtime.simulation.commands[-1] == [0, 0, 0.5]


async def test_service_passes_vision_to_raon_and_camera_off_stops_approach(tmp_path):
    interpreter = Interpreter()
    app = create_app(
        tmp_path,
        simulation_factory=Sim,
        interpreter=interpreter,
        voice=Voice(),
        vision_model=Model(),
        world={
            "size_m": 100,
            "trees": [],
            "landmarks": {},
            "animals": [{"kind": "rabbit", "x": 99, "y": 99}],
        },
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        assert (await client.post("/vision/control", json={"enabled": True})).status_code == 200
        state = (await client.get("/state")).json()
        payload = frame(stamp=state["time"]).model_dump()
        assert (await client.post("/vision/frame", json=payload)).status_code == 200
        for _ in range(100):
            if (await client.get("/vision")).json()["fresh"]:
                break
            await asyncio.sleep(0.01)
        response = await client.post("/command", json={"text": "move towards a rabbit"})
        assert response.status_code == 200
        assert interpreter.context["vision"]["target_labels"] == ["rabbit"]
        assert "animals" not in interpreter.context
        assert app.state.runtime.active is not None
        assert (await client.post("/vision/control", json={"enabled": False})).status_code == 200
        assert app.state.runtime.active is None
        assert (await client.get("/vision")).json()["detections"] == []


def test_stopped_approach_does_not_resume_when_new_vision_arrives():
    class Scene:
        def state(self):
            return {
                "fresh": True,
                "frame_id": 1,
                "detections": [{"label": "rabbit", "position": [2, 0]}],
            }

    runtime = Runtime(Sim(), {"size_m": 100, "trees": []}, Scene())
    runtime.apply(Intent(action="approach", target="rabbit"), 0, "rabbit")
    runtime.stop()
    runtime.tick()
    assert runtime.active is None
    assert runtime.simulation.commands[-1] == [0, 0, 0]


def test_reset_during_frame_decode_cannot_queue_old_frame(tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = CameraFrame.decode

    def slow_decode(self):
        entered.set()
        release.wait(timeout=1)
        return original(self)

    monkeypatch.setattr(CameraFrame, "decode", slow_decode)
    pipeline = VisionPipeline(tmp_path, Model())
    pipeline.control(True)
    errors = []

    def submit():
        try:
            pipeline.submit(frame(stamp=10), 10)
        except VisionError as exc:
            errors.append(str(exc))

    thread = threading.Thread(target=submit)
    thread.start()
    assert entered.wait(timeout=1)
    pipeline.invalidate("Robot reset")
    release.set()
    thread.join(timeout=1)
    assert errors and "cancelled" in errors[0]
    assert pipeline.pending is None


async def test_service_reset_rejects_upload_that_is_still_decoding(tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = CameraFrame.decode

    def slow_decode(self):
        entered.set()
        release.wait(timeout=2)
        return original(self)

    monkeypatch.setattr(CameraFrame, "decode", slow_decode)
    app = create_app(
        tmp_path,
        simulation_factory=Sim,
        interpreter=Interpreter(),
        voice=Voice(),
        vision_model=Model(),
        world={"size_m": 100, "trees": [], "landmarks": {}},
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        await client.post("/vision/control", json={"enabled": True})
        pending = asyncio.create_task(client.post("/vision/frame", json=frame().model_dump()))
        assert await asyncio.to_thread(entered.wait, 1)
        assert (await client.post("/reset")).status_code == 200
        release.set()
        assert (await pending).status_code == 409
        assert not (await client.get("/vision")).json()["fresh"]


async def test_camera_off_on_vetoes_late_raon_approach(tmp_path):
    started, release = asyncio.Event(), asyncio.Event()

    class SlowInterpreter:
        async def interpret(self, text, context):
            started.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                await release.wait()
            return Intent(action="approach", target="rabbit")

    app = create_app(
        tmp_path,
        simulation_factory=Sim,
        interpreter=SlowInterpreter(),
        voice=Voice(),
        vision_model=Model(),
        world={"size_m": 100, "trees": [], "landmarks": {}},
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        await client.post("/vision/control", json={"enabled": True})
        pending = asyncio.create_task(client.post("/command", json={"text": "go to rabbit"}))
        await started.wait()
        await client.post("/vision/control", json={"enabled": False})
        await client.post("/vision/control", json={"enabled": True})
        stamp = (await client.get("/state")).json()["time"]
        await client.post("/vision/frame", json=frame(stamp=stamp).model_dump())
        for _ in range(100):
            if (await client.get("/vision")).json()["fresh"]:
                break
            await asyncio.sleep(0.01)
        release.set()
        assert (await pending).status_code in (409, 422)
        assert app.state.runtime.active is None


def test_pipeline_close_interrupts_model_and_cannot_publish_after_shutdown(tmp_path):
    entered, release = threading.Event(), threading.Event()

    class InterruptibleModel:
        closed = False

        def describe(self, image):
            entered.set()
            release.wait(timeout=3)
            return result()

        def close(self):
            self.closed = True
            release.set()

    model = InterruptibleModel()
    pipeline = VisionPipeline(tmp_path, model)
    pipeline.control(True)
    pipeline.start()
    pipeline.submit(frame(), 0)
    assert entered.wait(timeout=1)
    pipeline.close()
    assert model.closed
    assert not pipeline.thread.is_alive()
    assert not pipeline.state()["fresh"]
    assert pipeline.state()["frame_id"] == -1


def test_camera_accepts_exact_grayscale_pixels_and_rejects_bad_lengths():
    from microduck.vision import PGM_HEADER

    pixels = bytes(range(256)) * 300
    data = PGM_HEADER + pixels
    payload = frame()
    payload.image_base64 = base64.b64encode(data).decode()
    with Image.open(io.BytesIO(payload.decode())) as image:
        assert image.mode == "L" and image.size == (320, 240)
        assert image.tobytes() == pixels
    for raw in (data[:-1], data + b"x"):
        payload.image_base64 = base64.b64encode(raw).decode()
        with pytest.raises(VisionError, match="pixel count"):
            payload.decode()
