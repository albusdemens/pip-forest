#!/usr/bin/env python3
"""Render the 20-second Godot assembly movie, then encode a shareable MP4.

Run: python3 scripts/render_explosion.py
Requires Godot 4, FFmpeg, and a graphical display. No physics service is needed.
"""

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument(
        "--output", type=Path, default=root / "artifacts/video/microduck-explosion-1080p.mp4"
    )
    args = parser.parse_args()
    if args.fps <= 0:
        parser.error("--fps must be positive")
    godot = shutil.which("godot") or shutil.which("godot4")
    ffmpeg = shutil.which("ffmpeg")
    if not godot or not ffmpeg:
        parser.error("Godot 4 and FFmpeg must be installed")
    output = args.output.resolve()
    if output.exists():
        parser.error(f"Output already exists: {output}. Choose a new --output path.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="microduck-movie-") as temporary:
        staging = Path(temporary)
        project = staging / "project"
        project.mkdir()
        # Movie Maker reads viewport dimensions before scene _ready(). A tiny
        # separate project sets recording size without changing the forest app.
        (project / "project.godot").write_text(
            "config_version=5\n\n[application]\n"
            'config/name="Microduck Movie"\n'
            'run/main_scene="res://scenes/explosion.tscn"\n\n'
            "[display]\nwindow/size/viewport_width=1920\n"
            "window/size/viewport_height=1080\n"
            "window/size/window_width_override=1920\n"
            "window/size/window_height_override=1080\n"
            'window/stretch/mode="canvas_items"\n\n'
            '[rendering]\nrenderer/rendering_method="gl_compatibility"\n'
            "anti_aliasing/quality/msaa_3d=2\n",
            encoding="utf-8",
        )
        # Copy assets to keep both resource imports and their sidecars isolated.
        for directory in ("assets", "scripts", "scenes", "shaders"):
            shutil.copytree(root / "godot" / directory, project / directory)
        subprocess.run([godot, "--headless", "--path", str(project), "--import"], check=True)
        movie = staging / "render.avi"
        subprocess.run(
            [
                godot,
                "--path",
                str(project),
                "--scene",
                "res://scenes/explosion.tscn",
                "--audio-driver",
                "Dummy",
                "--resolution",
                "1920x1080",
                "--fixed-fps",
                str(args.fps),
                "--disable-vsync",
                "--write-movie",
                str(movie),
                "--quit-after",
                str(args.fps * 20),
            ],
            check=True,
        )
        subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "warning",
                "-n",
                "-i",
                str(movie),
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "slow",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                "-metadata",
                "title=Microduck | Exploded Assembly",
                "-metadata",
                (
                    "comment=Microduck © Pollen Robotics. https://github.com/pollen-robotics/microduck_rl "
                    "Converted to OBJ and animated as an exploded assembly in Godot. "
                    "CC BY-NC-SA 4.0. https://creativecommons.org/licenses/by-nc-sa/4.0/"
                ),
                str(output),
            ],
            check=True,
        )
    credits = root / "godot/assets/robot/ATTRIBUTION.txt"
    output.with_suffix(".ATTRIBUTION.txt").write_text(
        credits.read_text() + "Animated in Godot as an exploded assembly.\n"
    )
    print(f"Video saved: {output}")


if __name__ == "__main__":
    main()
