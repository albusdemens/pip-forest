"""CPU MuJoCo + the official Microduck policy and identified XL330 actuators.

Coordinates are MuJoCo's right-handed Z-up convention. Godot alone converts
them to Y-up. The policy, observation layout and BAM constants come from the
pinned Pollen Robotics inference script (Apache-2.0), not a guessed gait.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import math
from pathlib import Path
from types import SimpleNamespace

import mujoco
import numpy as np
import onnxruntime as ort

ROOT = Path(__file__).resolve().parents[2]
UPSTREAM = ROOT / "vendor/microduck_rl"
POLICY = ROOT / "artifacts/policies/velstand.onnx"
DEFAULT_ADAPTER = {"forward_scale": 1.0, "lateral_scale": 1.0, "turn_scale": 1.0, "tau": 0.0}


def _load_inference():
    source = UPSTREAM / "scripts/infer_policy.py"
    if not source.is_file():
        raise FileNotFoundError("Official robot assets are missing. Run: uv run microduck setup")
    spec = importlib.util.spec_from_file_location("microduck_upstream_inference", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def session(path):
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        return ort.InferenceSession(
            str(path), sess_options=options, providers=["CPUExecutionProvider"]
        )

    # Local module binding, not a process-wide monkey patch.
    module.ort = SimpleNamespace(InferenceSession=session)
    return module


class CommandAdapter:
    """Trained command gains, optional directional turn gains, and fixed lateral scale."""

    def __init__(self, parameters: dict | None = None):
        self.parameters = DEFAULT_ADAPTER | (parameters or {})
        stationary_keys = {"stationary_left_scale", "stationary_right_scale"}
        if set(self.parameters) - set(DEFAULT_ADAPTER) - stationary_keys:
            raise ValueError("Unknown adapter parameter")
        p = self.parameters
        if not all(math.isfinite(float(v)) for v in p.values()):
            raise ValueError("Adapter parameters must be finite")
        if not all(0.5 <= p[k] <= 4.0 for k in ("forward_scale", "lateral_scale", "turn_scale")):
            raise ValueError("Adapter scales must be between 0.5 and 4")
        if not all(0.5 <= p.get(k, 1.0) <= 4.0 for k in stationary_keys):
            raise ValueError("Stationary turn scales must be between 0.5 and 4")
        if not 0 <= p["tau"] <= 0.5:
            raise ValueError("Adapter time constant must be in [0, 0.5] seconds")
        self.value = np.zeros(3)

    def reset(self):
        self.value[:] = 0

    def apply(self, command, dt):
        p = self.parameters
        turn_scale = p["turn_scale"]
        if not np.any(np.asarray(command)[:2]):
            key = "stationary_left_scale" if command[2] > 0 else "stationary_right_scale"
            turn_scale = p.get(key, turn_scale)
        target = np.asarray(command, dtype=float) * [
            p["forward_scale"],
            p["lateral_scale"],
            turn_scale,
        ]
        # The upstream policies have a measured low-command deadband. Their
        # own velstand training notes document command remapping up to 2.4
        # rad/s. These are policy inputs, not promised physical velocities.
        target = np.clip(target, [-0.6, -0.4, -2.4], [0.6, 0.4, 2.4])
        if not np.any(command):
            # A stop request never waits for a learned smoothing filter.
            self.value[:] = 0
        else:
            alpha = 1.0 if p["tau"] == 0 else -math.expm1(-dt / p["tau"])
            self.value += alpha * (target - self.value)
        return self.value.copy()


class Simulation:
    """One independent physical world; advance at fixed 50 Hz control ticks."""

    def __init__(
        self,
        world: dict | None = None,
        adapter: dict | None = None,
        policy_path: Path | str = POLICY,
    ):
        if not Path(policy_path).is_file():
            raise FileNotFoundError("Walking policy missing. Run: uv run microduck setup")
        from bam.mujoco import MujocoController

        self.upstream = _load_inference()
        self.adapter = CommandAdapter(adapter)
        self.world = world or {"size_m": 100.0, "trees": []}
        self.bam = self.upstream.load_bam_model(200.0, 7.4, None)
        spec = mujoco.MjSpec.from_file(str(UPSTREAM / self.upstream.MICRODUCK_XML))
        spec.option.timestep = 0.005
        # Mirror upstream load_mujoco_with_bam, adding the shared world before
        # compile so the visible trunks really participate in contact physics.
        limit = self.bam.actuator.vin * self.bam.kt.value / self.bam.R.value
        names = []
        for act in spec.actuators:
            target = act.target.name if hasattr(act.target, "name") else str(act.target)
            if target.startswith("passive_"):
                continue
            act.set_to_motor()
            act.forcelimited = True
            act.forcerange = (-limit, limit)
            act.ctrllimited = False
            act.gear = [1, 0, 0, 0, 0, 0]
            names.append(act.name)
            joint = next(j for j in spec.joints if j.name == target)
            joint.damping = np.zeros((3, 1))
            joint.frictionloss = 0
            joint.solref_friction = self.upstream.BAM_STIFF_SOLREF_FRICTION
            joint.solimp_friction = self.upstream.BAM_STIFF_SOLIMP_FRICTION
        half = float(self.world.get("size_m", 100)) / 2
        floor = next(g for g in spec.geoms if g.name == "floor")
        floor.type = mujoco.mjtGeom.mjGEOM_BOX
        floor.size = [half, half, 0.05]
        floor.pos = [0, 0, -0.05]
        for i, tree in enumerate(self.world.get("trees", [])):
            height = float(tree["height"])
            spec.worldbody.add_geom(
                name=f"tree_{i}",
                type=mujoco.mjtGeom.mjGEOM_CYLINDER,
                pos=[tree["x"], tree["y"], height / 2],
                size=[tree["radius"], height / 2, 0],
                contype=1,
                conaffinity=1,
                friction=[0.8, 0.005, 0.0001],
            )
        # A low invisible fence is a physical fallback for the navigation limit.
        for axis in range(2):
            for sign in (-1, 1):
                size = [half + 0.1, half + 0.1, 0.3]
                size[axis] = 0.05
                pos = [0, 0, 0.3]
                pos[axis] = sign * (half + 0.05)
                spec.worldbody.add_geom(
                    name=f"boundary_{axis}_{sign}",
                    type=mujoco.mjtGeom.mjGEOM_BOX,
                    size=size,
                    pos=pos,
                )
        self.model = spec.compile()
        self.data = mujoco.MjData(self.model)
        self.controller = MujocoController(
            self.bam, names, self.model, self.data, vin_drop_gain=0.1, vin_min=6.0
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.policy = self.upstream.PolicyInference(
                self.model,
                self.data,
                walking_onnx_path=str(policy_path),
                bam_ctrl=self.controller,
                use_projected_gravity=True,
                new_cmd_obs=True,
            )
        if self.policy.ort_session.get_inputs()[0].shape[-1] != 61:
            raise ValueError("Expected official 61-observation policy contract")
        if self.model.nu != 14:
            raise ValueError("Expected 14 policy-controlled joints")
        self.root_id = self.model.body("trunk_base").id
        self.body_ids = {self.model.body(i).name: i for i in range(1, self.model.nbody)}
        self.floor_id = self.model.geom("floor").id
        self._default_friction = self.model.geom_friction.copy()
        self.reset()

    def reset(self, seed: int = 0, friction: float = 1.0, perturbation: float = 0.0):
        rng = np.random.default_rng(seed)
        mujoco.mj_resetData(self.model, self.data)
        self.model.geom_friction[:] = self._default_friction
        self.model.geom_friction[self.floor_id, 0] *= friction
        self.data.qpos[:7] = [0, 0, 0.125, 1, 0, 0, 0]
        self.data.qpos[self.policy.joint_qpos_indices] = self.policy.default_pose
        if perturbation:
            self.data.qpos[self.policy.joint_qpos_indices] += rng.normal(0, perturbation, 14)
        self.controller.reset(self.data.qpos)
        self.policy.last_action[:] = 0
        self.policy.vel_cmd[:] = 0
        self.policy._update_command()
        self.policy.set_position_targets(self.policy.default_pose)
        self.adapter.reset()
        mujoco.mj_forward(self.model, self.data)
        return self.state()

    def step(self, command=(0.0, 0.0, 0.0), dt: float = 0.02):
        command = np.asarray(command, dtype=float)
        if command.shape != (3,) or not np.isfinite(command).all():
            raise ValueError("Command must be three finite velocities")
        ticks = round(dt / 0.02)
        if ticks < 1 or ticks > 50 or not math.isclose(dt, ticks * 0.02, abs_tol=1e-9):
            raise ValueError("dt must be a positive multiple of 0.02, at most one second")
        for _ in range(ticks):
            adapted = self.adapter.apply(command, 0.02)
            self.policy.vel_cmd[:] = adapted
            self.policy._update_command()
            action = self.policy.infer()
            if not np.isfinite(action).all():
                raise RuntimeError("Policy returned non-finite joint actions")
            self.policy.apply_action(action)
            for _ in range(4):
                self.controller.update()
                mujoco.mj_step(self.model, self.data)
            if not np.isfinite(self.data.qpos).all():
                raise RuntimeError("Physics became non-finite")
        # mj_step leaves Cartesian transforms at the beginning of the last
        # substep; refresh before exposing render/evaluation state.
        mujoco.mj_forward(self.model, self.data)

    def state(self):
        p = self.data.xpos[self.root_id]
        q = self.data.xquat[self.root_id]
        upright = bool(self.data.xmat[self.root_id, 8] > 0.55 and p[2] > 0.075)
        return {
            "time": float(self.data.time),
            "position": p.tolist(),
            "quaternion": q.tolist(),
            "velocity": self.data.qvel[:3].tolist(),
            "upright": upright,
            "bodies": {
                name: {
                    "position": self.data.xpos[i].tolist(),
                    "quaternion": self.data.xquat[i].tolist(),
                }
                for name, i in self.body_ids.items()
            },
        }

    def body_velocity(self):
        """Forward/lateral velocity and yaw rate in the trunk frame."""
        rotation = self.data.xmat[self.root_id].reshape(3, 3)
        velocity = rotation.T @ self.data.qvel[:3]
        return np.array([velocity[0], velocity[1], self.data.qvel[5]])
