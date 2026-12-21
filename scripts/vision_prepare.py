"""Train the small woodland camera model from random weights on local Godot frames.

Uses PyTorch for training, with no pretrained detector or external images.
The inference service uses ONNX Runtime only. See docs/models.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

from microduck.vision_model import LABELS, MODEL_FILE, MODEL_NAME, STRIDE

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "artifacts/cache/fieldwork-camera-v2"
OUTPUT = ROOT / MODEL_FILE
SEED = 73
FRAME_COUNT = 1830


def check_model(path=OUTPUT):
    manifest = json.loads(path.with_suffix(".json").read_text())
    if (
        manifest["model"] != MODEL_NAME
        or manifest["labels"] != list(LABELS)
        or manifest["onnx_sha256"] != hashlib.sha256(path.read_bytes()).hexdigest()
    ):
        raise ValueError("Camera model or manifest mismatch")
    return manifest


def load_frames():
    rows = json.loads((DATA / "manifest.json").read_text())["frames"]
    if len(rows) != FRAME_COUNT or len({row["path"] for row in rows}) != FRAME_COUNT:
        raise ValueError("Incomplete training set")
    fingerprint = hashlib.sha256()
    fingerprint.update((DATA / "manifest.json").read_bytes())
    frames = np.empty((len(rows), 1, 240, 320), dtype=np.uint8)
    targets = np.zeros((len(rows), 7, 30, 40), dtype=np.float32)
    yy, xx = np.mgrid[:30, :40] + 0.5
    previous = None
    for i, row in enumerate(rows):
        with Image.open(DATA / row["path"]) as image:
            frames[i, 0] = image.convert("L")
        if previous is not None and np.array_equal(previous, frames[i]):
            raise ValueError(f"Repeated training frame at {row['path']}. Regenerate the images.")
        previous = frames[i]
        fingerprint.update(frames[i].tobytes())
        for item in row["labels"]:
            x1, y1, x2, y2 = np.array(item["box"]) / STRIDE
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            category = LABELS.index(item["label"])
            d2 = (xx - cx) ** 2 + (yy - cy) ** 2
            # A compact soft target assigns the centre to adjacent cells. Box
            # regression is supervised only inside this small neighbourhood.
            heat = np.exp(-(d2 - d2.min()) / 1.45)
            targets[i, category] = heat
            mask = heat > 0.12
            targets[i, 3, mask] = cx - xx[mask]
            targets[i, 4, mask] = cy - yy[mask]
            targets[i, 5, mask] = math.log((x2 - x1) / 6)
            targets[i, 6, mask] = math.log((y2 - y1) / 6)
    return (
        frames,
        targets,
        np.array([row["split"] == "val" for row in rows]),
        fingerprint.hexdigest(),
    )


def network():
    import torch
    from torch import nn

    def block(inputs, outputs, stride=1, dilation=1):
        return nn.Sequential(
            nn.Conv2d(inputs, outputs, 3, stride, dilation, dilation=dilation, bias=False),
            nn.BatchNorm2d(outputs),
            nn.SiLU(),
        )

    class WoodlandCamera(nn.Module):
        def __init__(self):
            super().__init__()
            self.local = nn.Sequential(
                block(1, 12, 2), block(12, 24, 2), block(24, 32), block(32, 40, 2), block(40, 40)
            )
            self.context = nn.Sequential(
                block(40, 64, 2),
                block(64, 64),
                block(64, 64, dilation=2),
                block(64, 48),
                nn.Upsample(scale_factor=2, mode="nearest"),
            )
            self.join = nn.Sequential(block(88, 56), block(56, 48), nn.Conv2d(48, 7, 1))
            nn.init.constant_(self.join[-1].bias[:3], -4.0)

        def forward(self, gray):
            local = self.local((gray - 0.5) * 4.0)
            return self.join(torch.cat([local, self.context(local)], dim=1))

    return WoodlandCamera()


def loss(prediction, target):
    import torch
    from torch.nn import functional as F

    heat = target[:, :3]
    scores = prediction[:, :3]
    # The positive and negative terms have different focal weights. This
    # keeps the thousands of easy background cells from swamping small ears.
    prob = torch.sigmoid(scores)
    pos = heat * (1 - prob).square() * F.softplus(-scores)
    neg = (1 - heat).pow(4) * prob.square() * F.softplus(scores)
    confidence = heat.amax(1, keepdim=True)
    delta = F.smooth_l1_loss(prediction[:, 3:], target[:, 3:], reduction="none", beta=0.18)
    box = (delta * (confidence > 0.12) * confidence).sum()
    return (pos.sum() + neg.sum() + 0.95 * box) / prediction.shape[0]


def train(epochs: int, output: Path, *, resume: bool = False):
    import onnx
    import torch

    torch.manual_seed(SEED)
    torch.set_num_threads(5)
    images, targets, val, fingerprint = load_frames()
    x = torch.from_numpy(images)
    y = torch.from_numpy(targets)
    train_ids = torch.tensor(np.where(~val)[0])
    val_ids = torch.tensor(np.where(val)[0])
    model = network().to(memory_format=torch.channels_last)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.002, weight_decay=0.0005)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, epochs, eta_min=0.00008)
    best = math.inf
    checkpoint = DATA / "best.pt"
    latest = DATA / "progress.pt"
    start = 0
    best_epoch = 0
    if resume:
        saved = torch.load(latest, map_location="cpu", weights_only=True)
        if (saved["fingerprint"], saved["epochs"]) != (fingerprint, epochs):
            raise ValueError("Cannot resume with different images or epoch count")
        model.load_state_dict(saved["model"])
        optimizer.load_state_dict(saved["optimizer"])
        schedule.load_state_dict(saved["scheduler"])
        torch.set_rng_state(saved["rng"])
        start, best, best_epoch = saved["epoch"], saved["best"], saved["best_epoch"]
        print(f"Resuming after epoch {start}", flush=True)
    for epoch in range(start, epochs):
        model.train()
        running = 0.0
        for idx in train_ids[torch.randperm(len(train_ids))].split(32):
            pixels = x[idx].float() / 255.0
            truth = y[idx]
            if torch.rand(()) < 0.5:
                pixels = pixels.flip(3)
                truth = truth.flip(3)
                truth[:, 3] *= -1
            variation = (len(idx), 1, 1, 1)
            pixels = (pixels - 0.5) * (0.84 + torch.rand(variation) * 0.32)
            pixels += 0.43 + torch.rand(variation) * 0.14
            pixels += torch.randn_like(pixels) * 0.008
            optimizer.zero_grad(set_to_none=True)
            value = loss(model(pixels.clamp_(0, 1)), truth)
            value.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5)
            optimizer.step()
            running += value.item() * len(idx)
        schedule.step()
        model.eval()
        with torch.no_grad():
            score = sum(
                loss(model(x[idx].float() / 255), y[idx]).item() * len(idx)
                for idx in val_ids.split(32)
            ) / len(val_ids)
        if score < best:
            best, best_epoch = score, epoch + 1
            torch.save(model.state_dict(), checkpoint.with_suffix(".tmp"))
            checkpoint.with_suffix(".tmp").replace(checkpoint)
        torch.save(
            {
                "model": model.state_dict(),
                "optimizer": optimizer.state_dict(),
                "scheduler": schedule.state_dict(),
                "rng": torch.get_rng_state(),
                "epoch": epoch + 1,
                "epochs": epochs,
                "best_epoch": best_epoch,
                "best": best,
                "fingerprint": fingerprint,
            },
            latest.with_suffix(".tmp"),
        )
        latest.with_suffix(".tmp").replace(latest)
        print(
            f"Epoch {epoch + 1}/{epochs} loss={running / len(train_ids):.4f} validation={score:.4f} best={best:.4f}",
            flush=True,
        )

    model.load_state_dict(torch.load(checkpoint, weights_only=True))
    model.eval()
    temporary = DATA / "candidate.onnx"
    torch.onnx.export(
        model,
        torch.zeros((1, 1, 240, 320)),
        temporary,
        opset_version=17,
        input_names=["gray"],
        output_names=["heat_and_boxes"],
        dynamo=False,
    )
    graph = onnx.load(temporary)
    onnx.helper.set_model_props(
        graph, {"microduck_labels": json.dumps(LABELS), "model": MODEL_NAME}
    )
    onnx.checker.check_model(graph)
    onnx.save(graph, temporary)
    metadata = {
        "model": MODEL_NAME,
        "license": "Apache-2.0",
        "initial_weights": "random",
        "labels": list(LABELS),
        "camera_size": [320, 240],
        "training_frames": len(train_ids),
        "validation_frames": len(val_ids),
        "seed": SEED,
        "epochs_completed": epochs,
        "selected_epoch": best_epoch,
        "validation_loss": best,
        "parameters": sum(p.numel() for p in model.parameters()),
        "generator": "godot/scripts/vision_training.gd",
        "generator_sha256": hashlib.sha256(
            (ROOT / "godot/scripts/vision_training.gd").read_bytes()
        ).hexdigest(),
        "training_dataset_sha256": fingerprint,
        "onnx_sha256": hashlib.sha256(temporary.read_bytes()).hexdigest(),
    }
    temporary.with_suffix(".json").write_text(json.dumps(metadata, indent=2) + "\n")
    check_model(temporary)
    output.parent.mkdir(parents=True, exist_ok=True)
    for suffix in (".onnx", ".json"):
        destination = output.with_suffix(suffix)
        staging = destination.with_suffix(suffix + ".tmp")
        shutil.copyfile(temporary.with_suffix(suffix), staging)
        staging.replace(destination)
    print(json.dumps(metadata, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--retrain", action="store_true")
    parser.add_argument("--resume", action="store_true", help="Continue local training")
    parser.add_argument(
        "--reuse-frames", action="store_true", help="Reuse an existing local render"
    )
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--epochs", type=int, default=24)
    args = parser.parse_args()
    if not args.retrain and not args.resume:
        check_model(args.output)
        print("Verified bundled woodland camera model")
        return
    import importlib.util

    if not all(importlib.util.find_spec(package) for package in ("torch", "onnx")):
        parser.error(
            "Install the training tools with uv run --group camera-training microduck prepare-vision --retrain"
        )
    if args.epochs < 1:
        parser.error("At least one training epoch is required")
    if not args.reuse_frames and not args.resume:
        subprocess.run(
            [
                shutil.which("godot") or "godot4",
                "--path",
                str(ROOT / "godot"),
                "res://scenes/vision_training.tscn",
            ],
            check=True,
        )
    train(args.epochs, args.output, resume=args.resume)


if __name__ == "__main__":
    main()
