"""Exercise actual camera pixels -> local vision -> command -> physical approach.

Run with the camera-enabled demo open. Animal coordinates below are used ONLY
to score the completed experiment; they are never sent to Raon or the controller.
"""

import argparse
import asyncio
import itertools
import json
import math
import statistics
import time
from pathlib import Path

import httpx

from microduck.world import load_world

ROOT = Path(__file__).resolve().parents[1]


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report", type=Path, default=ROOT / "artifacts/validation/pip-approach.json"
    )
    args = parser.parse_args()
    observations = []
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8765", timeout=90, trust_env=False
    ) as client:
        (await client.post("/reset")).raise_for_status()
        await asyncio.sleep(1)
        (await client.post("/vision/control", json={"enabled": True})).raise_for_status()
        start = time.monotonic()
        while time.monotonic() - start < 120:
            state = (await client.get("/state")).json()
            scene = state.get("vision", {})
            if scene.get("fresh") and "rabbit" in scene.get("target_labels", []):
                break
            await asyncio.sleep(0.5)
        else:
            raise SystemExit(f"No fresh rabbit detection from camera: {scene}")
        initial = state
        response = await client.post("/command", json={"text": "Move towards a rabbit."})
        if response.is_error:
            print(f"Command failed ({response.status_code}): {response.text}", flush=True)
        response.raise_for_status()
        print(json.dumps(response.json()), flush=True)
        start = time.monotonic()
        while time.monotonic() - start < 65:
            state = (await client.get("/state")).json()
            observations.append(
                {
                    "elapsed_seconds": time.monotonic() - start,
                    "position": state["position"],
                    "status": state["status"],
                    "upright": state["upright"],
                    "vision": state.get("vision", {}),
                }
            )
            if state["command_remaining"] == 0:
                break
            await asyncio.sleep(0.5)
        (await client.post("/stop")).raise_for_status()
        rabbits = [[a["x"], a["y"]] for a in load_world()["animals"] if a["kind"] == "rabbit"]
        before = min(math.dist(initial["position"][:2], p) for p in rabbits)
        after = min(math.dist(state["position"][:2], p) for p in rabbits)
        frames = {}
        for observation in observations:
            scene = observation["vision"]
            if scene.get("fresh"):
                frames.setdefault(scene["frame_id"], observation)
        frame_times = [o["elapsed_seconds"] for o in frames.values()]
        intervals = [b - a for a, b in itertools.pairwise(frame_times)]
        inference_times = [o["vision"]["inference_seconds"] for o in frames.values()]
        report = {
            "input": "Move towards a rabbit.",
            "interpreter": initial.get("interpreter"),
            "command_response": response.json(),
            "initial_scene": initial["vision"],
            "initial_distance_to_nearest_rabbit_m": before,
            "final_distance_to_nearest_rabbit_m": after,
            "elapsed_seconds": time.monotonic() - start,
            "final_status": state["status"],
            "all_upright": all(o["upright"] for o in observations),
            "distinct_fresh_camera_frames": len(frames),
            "median_observed_scene_update_seconds": statistics.median(intervals)
            if intervals
            else None,
            "median_inference_seconds": statistics.median(inference_times)
            if inference_times
            else None,
            "control_uses_ground_truth": False,
            "passed": response.json().get("intent", {}).get("action") == "approach"
            and before - after > 0.3
            and 0.3 <= after <= 1.3
            and state["status"].startswith("Near the rabbit")
            and all(o["upright"] for o in observations),
            "observations": observations,
        }
        output = args.report
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
        print(
            json.dumps(
                {k: v for k, v in report.items() if k not in {"observations", "initial_scene"}},
                indent=2,
            )
        )
        if not report["passed"]:
            raise SystemExit("Camera-guided approach did not pass; inspect the evidence")


if __name__ == "__main__":
    asyncio.run(main())
