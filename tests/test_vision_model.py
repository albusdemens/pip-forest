import hashlib
import io
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from microduck import vision_model


def png_bytes():
    output = io.BytesIO()
    Image.new("RGB", (320, 240)).save(output, format="PNG")
    return output.getvalue()


def test_camera_pixels_and_decode_restore_coordinates():
    pixels = vision_model.camera_pixels(Image.new("RGB", (320, 240), "white"))
    assert pixels.shape == (1, 1, 240, 320)
    assert pixels.dtype == np.float32
    np.testing.assert_allclose(pixels, 1)
    with pytest.raises(ValueError):
        vision_model.camera_pixels(Image.new("L", (640, 480)))
    with pytest.raises(ValueError):
        vision_model.decode_detections(np.zeros((1, 3, 30, 40)))
    output = np.zeros((1, 7, 30, 40))
    output[0, :3] = -10
    output[0, 0, 10, 15] = 3
    output[0, 1, 10, 15] = 2  # conflicting class at the same spot
    output[0, 0, 11, 15] = 2
    output[0, 2, 15, 29] = np.inf
    output[0, 2, 17, 30] = 5
    output[0, 6, 17, 30] = np.nan
    detections = vision_model.decode_detections(output)
    assert len(detections) == 1
    assert detections[0]["label"] == "rabbit"
    assert detections[0]["bbox"] == pytest.approx([12.5 / 40, 7.5 / 30, 18.5 / 40, 13.5 / 30])


def test_invalid_label_metadata_never_caches_session(tmp_path, monkeypatch):
    path = tmp_path / vision_model.MODEL_FILE
    path.parent.mkdir(parents=True)
    path.touch()
    calls = []

    def session(*args, **kwargs):
        calls.append(1)
        return SimpleNamespace(
            get_modelmeta=lambda: SimpleNamespace(
                custom_metadata_map={"microduck_labels": json.dumps(["fox", "rabbit", "deer"])}
            )
        )

    monkeypatch.setattr(vision_model.ort, "InferenceSession", session)
    model = vision_model.VisionModel(tmp_path)
    for _ in range(2):
        with pytest.raises(RuntimeError, match="label contract mismatch"):
            model.describe(png_bytes())
        assert model._session is None
    assert len(calls) == 2


def test_close_during_inference_is_immediate_and_discards_result(tmp_path):
    started, release = threading.Event(), threading.Event()
    failures = []

    def run(*args):
        started.set()
        assert release.wait(2)
        return [np.zeros((1, 7, 30, 40))]

    model = vision_model.VisionModel(tmp_path)
    model._session = SimpleNamespace(
        get_inputs=lambda: [SimpleNamespace(name="images", shape=[1, 1, 240, 320])], run=run
    )

    def invoke():
        try:
            model.describe(png_bytes())
        except RuntimeError as exc:
            failures.append(str(exc))

    worker = threading.Thread(target=invoke)
    worker.start()
    assert started.wait(2)
    model.close()
    model.close()
    release.set()
    worker.join(2)
    assert not worker.is_alive()
    assert failures == ["Vision model was closed"]
    assert model._session is None
    with pytest.raises(RuntimeError, match="closed"):
        model.describe(png_bytes())


def test_empty_image_description_does_not_invent_animals():
    assert "No rabbit, fox, or deer" in vision_model.scene_description([])


ROOT = Path(__file__).resolve().parents[1]
VIEWS = ROOT / "tests/fixtures/vision"


def test_bundled_camera_has_reproducible_provenance():
    model = ROOT / vision_model.MODEL_FILE
    meta = json.loads(model.with_suffix(".json").read_text())
    assert meta["initial_weights"] == "random"
    assert meta["license"] == "Apache-2.0"
    assert meta["labels"] == list(vision_model.LABELS)
    assert 1 <= meta["selected_epoch"] <= meta["epochs_completed"]
    assert meta["onnx_sha256"] == hashlib.sha256(model.read_bytes()).hexdigest()
    generator = ROOT / meta["generator"]
    assert meta["generator_sha256"] == hashlib.sha256(generator.read_bytes()).hexdigest()


def test_prepared_model_recognizes_pixels_and_rejects_empty_forest():
    model = vision_model.VisionModel(ROOT)
    frames = sorted(VIEWS.glob("*.png"))
    assert len(frames) >= 10
    try:
        for path in frames:
            expected = {"rabbit"}
            if path.name == "clearing_00.png":
                expected.add("fox")
            elif path.stem.endswith("_independent"):
                expected = {path.stem.split("_")[0]}
            elif path.stem.startswith("negative"):
                expected = set()
            detections = model.describe(path.read_bytes())["detections"]
            assert sorted(item["label"] for item in detections) == sorted(expected), path.name
            labels = json.loads(path.with_suffix(".png.json").read_text())["labels"]
            for detection in detections:
                target = next(item for item in labels if item["label"] == detection["label"])
                assert detection["bbox"] == pytest.approx(target["bbox_normalized"], abs=0.05)
        for level in (0, 114, 255):
            output = io.BytesIO()
            Image.new("L", (320, 240), level).save(output, format="PNG")
            assert model.describe(output.getvalue())["detections"] == []
    finally:
        model.close()
