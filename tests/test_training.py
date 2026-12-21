from copy import deepcopy

from microduck.training import cases, promotion_gate


def test_training_and_holdout_do_not_share_seeds_or_friction():
    train, holdout = cases("train"), cases("holdout")
    assert {c["seed"] for c in train}.isdisjoint(c["seed"] for c in holdout)
    assert {c["friction"] for c in train}.isdisjoint(c["friction"] for c in holdout)
    assert len(holdout) >= 20
    final = cases("final")
    assert {c["seed"] for c in final}.isdisjoint(c["seed"] for c in train + holdout)
    assert {c["friction"] for c in final}.isdisjoint(c["friction"] for c in train + holdout)


def test_promotion_rejects_single_survival_regression_even_with_better_tracking():
    baseline = {
        "summary": {"objective": 0.2, "fall_rate": 0},
        "episodes": [{"command": [0.15, 0, 0], "fallen": False, "linear_mae_m_s": 0.15}],
    }
    candidate = deepcopy(baseline)
    candidate["summary"]["objective"] = 0.1
    candidate["episodes"][0]["linear_mae_m_s"] = 0.05
    assert promotion_gate(baseline, candidate)["accepted"]
    candidate["episodes"][0]["fallen"] = True
    assert not promotion_gate(baseline, candidate)["accepted"]


def test_promotion_requires_absolute_forward_tracking_gate():
    baseline = {
        "summary": {"objective": 0.2, "fall_rate": 0},
        "episodes": [{"command": [0.15, 0, 0], "fallen": False, "linear_mae_m_s": 0.15}],
    }
    candidate = deepcopy(baseline)
    candidate["summary"]["objective"] = 0.1
    assert not promotion_gate(baseline, candidate)["accepted"]
