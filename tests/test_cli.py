import subprocess
import sys


def test_training_flags_are_forwarded():
    result = subprocess.run(
        [sys.executable, "-m", "microduck.cli", "train", "--generations", "0"],
        capture_output=True,
        check=False,
        text=True,
        timeout=15,
    )
    assert result.returncode != 0
    assert "Need population" in result.stderr
    assert "unrecognized arguments" not in result.stderr


def test_evaluation_help_reaches_training_parser():
    result = subprocess.run(
        [sys.executable, "-m", "microduck.cli", "evaluate", "--help"],
        capture_output=True,
        check=False,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0
    assert "--adapter" in result.stdout


def test_import_cache_needs_both_sidecar_and_compiled_mesh(tmp_path):
    from microduck.cli import needs_import

    folder = tmp_path / "assets/robot"
    folder.mkdir(parents=True)
    imported = tmp_path / ".godot/imported"
    imported.mkdir(parents=True)
    assert needs_import(tmp_path)
    for file, suffix in (("head.obj", ".mesh"), ("microduck.glb", ".scn")):
        (folder / file).touch()
        (folder / (file + ".import")).touch()
        (imported / (file + "-123.md5")).touch()
        (imported / (file + "-123" + suffix)).touch()
    assert not needs_import(tmp_path)
    (imported / "head.obj-123.mesh").unlink()
    assert needs_import(tmp_path)
