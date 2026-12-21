"""Local entry point; run `uv run microduck demo` for the complete application."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time

import httpx

from microduck.assets import ROOT


def require_assets() -> None:
    needed = [ROOT / "godot/assets/robot/robot.json", ROOT / "artifacts/policies/velstand.onnx"]
    if not all(path.exists() for path in needed):
        raise SystemExit("Missing assets. First run: uv run microduck setup")


def needs_import(project):
    """Avoid launching the Godot editor again for unchanged, imported meshes."""
    imported = project / ".godot" / "imported"
    meshes = project / "assets" / "robot"
    for source in [*meshes.glob("*.obj"), meshes / "microduck.glb"]:
        sidecar = source.with_suffix(source.suffix + ".import")
        if not source.is_file() or not sidecar.is_file():
            return True
        suffix = ".mesh" if source.suffix == ".obj" else ".scn"
        stamp = source.stat().st_mtime_ns
        if not any(
            path.stat().st_mtime_ns >= stamp and path.with_suffix(suffix).is_file()
            for path in imported.glob(source.name + "-*.md5")
        ):
            return True
    return False


def demo(args) -> None:
    require_assets()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", 8765))
        except OSError as exc:
            raise SystemExit(
                "Port 8765 is already in use. Close the existing service before running demo, "
                "or open its viewer with: godot --path godot"
            ) from exc
    godot = shutil.which("godot") or shutil.which("godot4")
    if not godot:
        raise SystemExit("Install Godot 4.4+ and add godot or godot4 to PATH.")
    # The generated resources are only usable after the editor's first import.
    if needs_import(ROOT / "godot"):
        subprocess.run(
            [godot, "--headless", "--path", str(ROOT / "godot"), "--editor", "--import"],
            check=True,
            timeout=180,
        )
    log_dir = ROOT / "artifacts/logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    mode_flags = [f"--{args.mode}"] if args.mode else []
    with (log_dir / "service.log").open("a") as log:
        service = subprocess.Popen(
            [sys.executable, "-m", "microduck.cli", "serve", *mode_flags],
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(150):
                if service.poll() is not None:
                    raise SystemExit("Service failed; see artifacts/logs/service.log")
                try:
                    response = httpx.get(
                        "http://127.0.0.1:8765/health", timeout=0.5, trust_env=False
                    )
                    if response.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                raise SystemExit("Service startup timed out; see artifacts/logs/service.log")
            mode = response.json()["interpreter"]
            print(
                f"Pip Forest ready · {mode} commands. Close the window or press Ctrl+C to stop.",
                flush=True,
            )
            viewer = [godot, "--path", str(ROOT / "godot")]
            if args.pip:
                viewer.extend(["--", "--pip"])
            subprocess.run(viewer, check=True)
        finally:
            service.terminate()
            try:
                service.wait(timeout=8)
            except subprocess.TimeoutExpired:
                service.kill()
                service.wait()


def doctor() -> None:
    import importlib.metadata

    from .commands import RAON_MODEL
    from .vision_model import MODEL_FILE

    result = {
        "python": sys.version.split()[0],
        "godot": shutil.which("godot") or shutil.which("godot4"),
        "zoicode": shutil.which("zoicode"),
        "ffmpeg": shutil.which("ffmpeg"),
        "raon_model": os.environ.get("RAON_MODEL", "").strip() or RAON_MODEL,
        "vision_model_ready": (ROOT / MODEL_FILE).exists(),
        "display": bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
        "policy_ready": (ROOT / "artifacts/policies/velstand.onnx").exists(),
        "robot_ready": (ROOT / "godot/assets/robot/robot.json").exists(),
        "packages": {
            name: importlib.metadata.version(name)
            for name in ["mujoco", "onnxruntime", "faster-whisper", "better-actuator-models"]
        },
    }
    print(json.dumps(result, indent=2))


def main() -> None:
    # Forward training options verbatim. argparse REMAINDER does not accept an
    # initial unknown --flag, so dispatch these two subcommands before parsing.
    if len(sys.argv) > 1 and sys.argv[1] in ("train", "evaluate"):
        subprocess.run(
            [sys.executable, "-m", "microduck.training", *sys.argv[1:]],
            cwd=ROOT,
            check=True,
        )
        return
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup", help="Fetch pinned robot and policy; export Godot assets and world")
    launch = sub.add_parser("demo", help="Launch service and interactive Godot forest together")
    launch.add_argument("--pip", action="store_true", help="Start with the Pip shell (M to switch)")
    serve = sub.add_parser("serve", help="Run local physics/voice API on 127.0.0.1:8765")
    for command in (launch, serve):
        group = command.add_mutually_exclusive_group()
        group.add_argument(
            "--local",
            dest="mode",
            action="store_const",
            const="local",
            help="Use built-in commands only, without a key or network call",
        )
        group.add_argument(
            "--raon",
            dest="mode",
            action="store_const",
            const="raon",
            help="Use Raon through zoicode (default when installed)",
        )
    sub.add_parser("doctor", help="Report local dependencies without exposing credentials")
    say = sub.add_parser("say", help="Send text to the running demo")
    say.add_argument("text", nargs="+")
    sub.add_parser("stop", help="Stop robot immediately, without waiting for Raon")
    sub.add_parser("reset", help="Reset the simulated robot")
    voice = sub.add_parser("listen", help="Record a bounded voice command through the service")
    voice.add_argument("--seconds", type=float, default=4)
    sub.add_parser("prepare-voice", help="Download local CPU Whisper model")
    vision = sub.add_parser("prepare-vision", help="Verify or rebuild the local camera model")
    vision.add_argument(
        "--retrain", action="store_true", help="Train the camera detector from random weights"
    )
    train = sub.add_parser("train", help="Train CPU command adapter in actual MuJoCo rollouts")
    train.add_argument("options", nargs=argparse.REMAINDER)
    evaluate = sub.add_parser("evaluate", help="Evaluate the physical controller")
    evaluate.add_argument("options", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.command == "setup":
        from microduck.assets import setup

        setup()
    elif args.command == "doctor":
        doctor()
    elif args.command == "demo":
        demo(args)
    elif args.command == "serve":
        require_assets()
        import uvicorn

        from .commands import LocalInterpreter, RaonInterpreter
        from .service import create_app

        available = shutil.which("zoicode")
        if args.mode == "raon" and not available:
            raise SystemExit("Install zoicode and run zoicode --setup, or use --local.")
        use_raon = args.mode != "local" and bool(available)
        interpreter = RaonInterpreter(ROOT) if use_raon else LocalInterpreter()
        if use_raon:
            print(
                "Raon mode sends text, simulated pose, map and camera summaries through "
                "Zoicode. Use --local to stay offline.",
                flush=True,
            )
        else:
            print("Local commands enabled. No language API calls.", flush=True)
        uvicorn.run(
            create_app(interpreter=interpreter),
            host="127.0.0.1",
            port=8765,
            ws_max_size=16_384,
            ws_max_queue=2,
            ws_per_message_deflate=False,
            proxy_headers=False,
        )
    elif args.command == "prepare-voice":
        from faster_whisper import WhisperModel

        WhisperModel(
            os.environ.get("MICRODUCK_WHISPER_MODEL", "tiny"),
            device="cpu",
            compute_type="int8",
            cpu_threads=4,
            download_root=str(ROOT / "artifacts/cache/whisper"),
        )
        print("Local Whisper model ready.")
    elif args.command == "prepare-vision":
        from microduck.vision_model import prepare

        prepare(ROOT, retrain=args.retrain)
        print("Local camera perception model ready.")
    elif args.command in ("train", "evaluate"):
        subprocess.run(
            [sys.executable, "-m", "microduck.training", args.command, *args.options],
            cwd=ROOT,
            check=True,
        )
    else:
        with httpx.Client(base_url="http://127.0.0.1:8765", timeout=100, trust_env=False) as client:
            if args.command == "say":
                response = client.post("/command", json={"text": " ".join(args.text)})
            elif args.command == "listen":
                if not 0.5 <= args.seconds <= 15:
                    raise SystemExit("--seconds must be between 0.5 and 15")
                client.post("/voice/start").raise_for_status()
                print(f"Listening for {args.seconds:g} seconds…", flush=True)
                time.sleep(args.seconds)
                response = client.post("/voice/stop")
            else:
                response = client.post("/" + args.command)
            response.raise_for_status()
            print(json.dumps(response.json(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (httpx.HTTPError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc)) from exc
