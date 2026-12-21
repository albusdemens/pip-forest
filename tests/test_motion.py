"""Physical regression tests. The clock runs at simulated speed without API calls."""

import json
import math
from pathlib import Path

import mujoco
import pytest

from microduck.commands import Intent, Plan, yaw_from_quaternion
from microduck.physics import POLICY, Simulation
from microduck.service import Runtime
from microduck.world import generate_world, load_world, trail_y

ROOT = Path(__file__).resolve().parents[1]


def test_minimap_uses_current_generated_paths():
    world = load_world()
    assert world["paths"] == generate_world()["paths"]
    for x, y in world["paths"]["woodland"]:
        assert y == pytest.approx(trail_y(x), abs=0.0001)


@pytest.fixture(scope="module")
def robot():
    if not POLICY.exists():
        pytest.skip("Run microduck setup to test physical movement")
    return Simulation(
        world=load_world(),
        adapter=json.loads((ROOT / "artifacts/training/adapter.json").read_text()),
    )


def start(robot, y=0, heading=0):
    robot.reset()
    robot.data.qpos[1] = y
    robot.data.qpos[3:7] = [math.cos(heading / 2), 0, 0, math.sin(heading / 2)]
    mujoco.mj_forward(robot.model, robot.data)
    robot.step(dt=1)
    robot.step(dt=1)
    return Runtime(robot, robot.world, clock=lambda: robot.data.time)


def execute(runtime, command, limit):
    runtime.apply(command, runtime.epoch, "test")
    observed = set()
    for _ in range(limit * 50):
        observed.add(runtime.active.index)
        runtime.tick()
        assert runtime.snapshot["upright"]
        if runtime.active is None:
            assert not runtime.status.startswith("Stopped")
            return observed
    pytest.fail(f"Did not finish within {limit} simulated seconds ({runtime.status})")


@pytest.mark.parametrize("vx", [0.15, -0.15])
def test_measured_walk_holds_starting_heading(robot, vx):
    runtime = start(robot)
    execute(runtime, Intent(action="walk", vx=vx, distance_m=1), 12)
    x, y = runtime.snapshot["position"][:2]
    assert x == pytest.approx(math.copysign(1.0, vx), abs=0.06)
    assert abs(y) < 0.08


def test_slow_backward_motion_overcomes_policy_deadband(robot):
    runtime = start(robot)
    execute(runtime, Intent(action="walk", vx=-0.10, duration=4), 5)
    assert -0.6 < runtime.snapshot["position"][0] < -0.20


@pytest.mark.parametrize(("offset", "heading", "sign"), [(0, 0, 1), (-1, math.pi, -1)])
def test_turn_then_join_real_path_in_either_direction(robot, offset, heading, sign):
    runtime = start(robot, offset, heading)
    command = Plan(
        steps=(
            Intent(action="turn", angle_deg=15),
            Intent(action="follow", target="woodland", duration=19),
        )
    )
    assert execute(runtime, command, 24) == {0, 1}
    x, y = runtime.snapshot["position"][:2]
    assert x * sign > 0.8
    assert abs(y - trail_y(x)) < 0.12


def test_measured_turn_crosses_heading_wrap_and_ends_upright(robot):
    runtime = start(robot, heading=math.radians(160))
    execute(runtime, Intent(action="turn", angle_deg=90), 6)
    robot.step(dt=1)
    state = robot.state()
    assert state["upright"]
    assert math.degrees(yaw_from_quaternion(state["quaternion"])) == pytest.approx(-110, abs=12)
