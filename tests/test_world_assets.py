import numpy as np

from microduck.assets import transform
from microduck.world import generate_world


def test_world_is_reproducible_bounded_and_has_clear_start():
    world = generate_world()
    assert world == generate_world()
    assert world != generate_world(seed=7)
    assert world["size_m"] == 100
    assert len(world["trees"]) == 360
    for tree in world["trees"]:
        assert abs(tree["x"]) + tree["radius"] < 50
        assert abs(tree["y"]) + tree["radius"] < 50
        assert np.hypot(tree["x"], tree["y"]) > 5


def test_mujoco_to_godot_is_a_proper_rotation():
    # All link positions/quaternions remain in MuJoCo coordinates below this root.
    root = transform([0, 0, 0], [np.sqrt(0.5), -np.sqrt(0.5), 0, 0])
    assert np.allclose(root @ [1, 2, 3, 1], [1, 3, -2, 1])
    assert np.isclose(np.linalg.det(root[:3, :3]), 1)


def test_converted_meshes_include_attribution_and_sharealike_license():
    import json
    import struct

    import pytest

    from microduck.assets import MODEL_LICENSE, ROBOT_SOURCE, ROOT

    output = ROOT / "godot/assets/robot"
    if not (output / "robot.json").is_file():
        pytest.skip("Run microduck setup to check generated models")
    data = json.loads((output / "robot.json").read_text())
    assert data["license"] == "CC-BY-NC-SA-4.0"
    assert data["attribution"] == "Pollen Robotics"
    assert data["license_url"] == MODEL_LICENSE and data["source_url"] == ROBOT_SOURCE
    meshes = list(output.glob("*.obj"))
    assert meshes
    for mesh in meshes:
        with mesh.open() as obj:
            first = obj.readline()
        assert first.startswith("#") and ROBOT_SOURCE in first and MODEL_LICENSE in first
        assert "Pollen Robotics" in first and "Adapted" in first
    with (output / "microduck.glb").open("rb") as file:
        magic, version, _, size, kind = struct.unpack("<4sIII4s", file.read(20))
        assert (magic, version, kind) == (b"glTF", 2, b"JSON")
        asset = json.loads(file.read(size))["asset"]
    assert "Pollen Robotics" in asset["copyright"]
    assert asset["extras"]["source"] == ROBOT_SOURCE
    assert asset["extras"]["license"] == MODEL_LICENSE
    assert "Adapted" in asset["extras"]["attribution"]
    assert (output / "CC-BY-NC-SA-4.0.txt").read_bytes() == (
        ROOT / "LICENSES/CC-BY-NC-SA-4.0.txt"
    ).read_bytes()
