"""Pixel-only inference for the woodland camera, trained from random weights."""

from __future__ import annotations

import io
import json
import math
import threading
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image

MODEL_NAME = "Pip woodland camera v1"
MODEL_FILE = "artifacts/policies/pip-camera.onnx"
LABELS = ("rabbit", "fox", "deer")
CONFIDENCE_THRESHOLDS = dict.fromkeys(LABELS, 0.55)
STRIDE = 8


def camera_pixels(image: Image.Image):
    if image.size != (320, 240):
        raise ValueError("Expected 320 × 240 head-camera pixels")
    return np.asarray(image.convert("L"), dtype=np.float32)[None, None] / 255.0


def _overlaps(a, b):
    area = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - area
    return area > 0.34 * union


def decode_detections(output):
    """Find peaks and restore centre offsets and log sizes to normalized boxes."""
    if np.shape(output) != (1, 7, 30, 40):
        raise ValueError(f"Unexpected camera model output shape: {np.shape(output)}")
    volume = np.asarray(output)[0]
    heat = volume[:3]
    candidates = np.flatnonzero((heat > -1.0) & np.isfinite(heat))
    ranked = candidates[np.argsort(heat.flat[candidates])[::-1]]
    detections = []
    for index in ranked[:80]:
        cls, y, x = np.unravel_index(index, heat.shape)
        logit = float(heat[cls, y, x])
        label = LABELS[cls]
        score = 1.0 / (1.0 + math.exp(-logit))
        if score < CONFIDENCE_THRESHOLDS[label]:
            continue
        nearby = heat[cls, max(0, y - 1) : y + 2, max(0, x - 1) : x + 2]
        if logit < nearby.max():
            continue
        dx, dy, w, h = map(float, volume[3:, y, x])
        if not all(math.isfinite(t) and abs(t) < 4 for t in (dx, dy, w, h)):
            continue
        cx, cy = float(x) + 0.5 + dx, float(y) + 0.5 + dy
        half_w, half_h = 3 * math.exp(w), 3 * math.exp(h)
        box = [
            max(0.0, (cx - half_w) / 40),
            max(0.0, (cy - half_h) / 30),
            min(1.0, (cx + half_w) / 40),
            min(1.0, (cy + half_h) / 30),
        ]
        if box[0] >= box[2] or box[1] >= box[3]:
            continue
        if not any(_overlaps(box, item["bbox"]) for item in detections):
            detections.append({"label": label, "confidence": score, "bbox": box})
    return detections


def scene_description(detections):
    if not detections:
        return "No rabbit, fox, or deer is confidently detected in the current camera image."
    phrases = []
    for item in detections:
        center = (item["bbox"][0] + item["bbox"][2]) / 2
        side = "left" if center < 0.4 else "right" if center > 0.6 else "center"
        phrases.append(f"{item['label']} at the {side}")
    return "Camera sees " + "; ".join(phrases) + "."


class VisionModel:
    """Lazy ONNX sessions, fixed CPU thread budget, no download or child process.

    close() never waits on the inference lock: it invalidates a running result
    immediately. Native CPU inference finishes its current short bounded pass;
    there is no external model process left behind on service shutdown.
    """

    def __init__(self, root: Path):
        self.root = Path(root)
        self._closed = threading.Event()
        self._lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._session = None

    def _load(self):
        path = self.root / MODEL_FILE
        if not path.is_file():
            raise RuntimeError("Vision model is missing. Run: uv run microduck prepare-vision")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(
            str(path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        metadata = session.get_modelmeta().custom_metadata_map
        names = json.loads(metadata.get("microduck_labels", "null"))
        if not isinstance(names, list):
            raise TypeError("Vision model is missing its label contract")
        if tuple(names) != LABELS:
            raise RuntimeError("Vision model label contract mismatch")
        with self._state_lock:
            if self._closed.is_set():
                raise RuntimeError("Vision model was closed")
            self._session = session

    def describe(self, image_bytes: bytes) -> dict:
        started = time.monotonic()
        with self._lock:
            if self._closed.is_set():
                raise RuntimeError("Vision model was closed")
            if self._session is None:
                self._load()
            with self._state_lock:
                session = self._session
                if self._closed.is_set() or session is None:
                    raise RuntimeError("Vision model was closed")
            with Image.open(io.BytesIO(image_bytes)) as image:
                pixels = camera_pixels(image)
            output = session.run(None, {session.get_inputs()[0].name: pixels})[0]
            if self._closed.is_set():
                raise RuntimeError("Vision model was closed")
            detections = decode_detections(output)
            return {
                "description": scene_description(detections),
                "detections": detections,
                "model": MODEL_NAME,
                "confidence_type": "detector score; not a calibrated probability",
                "inference_seconds": time.monotonic() - started,
            }

    def close(self):
        with self._state_lock:
            self._closed.set()
            self._session = None


def prepare(root: Path, *, retrain: bool = False):
    """Verify the bundled detector, or reproduce training from local renders."""
    import subprocess
    import sys

    command = [sys.executable, str(Path(root) / "scripts/vision_prepare.py")]
    if retrain:
        command.append("--retrain")
    subprocess.run(command, cwd=root, check=True)
