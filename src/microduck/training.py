"""Reproducible CPU command-adapter learning in real MuJoCo rollouts.

The upstream neural network stays frozen. Cross-entropy search trains three
command-conditioning parameters (lateral scale stays fixed at one).
The optional calibrate-turns stage fits separate stationary left/right gains.
Each stage evaluates frozen parameters on disjoint held-out cases.
No render animation, kinematic translation, or synthesized scores are involved.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import multiprocessing
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import mujoco
import numpy as np

from .physics import DEFAULT_ADAPTER, POLICY, ROOT, CommandAdapter, Simulation

KEYS = tuple(DEFAULT_ADAPTER)
LOW = np.array([0.5, 1.0, 0.5, 0.0])
HIGH = np.array([4.0, 1.0, 4.0, 0.5])
_SIM = None


def cases(split="train", seconds=12.0):
    """Disjoint commands, seeds, friction levels; each episode ends in a stop."""
    if split in ("final", "release"):
        commands = [
            (0.15, 0, 0),
            (0.17, 0, 0),
            (0.21, 0, 0),
            (-0.14, 0, 0),
            (0, 0, 0.7),
            (0, 0, -0.7),
            (0.15, 0, 0.5),
            (0.19, 0, -0.5),
            (0, 0, 0),
            (0.11, 0, 0),
        ]
        seed_offset = 4000 if split == "release" else 1000
        frictions = [0.92, 1.12, 1.22] if split == "release" else [0.95, 1.15, 1.25]
        return [
            {
                "seed": seed_offset + i,
                "friction": frictions[i % 3],
                "command": list(commands[i % len(commands)]),
                "seconds": seconds,
            }
            for i in range(30)
        ]
    if split == "train":
        commands = [
            (0.12, 0, 0),
            (0.20, 0, 0),
            (-0.16, 0, 0),
            (0, 0, 0.65),
            (0, 0, -0.65),
            (0.14, 0, 0.35),
        ]
        return [
            {
                "seed": i + 10,
                "friction": [0.85, 1.10][i % 2],
                "command": list(command),
                "seconds": seconds,
            }
            for i, command in enumerate(commands)
        ]
    if split != "holdout":
        raise ValueError("Unknown evaluation split")
    commands = [
        (0.15, 0, 0),
        (0.18, 0, 0),
        (0.23, 0, 0),
        (-0.13, 0, 0),
        (0, 0, 0.5),
        (0, 0, -0.8),
        (0.16, 0, 0.45),
        (0.17, 0, -0.4),
        (0, 0, 0),
        (0.1, 0, 0),
    ]
    return [
        {
            "seed": 100 + i,
            "friction": [0.9, 1.05, 1.2][i % 3],
            "command": list(commands[i % len(commands)]),
            "seconds": seconds,
        }
        for i in range(20)
    ]


def _foot_slip(sim):
    """Tangential foot-site speed while the corresponding sole touches ground."""
    values = []
    floor = sim.floor_id
    for side in ("left", "right"):
        sid = mujoco.mj_name2id(sim.model, mujoco.mjtObj.mjOBJ_SITE, f"{side}_foot")
        bid = int(sim.model.site_bodyid[sid])
        touching = any(
            (c.geom1 == floor and sim.model.geom_bodyid[c.geom2] == bid)
            or (c.geom2 == floor and sim.model.geom_bodyid[c.geom1] == bid)
            for c in sim.data.contact
        )
        if touching:
            velocity = np.zeros(6)
            mujoco.mj_objectVelocity(
                sim.model, sim.data, mujoco.mjtObj.mjOBJ_SITE, sid, velocity, 0
            )
            values.append(float(np.linalg.norm(velocity[3:5])))
    return float(np.mean(values)) if values else 0.0


def rollout(sim, case, *, trace=False):
    sim.reset(seed=case["seed"], friction=case["friction"], perturbation=0.002)
    for _ in range(50):
        sim.step()
    command = np.asarray(case["command"], dtype=float)
    steps = round(case["seconds"] / 0.02)
    errors, yaw_errors, velocities, powers, slips, records = [], [], [], [], [], []
    raw_errors, raw_yaw_errors = [], []
    filtered_velocity = np.zeros(3)
    fallen = False
    min_height = 1.0
    joint_limit_excess = 0.0
    ranges = sim.model.jnt_range[sim.model.actuator_trnid[:, 0]]
    for i in range(steps + 100):
        desired = command if i < steps else np.zeros(3)
        sim.step(desired)
        measured = sim.body_velocity()
        # A biped's trunk sways every step. Score commanded travel at 0.25s
        # bandwidth so stationary behavior is not rewarded for lacking normal
        # gait oscillations. Preserve unfiltered metrics and traces as evidence.
        filtered_velocity += (1 - np.exp(-0.02 / 0.25)) * (measured - filtered_velocity)
        height = float(sim.data.xpos[sim.root_id, 2])
        up = float(sim.data.xmat[sim.root_id, 8])
        fallen |= height < 0.075 or up < 0.55
        min_height = min(min_height, height)
        q = sim.data.qpos[sim.policy.joint_qpos_indices]
        joint_limit_excess = max(
            joint_limit_excess, float(np.maximum(ranges[:, 0] - q, q - ranges[:, 1]).max())
        )
        if 50 <= i < steps:
            errors.append(float(np.linalg.norm(filtered_velocity[:2] - desired[:2])))
            yaw_errors.append(abs(float(filtered_velocity[2] - desired[2])))
            raw_errors.append(float(np.linalg.norm(measured[:2] - desired[:2])))
            raw_yaw_errors.append(abs(float(measured[2] - desired[2])))
            velocities.append(measured.tolist())
            powers.append(float(np.abs(sim.data.qfrc_actuator * sim.data.qvel).sum()))
            if i % 5 == 0:
                slips.append(_foot_slip(sim))
        if trace and i % 5 == 0:
            records.append(
                {
                    "t": round(float(sim.data.time), 3),
                    "target": desired.tolist(),
                    "velocity": measured.tolist(),
                    "filtered_velocity": filtered_velocity.tolist(),
                    "height": height,
                    "up": up,
                }
            )
    result = dict(case) | {
        "fallen": bool(fallen),
        "linear_mae_m_s": float(np.mean(errors)),
        "yaw_mae_rad_s": float(np.mean(yaw_errors)),
        "velocity_filter_tau_s": 0.25,
        "instantaneous_linear_mae_m_s": float(np.mean(raw_errors)),
        "instantaneous_yaw_mae_rad_s": float(np.mean(raw_yaw_errors)),
        "mean_velocity": np.mean(velocities, axis=0).tolist(),
        "mean_abs_power_w": float(np.mean(powers)),
        "contact_foot_slip_m_s": float(np.mean(slips)),
        "stop_speed_m_s": float(np.linalg.norm(sim.body_velocity()[:2])),
        "min_trunk_height_m": min_height,
        "joint_limit_excess_rad": joint_limit_excess,
    }
    if trace:
        result["trace"] = records
    return result


def summarize(episodes):
    linear = float(np.mean([e["linear_mae_m_s"] for e in episodes]))
    yaw = float(np.mean([e["yaw_mae_rad_s"] for e in episodes]))
    fall_rate = float(np.mean([e["fallen"] for e in episodes]))
    return {
        "episodes": len(episodes),
        "fall_rate": fall_rate,
        "linear_mae_m_s": linear,
        "yaw_mae_rad_s": yaw,
        "mean_abs_power_w": float(np.mean([e["mean_abs_power_w"] for e in episodes])),
        "contact_foot_slip_m_s": float(np.mean([e["contact_foot_slip_m_s"] for e in episodes])),
        "stop_speed_m_s": float(np.mean([e["stop_speed_m_s"] for e in episodes])),
        # Angular errors are scaled into an interpretable body-radius speed.
        "objective": linear + 0.15 * yaw + 10 * fall_rate,
    }


def _evaluate_job(job):
    global _SIM
    parameters, episodes, trace = job
    if _SIM is None:
        _SIM = Simulation()
    _SIM.adapter = CommandAdapter(parameters)
    result = [rollout(_SIM, case, trace=trace) for case in episodes]
    return {"parameters": parameters, "summary": summarize(result), "episodes": result}


def evaluate(parameters=None, split="holdout", seconds=20.0, trace=True):
    return _evaluate_job((parameters or DEFAULT_ADAPTER, cases(split, seconds), trace))


def promotion_gate(baseline, candidate):
    """A single held-out survival regression vetoes promotion."""
    b, c = baseline["summary"], candidate["summary"]
    if not baseline["episodes"] or len(baseline["episodes"]) != len(candidate["episodes"]):
        raise ValueError("Promotion requires nonempty paired evaluation episodes")
    for be, ce in zip(baseline["episodes"], candidate["episodes"], strict=True):
        for field in ("seed", "friction", "command", "seconds"):
            if be.get(field) != ce.get(field):
                raise ValueError(f"Unpaired evaluation field: {field}")
    no_regressions = all(
        not ce["fallen"] or be["fallen"]
        for be, ce in zip(baseline["episodes"], candidate["episodes"], strict=True)
    )
    improvement = (b["objective"] - c["objective"]) / max(b["objective"], 1e-9)
    # At 15cm/s the original design calls for <=8cm/s tracking error.
    forward = [e for e in candidate["episodes"] if e["command"] == [0.15, 0, 0]]
    forward_gate = bool(forward) and all(e["linear_mae_m_s"] <= 0.08 for e in forward)
    accepted = no_regressions and c["fall_rate"] <= 0.05 and improvement >= 0.03 and forward_gate
    return {
        "accepted": accepted,
        "relative_objective_improvement": improvement,
        "no_survival_regressions": no_regressions,
        "forward_015_gate": forward_gate,
        "required_improvement": 0.03,
        "max_fall_rate": 0.05,
    }


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2) + "\n")
    temp.replace(path)


def turn_cases(split="train"):
    """Short turns, both from stance and after actual walking and stopping."""
    result = []
    for direction in (-1, 1):
        for i in range(8):
            training = split == "train"
            result.append(
                {
                    "seed": (2000 if training else 3000) + len(result),
                    "friction": ([0.88, 1.08] if training else [0.97, 1.17])[i % 2],
                    "yaw": direction * ([0.5, 0.6] if training else [0.5, 0.65])[i % 2],
                    "seconds": ([2, 4] if training else [2, 3])[i // 2 % 2],
                    "after_walking": bool(i // 4),
                }
            )
    return result


def turn_rollout(sim, case):
    sim.reset(seed=case["seed"], friction=case["friction"], perturbation=0.002)
    for _ in range(50):
        sim.step()
    if case["after_walking"]:
        for _ in range(150):
            sim.step([0.15, 0, 0])
        for _ in range(75):
            sim.step()

    def heading():
        rotation = sim.data.xmat[sim.root_id].reshape(3, 3)
        return math.atan2(rotation[1, 0], rotation[0, 0])

    previous, angle, fallen = heading(), 0.0, False
    trace = []
    for i in range(round(case["seconds"] / 0.02)):
        sim.step([0, 0, case["yaw"]])
        current = heading()
        angle += math.atan2(math.sin(current - previous), math.cos(current - previous))
        previous = current
        fallen |= not sim.state()["upright"]
        if i % 5 == 0:
            trace.append({"time": (i + 1) * 0.02, "angle_rad": angle})
    error = abs(angle / case["seconds"] - case["yaw"])
    effective = angle * math.copysign(1, case["yaw"]) >= 0.15
    return case | {
        "angle_rad": angle,
        "actual_mean_yaw_rad_s": angle / case["seconds"],
        "yaw_error_rad_s": error,
        "fallen": fallen,
        "effective_turn": effective,
        "objective": error + 5 * fallen + 0.5 * (not effective),
        "trace": trace,
    }


def calibrate_turns(output=ROOT / "artifacts/training"):
    """Fit directional stationary gains; freeze then run new short/full holdouts."""
    output = Path(output)
    base = json.loads((output / "adapter.json").read_text())
    base.pop("stationary_left_scale", None)
    base.pop("stationary_right_scale", None)
    _write(output / "adapter-before-turn-calibration.json", base)
    sim = Simulation()
    parameters = dict(base)
    grid_results = []
    for direction, name in ((1, "stationary_left_scale"), (-1, "stationary_right_scale")):
        trials = []
        for scale in np.linspace(1.2, 1.9, 15):
            sim.adapter = CommandAdapter(base | {name: float(scale)})
            episodes = [
                turn_rollout(sim, c)
                for c in turn_cases("train")
                if math.copysign(1, c["yaw"]) == direction
            ]
            score = float(np.mean([e["objective"] for e in episodes]))
            trials.append({"scale": float(scale), "objective": score, "episodes": episodes})
        best = min(trials, key=lambda item: item["objective"])
        parameters[name] = best["scale"]
        grid_results.append({"parameter": name, "selected": best["scale"], "trials": trials})
        print(
            f"Calibrated {name}={best['scale']:.3f}; training objective={best['objective']:.4f}",
            flush=True,
        )
    _write(
        output / "turn-calibration-search.json",
        {
            "algorithm": "independent directional grid search",
            "results": grid_results,
            "training_cases": turn_cases("train"),
            "holdout_cases": turn_cases("holdout"),
        },
    )
    _write(output / "turn-candidate-frozen.json", parameters)
    frozen_hash = hashlib.sha256((output / "turn-candidate-frozen.json").read_bytes()).hexdigest()
    results = {}
    for label, adapter in (("baseline", base), ("candidate", parameters)):
        sim.adapter = CommandAdapter(adapter)
        results[label] = [turn_rollout(sim, case) for case in turn_cases("holdout")]
    before = float(np.mean([e["yaw_error_rad_s"] for e in results["baseline"]]))
    after = float(np.mean([e["yaw_error_rad_s"] for e in results["candidate"]]))
    turn_gate = (
        all(e["effective_turn"] and not e["fallen"] for e in results["candidate"])
        and after < before
    )
    full_baseline = evaluate(DEFAULT_ADAPTER, split="release", seconds=20)
    full_candidate = evaluate(parameters, split="release", seconds=20)
    full_gate = promotion_gate(full_baseline, full_candidate)
    accepted = bool(turn_gate and full_gate["accepted"])
    report = {
        "accepted": accepted,
        "frozen_candidate_sha256": frozen_hash,
        "parameters": parameters,
        "short_turn_gate": turn_gate,
        "short_turn_baseline_error_rad_s": before,
        "short_turn_candidate_error_rad_s": after,
        "short_turn_trials": results,
        "full_promotion": full_gate,
        "full_baseline": full_baseline["summary"],
        "full_candidate": full_candidate["summary"],
        "note": "Fresh seeds3000+ short-turn and4000+ full episodes after directional gains frozen. Prior final-report.json describes the earlier three-coefficient adapter; this report supersedes it for release.",
    }
    _write(output / "release-baseline.json", full_baseline)
    _write(output / "release-candidate.json", full_candidate)
    _write(output / "turn-calibration-report.json", report)
    if accepted:
        _write(output / "adapter.json", parameters)
    print(
        json.dumps({k: v for k, v in report.items() if k != "short_turn_trials"}, indent=2),
        flush=True,
    )
    return report


def train(
    output=ROOT / "artifacts/training",
    generations=5,
    population=12,
    workers=3,
    seed=20261024,
    seconds=10.0,
    resume=False,
):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    if population < 4 or generations < 1 or workers < 1 or seconds < 3:
        raise ValueError("Need population>=4, generations>=1, workers>=1, seconds>=3")
    rng = np.random.default_rng(seed)
    mean = np.array([2.8, 1.0, 2.1, 0.08])
    std = np.array([0.7, 0.1, 0.6, 0.07])
    best = None
    history = []
    start_generation = 0
    if resume:
        checkpoint = json.loads((output / "checkpoint.json").read_text())
        mean, std = np.array(checkpoint["mean"]), np.array(checkpoint["std"])
        rng.bit_generator.state = checkpoint["rng_state"]
        best, history = checkpoint["best"], checkpoint["history"]
        start_generation = checkpoint["generation"] + 1
    config = {
        "algorithm": "cross_entropy_command_adapter",
        "parameters": list(KEYS),
        "optimized_parameters": ["forward_scale", "turn_scale", "tau"],
        "fixed_parameters": {"lateral_scale": 1.0},
        "velocity_metric": "MAE after a 0.25-second exponential velocity filter; raw MAE also stored",
        "frozen_neural_policy": str(POLICY.relative_to(ROOT)),
        "policy_sha256": hashlib.sha256(POLICY.read_bytes()).hexdigest(),
        "seed": seed,
        "population": population,
        "generations": generations,
        "workers": workers,
        "training_cases": cases("train", seconds),
        "holdout_cases": cases("holdout", 20),
        "bounds": {"low": LOW.tolist(), "high": HIGH.tolist()},
        "note": "CPU command-adapter optimization; NOT fresh neural PPO training.",
    }
    _write(output / "config.json", config)
    started = time.monotonic()
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        for generation in range(start_generation, generations):
            vectors = np.clip(rng.normal(mean, std, (population, 4)), LOW, HIGH)
            vectors[0] = mean
            if best:
                vectors[1] = [best["parameters"][k] for k in KEYS]
            jobs = [
                (dict(zip(KEYS, vector.tolist(), strict=True)), cases("train", seconds), False)
                for vector in vectors
            ]
            scores = list(pool.map(_evaluate_job, jobs))
            scores.sort(key=lambda result: result["summary"]["objective"])
            if best is None or scores[0]["summary"]["objective"] < best["summary"]["objective"]:
                best = scores[0]
            elite = np.array(
                [[r["parameters"][k] for k in KEYS] for r in scores[: max(3, population // 4)]]
            )
            mean = 0.3 * mean + 0.7 * elite.mean(axis=0)
            std = np.maximum(0.03, 0.3 * std + 0.7 * elite.std(axis=0))
            history.append(
                {
                    "generation": generation,
                    "best": best["summary"],
                    "parameters": best["parameters"],
                    "population_objectives": [s["summary"]["objective"] for s in scores],
                }
            )
            checkpoint = {
                "generation": generation,
                "mean": mean.tolist(),
                "std": std.tolist(),
                "best": best,
                "history": history,
                "rng_state": rng.bit_generator.state,
            }
            _write(output / "checkpoint.json", checkpoint)
            _write(output / "checkpoints" / f"generation_{generation:03}.json", checkpoint)
            print(json.dumps(history[-1]), flush=True)
        baseline_future = pool.submit(_evaluate_job, (DEFAULT_ADAPTER, cases("holdout", 20), True))
        candidate_future = pool.submit(
            _evaluate_job, (best["parameters"], cases("holdout", 20), True)
        )
        baseline, candidate = baseline_future.result(), candidate_future.result()
    gate = promotion_gate(baseline, candidate)
    _write(output / "baseline.json", baseline)
    _write(output / "candidate.json", candidate)
    selected = candidate["parameters"] if gate["accepted"] else DEFAULT_ADAPTER
    _write(output / "adapter.json", selected)
    report = {
        "training_type": "command adapter around frozen pretrained neural gait",
        "baseline": baseline["summary"],
        "candidate": candidate["summary"],
        "promotion": gate,
        "selected_parameters": selected,
        "wall_seconds": time.monotonic() - started,
        "history": history,
    }
    _write(output / "report.json", report)
    print(json.dumps(report, indent=2), flush=True)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    training = sub.add_parser("train")
    training.add_argument("--output", type=Path, default=ROOT / "artifacts/training")
    training.add_argument("--generations", type=int, default=5)
    training.add_argument("--population", type=int, default=12)
    training.add_argument("--workers", type=int, default=3)
    training.add_argument("--seed", type=int, default=20261024)
    training.add_argument("--seconds", type=float, default=10)
    training.add_argument("--resume", action="store_true")
    evaluation = sub.add_parser("evaluate")
    evaluation.add_argument("--adapter", type=Path)
    evaluation.add_argument(
        "--output", type=Path, default=ROOT / "artifacts/training/evaluation.json"
    )
    evaluation.add_argument("--seconds", type=float, default=20)
    evaluation.add_argument("--split", choices=["holdout", "final", "release"], default="holdout")
    calibration = sub.add_parser("calibrate-turns")
    calibration.add_argument("--output", type=Path, default=ROOT / "artifacts/training")
    args = parser.parse_args(argv)
    if args.action == "train":
        values = vars(args).copy()
        values.pop("action")
        train(**values)
    elif args.action == "calibrate-turns":
        calibrate_turns(args.output)
    else:
        parameters = json.loads(args.adapter.read_text()) if args.adapter else None
        result = evaluate(parameters, split=args.split, seconds=args.seconds)
        _write(args.output, result)
        print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
