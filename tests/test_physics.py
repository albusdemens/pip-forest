import math

import mujoco
import numpy as np
import pytest

from microduck.physics import POLICY, CommandAdapter, Simulation


def test_stop_bypasses_filter_and_bad_parameters_rejected():
    adapter = CommandAdapter({"tau": 0.5, "forward_scale": 3.0})
    assert 0 < adapter.apply([0.15, 0, 0], 0.02)[0] < 0.45
    assert np.array_equal(adapter.apply([0, 0, 0], 0.02), [0, 0, 0])
    with pytest.raises(ValueError):
        CommandAdapter({"forward_scale": float("nan")})
    with pytest.raises(ValueError):
        CommandAdapter({"tau": -1})


def test_stationary_turn_calibration_does_not_change_moving_turns():
    adapter = CommandAdapter(
        {"turn_scale": 1.1, "stationary_left_scale": 1.7, "stationary_right_scale": 1.3}
    )
    assert adapter.apply([0, 0, 0.5], 0.02)[2] == pytest.approx(0.85)
    assert adapter.apply([0, 0, -0.5], 0.02)[2] == pytest.approx(-0.65)
    assert adapter.apply([0.15, 0, 0.5], 0.02)[2] == pytest.approx(0.55)
    with pytest.raises(ValueError):
        CommandAdapter({"stationary_left_scale": 9})


@pytest.fixture(scope="module")
def sim():
    if not POLICY.exists():
        pytest.skip("Run microduck setup for physical integration tests")
    return Simulation(
        world={"size_m": 100, "trees": [{"x": 5, "y": 7, "radius": 0.3, "height": 6}]}
    )


def test_model_contract_and_forest_collisions(sim):
    assert sim.model.nu == 14
    assert sim.policy.get_observations().shape == (61,)
    assert np.allclose(sim.model.geom("floor").size, [50, 50, 0.05])
    assert np.allclose(sim.model.geom("tree_0").pos, [5, 7, 3])
    assert sim.model.geom("tree_0").contype[0] == 1
    assert np.all(sim.model.actuator_biastype == mujoco.mjtBias.mjBIAS_NONE)


def test_walking_moves_from_contact_physics_and_reset_clears_history(sim):
    sim.adapter = CommandAdapter({"forward_scale": 3.0})
    sim.reset()
    start = sim.data.qpos.copy()
    for _ in range(300):
        sim.step([0.15, 0, 0])
    state = sim.state()
    assert state["upright"]
    assert state["position"][0] > 0.35
    assert math.isclose(state["time"], 6, abs_tol=1e-8)
    assert not np.allclose(sim.data.qpos[7:], start[7:])
    assert len(state["bodies"]) == sim.model.nbody - 1
    assert np.allclose(state["bodies"]["trunk_base"]["position"], state["position"])
    sim.reset()
    assert np.allclose(sim.data.qpos, start)
    assert np.array_equal(sim.policy.last_action, np.zeros(14))
    assert np.array_equal(sim.adapter.value, np.zeros(3))


def test_invalid_steps_cannot_corrupt_simulation(sim):
    sim.reset()
    for command, dt in [([math.nan, 0, 0], 0.02), ([1, 2], 0.02), ([0, 0, 0], 0.03)]:
        with pytest.raises(ValueError):
            sim.step(command, dt)
    assert sim.data.time == 0
