"""Latest-frame camera perception and pinhole localization, independent of physics.

This module never reads the world's animal list. Locations are approximate rays
from image detections to the flat floor, using only camera calibration/pose.
"""

from __future__ import annotations

import base64
import binascii
import io
import logging
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, model_validator

PGM_HEADER = b"P5\n320 240\n255\n"
MAX_FRAME_AGE = 3.5
MIN_CONFIDENCE = 0.45
APPROACH_LABELS = {"rabbit", "fox", "deer"}
LOG = logging.getLogger(__name__)


class VisionError(ValueError):
    pass


class CameraPose(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    position: tuple[float, float, float]
    forward: tuple[float, float, float]
    right: tuple[float, float, float]
    up: tuple[float, float, float]
    vertical_fov_deg: float = Field(ge=20, le=110)

    @model_validator(mode="after")
    def calibrated(self):
        if max(abs(self.position[0]), abs(self.position[1])) > 51:
            raise ValueError("Camera lies outside the simulated forest")
        if not 0.02 <= self.position[2] <= 2:
            raise ValueError("Camera height is outside the robot camera range")
        basis = np.asarray([self.forward, self.right, self.up])
        if not np.allclose(basis @ basis.T, np.eye(3), atol=0.025):
            raise ValueError("Camera axes must be orthonormal unit vectors")
        if not np.allclose(np.cross(self.forward, self.up), self.right, atol=0.025):
            raise ValueError("Camera axes have an invalid orientation")
        return self


class CameraFrame(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    frame_id: int = Field(ge=0, strict=True)
    stream_id: str = Field(min_length=1, max_length=80)
    simulation_time: float = Field(ge=0)
    image_base64: str = Field(min_length=16, max_length=340_000)
    width: Literal[320] = 320
    height: Literal[240] = 240
    camera: CameraPose

    def decode(self) -> bytes:
        try:
            raw = base64.b64decode(self.image_base64, validate=True)
            if len(raw) > 250_000:
                raise VisionError("Camera image exceeds 250 KB")
            if raw.startswith(PGM_HEADER):
                if len(raw) != len(PGM_HEADER) + self.width * self.height:
                    raise VisionError("Invalid camera pixel count")
                return raw
            with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG")) as image:
                if image.format not in {"JPEG", "PNG"} or image.size != (self.width, self.height):
                    raise VisionError("Camera image must be a 320 × 240 JPEG or PNG")
                image.verify()
        except (
            binascii.Error,
            UnidentifiedImageError,
            OSError,
            Image.DecompressionBombError,
        ) as exc:
            raise VisionError("Invalid camera image") from exc
        return raw


class CameraControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = Field(strict=True)


def canonical_label(label: str) -> str:
    label = str(label).strip().lower()
    return {"bunny": "rabbit", "hare": "rabbit", "fawn": "deer"}.get(label, label)


def ground_position(bbox: list[float], camera: CameraPose, width=320, height=240):
    """Project detected bottom-center onto z=0; return None for unusable rays.

    A bounding box touching the lower image edge may be a cropped animal; it is
    not treated as a known ground-contact point.
    """
    x1, _y1, x2, y2 = bbox
    if y2 >= 0.995:
        return None
    x, y = (x1 + x2) / 2, y2
    tangent = math.tan(math.radians(camera.vertical_fov_deg) / 2)
    ray = (
        np.asarray(camera.forward)
        + np.asarray(camera.right) * (2 * x - 1) * tangent * width / height
        + np.asarray(camera.up) * (1 - 2 * y) * tangent
    )
    if ray[2] >= -0.01:
        return None
    origin = np.asarray(camera.position)
    target = origin - ray * origin[2] / ray[2]
    distance = float(np.linalg.norm(target[:2] - origin[:2]))
    if not 0.15 <= distance <= 12 or max(abs(target[0]), abs(target[1])) > 49.7:
        return None
    return target[:2].tolist()


def normalize_detections(result: dict, frame: CameraFrame) -> list[dict]:
    output = []
    for item in result.get("detections", [])[:30]:
        try:
            box = [float(x) for x in item["bbox"]]
            score = float(item["confidence"])
            if len(box) != 4 or not all(math.isfinite(x) and 0 <= x <= 1 for x in box):
                continue
            if box[0] >= box[2] or box[1] >= box[3] or not math.isfinite(score):
                continue
            if not MIN_CONFIDENCE <= score <= 1:
                continue
            label = canonical_label(item["label"])
            output.append(
                {
                    "label": label[:80],
                    "confidence": score,
                    "bbox": box,
                    "position": ground_position(box, frame.camera),
                    "localization": "camera ray to ground; approximate",
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return output


@dataclass
class PendingFrame:
    frame: CameraFrame
    image: bytes
    captured_at: float
    generation: int


class VisionPipeline:
    """One persistent inference worker, one pending frame, no render-loop blocking."""

    def __init__(self, root: Path, model=None, *, clock=time.monotonic):
        self.root = Path(root)
        self.model = model
        self.clock = clock
        self.condition = threading.Condition(threading.RLock())
        self.enabled = False
        self.generation = 0
        self.pending: PendingFrame | None = None
        self.halt = False
        self.thread = None
        self.stream_id = None
        self.last_frame_id = -1
        self.last_received_at = -math.inf
        self.captured_at = None
        self.description = "Camera is off"
        self.detections = []
        self.status = "off"
        self.model_name = ""
        self.inference_seconds = None
        self.completed_frame = -1
        self.frames_processed = 0

    def start(self):
        self.thread = threading.Thread(target=self._run, name="microduck-vision", daemon=True)
        self.thread.start()

    def _clear(self, status):
        self.generation += 1
        self.pending = None
        self.captured_at = None
        self.description = (
            "Waiting for a fresh camera observation" if self.enabled else "Camera is off"
        )
        self.detections = []
        self.status = status
        self.condition.notify_all()

    def control(self, enabled: bool):
        with self.condition:
            if self.enabled != enabled:
                self.enabled = enabled
                self._clear("waiting for camera" if enabled else "off")
                self.stream_id = None
                self.last_frame_id = -1

    def invalidate(self, status="waiting for a fresh frame"):
        with self.condition:
            self._clear(status if self.enabled else "off")

    def generation_token(self):
        with self.condition:
            return self.generation

    def submit(
        self, frame: CameraFrame, simulation_time: float, *, image=None, expected_generation=None
    ):
        if expected_generation is None:
            expected_generation = self.generation_token()
        raw = frame.decode() if image is None else image
        lag = simulation_time - frame.simulation_time
        if lag < -0.2 or lag > 2:
            raise VisionError("Camera frame belongs to an old or future simulation state")
        now = self.clock()
        with self.condition:
            if expected_generation is not None and expected_generation != self.generation:
                raise VisionError("Camera observation was cancelled by a reset or control change")
            if not self.enabled:
                raise VisionError("Camera is disabled")
            if self.stream_id != frame.stream_id:
                if self.stream_id is not None and now - self.last_received_at < MAX_FRAME_AGE:
                    raise VisionError("Another viewer currently supplies the robot camera")
                self._clear("new camera stream")
                self.stream_id = frame.stream_id
                self.last_frame_id = -1
            if frame.frame_id <= self.last_frame_id:
                raise VisionError("Camera frame is out of order")
            self.last_frame_id = frame.frame_id
            self.last_received_at = now
            # Preserve capture age rather than renewing stale input after inference.
            self.pending = PendingFrame(frame, raw, now - max(0, lag), self.generation)
            self.condition.notify_all()

    def state(self):
        with self.condition:
            age = self.clock() - self.captured_at if self.captured_at is not None else None
            fresh = self.enabled and age is not None and age <= MAX_FRAME_AGE
            return {
                "enabled": self.enabled,
                "fresh": fresh,
                "status": self.status if fresh or age is None else "stale camera observation",
                "description": self.description
                if fresh
                else ("Camera is off" if not self.enabled else "No fresh camera observation"),
                "detections": [dict(d) for d in self.detections] if fresh else [],
                "age_seconds": age,
                "inference_seconds": self.inference_seconds,
                "model": self.model_name,
                "frame_id": self.completed_frame,
                "frames_processed": self.frames_processed,
                "target_labels": sorted(
                    {
                        d["label"]
                        for d in self.detections
                        if d["position"] and d["label"] in APPROACH_LABELS
                    }
                )
                if fresh
                else [],
            }

    def _run(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.halt or self.pending is not None)
                if self.halt:
                    break
                item, self.pending = self.pending, None
                self.status = "describing camera image"
            started = self.clock()
            try:
                if self.model is None:
                    from .vision_model import VisionModel

                    model = VisionModel(self.root)
                    with self.condition:
                        if self.halt:
                            model.close()
                            break
                        self.model = model
                result = self.model.describe(item.image)
                description = str(result.get("description", ""))[:1600]
                detections = normalize_detections(result, item.frame)
                with self.condition:
                    if self.halt or item.generation != self.generation or not self.enabled:
                        continue
                    self.frames_processed += 1
                    self.inference_seconds = self.clock() - started
                    self.model_name = str(result.get("model", type(self.model).__name__))[:100]
                    if self.clock() - item.captured_at > MAX_FRAME_AGE:
                        self.status = "perception is behind; waiting for a fresh image"
                        self.captured_at = None
                        self.detections = []
                        continue
                    self.completed_frame = item.frame.frame_id
                    self.captured_at = item.captured_at
                    self.description = description
                    self.detections = detections
                    self.status = "live"
            except Exception as exc:
                LOG.exception("Vision inference failed")
                with self.condition:
                    if not self.halt and item.generation == self.generation:
                        self.status = f"Vision unavailable: {exc}"[:250]
                        self.captured_at = None
                        self.detections = []
        if self.model is not None and hasattr(self.model, "close"):
            self.model.close()

    def close(self):
        with self.condition:
            self.halt = True
            self.enabled = False
            self.generation += 1
            self.pending = None
            self.detections = []
            self.condition.notify_all()
            model = self.model
        # Invalidate the in-flight ONNX result immediately, then join the worker.
        if model is not None and hasattr(model, "close"):
            model.close()
        if self.thread:
            self.thread.join(timeout=2)


def visual_target(scene: dict, label: str, robot_position, previous=None):
    """Pick visible targets only; once locked, match the same estimated location."""
    if not scene.get("fresh"):
        return None
    detections = [
        d
        for d in scene.get("detections", [])
        if d["label"] == label and d.get("position") is not None
    ]
    if previous is not None:
        detections = [d for d in detections if math.dist(d["position"], previous) <= 0.8]
    if not detections:
        return None
    origin = previous if previous is not None else robot_position[:2]
    return min(detections, key=lambda d: math.dist(d["position"], origin))
