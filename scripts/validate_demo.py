"""Exercise an already-running real demo; no mocks and no physical hardware.

Run with `uv run python scripts/validate_demo.py`. Uses the synthetic speech
fixture, resets the simulation, walks and turns, then stops. Saves evidence.
"""

import argparse
import asyncio
import json
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import websockets

from microduck.commands import yaw_from_quaternion

ROOT = Path(__file__).resolve().parents[1]


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=ROOT / "artifacts/validation/pip-demo.json")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="pip-speech-") as directory:
        sample = Path(directory) / "command.wav"
        await asyncio.to_thread(
            subprocess.run,
            [
                sys.executable,
                str(ROOT / "scripts/speech_fixture.py"),
                str(sample),
                "Walk forward for five seconds.",
            ],
            check=True,
        )
        audio = sample.read_bytes()
    async with websockets.connect("ws://127.0.0.1:8765/ws", proxy=None) as ws:

        async def drain():
            async for _ in ws:
                pass

        listener = asyncio.create_task(drain())
        async with httpx.AsyncClient(
            base_url="http://127.0.0.1:8765", timeout=90, trust_env=False
        ) as client:
            (await client.post("/reset")).raise_for_status()
            await asyncio.sleep(1)
            start = (await client.get("/state")).json()
            before = time.monotonic()
            response = await client.post(
                "/voice", files={"file": ("speech-command.wav", audio, "audio/wav")}
            )
            response.raise_for_status()
            voice_seconds = time.monotonic() - before
            await asyncio.sleep(5.5)
            walked = (await client.get("/state")).json()
            displacement = math.dist(start["position"][:2], walked["position"][:2])
            turn = await client.post("/command", json={"text": "Turn left for two seconds."})
            turn.raise_for_status()
            await asyncio.sleep(2.5)
            turned = (await client.get("/state")).json()
            yaw_delta = yaw_from_quaternion(turned["quaternion"]) - yaw_from_quaternion(
                walked["quaternion"]
            )
            yaw_delta = math.atan2(math.sin(yaw_delta), math.cos(yaw_delta))
            before = time.monotonic()
            (await client.post("/stop")).raise_for_status()
            stop_seconds = time.monotonic() - before
            await asyncio.sleep(1)
            stopped = (await client.get("/state")).json()
            report = {
                "speech_fixture": "synthetic eSpeak",
                "interpreter": start.get("interpreter"),
                "voice_response": response.json(),
                "voice_latency_seconds": voice_seconds,
                "walk_distance_m": displacement,
                "walk_upright": walked["upright"],
                "turn_response": turn.json(),
                "left_turn_radians": yaw_delta,
                "stop_http_seconds": stop_seconds,
                "stopped_speed_m_s": math.hypot(*stopped["velocity"][:2]),
                "simulation_overruns": stopped["overruns"],
                "active_duration_after_stop": stopped["command_remaining"],
                "passed": displacement > 0.25
                and walked["upright"]
                and yaw_delta > 0.15
                and stopped["command_remaining"] == 0
                and math.hypot(*stopped["velocity"][:2]) < 0.03,
            }
            args.report.parent.mkdir(exist_ok=True, parents=True)
            args.report.write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(report, indent=2), flush=True)
            listener.cancel()
            if not report["passed"]:
                raise SystemExit("Live demo acceptance failed; inspect recorded evidence")


if __name__ == "__main__":
    asyncio.run(main())
