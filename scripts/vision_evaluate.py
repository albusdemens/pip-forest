"""Evaluate frozen pixel inference against withheld frames (never train here)."""

import argparse
import hashlib
import io
import json
import statistics
from pathlib import Path

from PIL import Image

from microduck.vision_model import CONFIDENCE_THRESHOLDS, MODEL_FILE, VisionModel

ROOT = Path(__file__).resolve().parents[1]


def iou(a, b):
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - intersection
    return intersection / union if union else 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-root", type=Path, default=ROOT)
    parser.add_argument(
        "--report", type=Path, default=ROOT / "artifacts/validation/pip-camera.json"
    )
    parser.add_argument("--views", type=Path, default=ROOT / "tests/fixtures/vision")
    args = parser.parse_args()
    if not any(args.views.glob("*.png")):
        parser.error(f"No evaluation images found in {args.views}")
    model = VisionModel(args.model_root)
    rows = []
    for path in sorted(args.views.glob("*.png")):
        expected = json.loads(path.with_suffix(".png.json").read_text())["labels"]
        result = model.describe(path.read_bytes())
        for detection in result["detections"]:
            detection["best_matching_label_iou"] = max(
                (
                    iou(detection["bbox"], x["bbox_normalized"])
                    for x in expected
                    if x["label"] == detection["label"]
                ),
                default=0,
            )
        rows.append({"image": path.name, "expected": expected, **result})
        print(json.dumps({"image": path.name, **result}), flush=True)
    for color in [0, 114, 255]:
        output = io.BytesIO()
        Image.new("RGB", (320, 240), (color, color, color)).save(output, format="PNG")
        result = model.describe(output.getvalue())
        rows.append({"image": f"blank_{color}", "expected": [], **result})
        print(json.dumps({"image": f"blank_{color}", **result}), flush=True)
    model.close()
    report = {
        "model": rows[0]["model"],
        "scope": "Rendered demo fixtures only. Projected labels can include hidden animals.",
        "model_sha256": hashlib.sha256((args.model_root / MODEL_FILE).read_bytes()).hexdigest(),
        "confidence_thresholds": CONFIDENCE_THRESHOLDS,
        "median_steady_seconds": statistics.median(x["inference_seconds"] for x in rows[1:]),
        "results": rows,
    }
    target = args.report
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
