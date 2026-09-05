"""T08 diagnostics and confirmation-design tests on synthetic sealed runs."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from spatial.confirmation_design import select_and_freeze, select_confirmation_points
from spatial.diagnostics import four_situations, old_target_response
from spatial.evaluate import make_key
from spatial.verify import synthetic_run, verify_run


def _row(model, condition_id, env_seed, success=False, initial=False, steps=3,
         final_dx=None, kind="target_shift"):
    key = make_key({"protocol_version": 1, "env_seed": env_seed,
                    "inference_repeat": 1, "train_seed_id": "author_unknown"},
                   model, {"condition_id": condition_id})
    # synthetic trace geometry: block walks 0.20 -> 0.20+0.01*steps; the sealed
    # trace target is the SHIFTED target so rows/traces stay consistent
    dx = (0.20 + 0.01 * steps) - (0.25 + FINAL_DX_SHIFT[(model, condition_id)]) \
        if final_dx is None else final_dx
    return {"key": key, "model_variant": model, "condition_id": condition_id,
            "env_seed": env_seed, "inference_repeat": 1, "train_seed_id": "author_unknown",
            "success": success, "initial_success": initial,
            "valid_for_primary": not initial, "steps": steps,
            "task_sim_time_s": steps / 10.0, "episode_wall_s": 1.0,
            "policy_call_count": steps, "policy_compute_ms_total": 30.0,
            "policy_latency_ms_p50": 6.0, "policy_latency_ms_p95": 7.0,
            "timeout": not success, "error_type": "",
            "end_reason": "terminated" if success else "timeout",
            "final_dx_m": dx, "final_dy_m": 0.0, "final_dxy_m": abs(dx),
            "final_yaw_error_deg": 5.7, "coverage": 0.5, "source_run": "synthetic",
            "trace_sha256": "", "trace_file": ""}


# per-(model, condition) target x-shift used when sealing synthetic traces
FINAL_DX_SHIFT: dict[tuple, float] = {}


def _conditions():
    return [
        {"condition_id": "home", "kind": "home", "dx_m": 0.0, "dy_m": 0.0},
        {"condition_id": "target_x_p010", "kind": "target_shift", "dx_m": 0.01, "dy_m": 0.0},
        {"condition_id": "target_x_p040", "kind": "target_shift", "dx_m": 0.04, "dy_m": 0.0},
        {"condition_id": "target_x_m040", "kind": "target_shift", "dx_m": -0.04, "dy_m": 0.0},
        {"condition_id": "joint_x_p040", "kind": "joint_shift", "dx_m": 0.04, "dy_m": 0.0},
        {"condition_id": "joint_x_m040", "kind": "joint_shift", "dx_m": -0.04, "dy_m": 0.0},
    ]


def _build_run(tmp_path, rows, conditions):
    """synthetic_run with per-condition shifted trace targets so that
    old_target_response's reconstruction is exact."""
    traces = {}
    for r in rows:
        cond = next(c for c in conditions if c["condition_id"] == r["condition_id"])
        new_tx = 0.25 + float(cond.get("dx_m", 0.0))
        steps = int(r["steps"])
        traces[r["key"]] = {
            "target_xy": np.full((steps + 1, 2), [new_tx, 0.0]),
        }
    manifest = {"schema_version": 1, "run_id": "syn", "campaign_id": "syn",
                "stage_id": "T07_test",
                "expected_keys": [r["key"] for r in rows],
                "expected_key_count": len(rows),
                "models": [{"variant_id": m} for m in
                           sorted({r["model_variant"] for r in rows})]}
    return synthetic_run(tmp_path / "run", rows, manifest=manifest, conditions=conditions,
                         traces=traces)


def test_old_target_response_flags_toward_old(tmp_path):
    global FINAL_DX_SHIFT
    FINAL_DX_SHIFT = {("act_a2", "target_x_p040"): 0.04, ("act_a2", "target_x_p010"): 0.01,
                      ("act_a2", "joint_x_p040"): 0.0, ("act_a2", "joint_x_m040"): 0.0,
                      ("act_a2", "target_x_m040"): -0.04, ("act_a2", "home"): 0.0}
    # block walks toward the OLD target (0.25): final block x = 0.23, new target
    # x = 0.29 -> dist_old = 0.06, dist_new = 0.06? compute: final_dx = 0.23-0.29 = -0.06
    rows = [_row("act_a2", "target_x_p040", 31000, success=False)]
    rd = _build_run(tmp_path, rows, _conditions())
    verify_run(str(rd))
    resp, csv_path = old_target_response(rd)
    assert len(resp) == 1
    r = resp[0]
    assert r["final_block_x"] == pytest.approx(0.23, abs=1e-9)
    assert r["dist_to_old_m"] == pytest.approx(0.02, abs=1e-9)
    assert r["dist_to_new_m"] == pytest.approx(0.06, abs=1e-9)
    assert r["toward_old"] is True
    assert "timeout" in r["alternatives"]
    assert csv_path.exists()


def test_four_situations_grouping(tmp_path):
    global FINAL_DX_SHIFT
    FINAL_DX_SHIFT = {(m, c): 0.0 for m in ("act_a2",) for c in
                      ("home", "target_x_p010", "target_x_p040", "target_x_m040",
                       "joint_x_p040", "joint_x_m040")}
    rows = [
        # A: target-only fails, joint stable
        _row("act_a2", "target_x_p040", 31000, success=False),
        _row("act_a2", "joint_x_p040", 31000, success=True),
        # B: both fail
        _row("act_a2", "target_x_m040", 31000, success=False),
        _row("act_a2", "joint_x_m040", 31000, success=False),
        # a small shift that works
        _row("act_a2", "target_x_p010", 31000, success=True),
    ]
    rd = _build_run(tmp_path, rows, _conditions())
    verify_run(str(rd))
    sit, path = four_situations(rd, _conditions())
    a = sit["A_target_only_fail_joint_stable"]
    b = sit["B_both_fail"]
    assert any(e["target_condition"] == "target_x_p040"
               and e["joint_condition"] == "joint_x_p040" for e in a)
    assert any(e["target_condition"] == "target_x_m040" for e in b)
    d = sit["D_small_vs_large"]
    assert any(e["kind"] == "target_shift" and e["axis"] == "x" for e in d)
    assert path.exists()


def test_confirmation_selection_nearest_tau_and_tie_to_smaller_delta(tmp_path):
    conditions = [
        {"condition_id": "home", "kind": "home", "dx_m": 0.0, "dy_m": 0.0},
        {"condition_id": "target_x_p010", "kind": "target_shift", "dx_m": 0.01, "dy_m": 0.0},
        {"condition_id": "target_x_p020", "kind": "target_shift", "dx_m": 0.02, "dy_m": 0.0},
        {"condition_id": "target_x_p040", "kind": "target_shift", "dx_m": 0.04, "dy_m": 0.0},
        {"condition_id": "target_y_p020", "kind": "target_shift", "dx_m": 0.0, "dy_m": 0.02},
    ]
    def write_summary(rates):
        p = tmp_path / "summary.csv"
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=[
                "model_variant", "condition_id", "kind", "n_valid", "rate", "label"])
            w.writeheader()
            for (m, cid), (k, n) in rates.items():
                w.writerow({"model_variant": m, "condition_id": cid, "kind": "target_shift",
                            "n_valid": n, "rate": (k / n) if n else "", "label": "x"})
        return p

    # nearest to tau=0.8 on x: p020 (0.8); tie case: p010=0.75 vs p040=0.85 both
    # 0.05 away -> the SMALLER delta (p010) must win
    summary = write_summary({("act_a2", "target_x_p010"): (3, 4), ("act_a2", "target_x_p020"): (4, 5),
                             ("act_a2", "target_x_p040"): (4, 5), ("act_a2", "target_y_p020"): (1, 2)})
    sel = select_confirmation_points(summary, conditions)
    assert sel["selection"]["x"]["act_a2"]["nearest"] == "target_x_p020"
    assert set(sel["selection"]["x"]["act_a2"]["neighbours"]) == {"target_x_p010", "target_x_p040"}
    assert "target_x_p020" in sel["selected_condition_ids"]

    summary2 = write_summary({("act_a2", "target_x_p010"): (3, 4), ("act_a2", "target_x_p040"): (17, 20),
                              ("act_a2", "target_x_p020"): (1, 10), ("act_a2", "target_y_p020"): (1, 2)})
    sel2 = select_confirmation_points(summary2, conditions)
    assert sel2["selection"]["x"]["act_a2"]["nearest"] == "target_x_p010"  # tie -> smaller delta

    # n=0 rows are never selected
    summary3 = write_summary({("act_a2", "target_x_p010"): (0, 0), ("act_a2", "target_x_p020"): (4, 5),
                              ("act_a2", "target_y_p020"): (1, 2)})
    sel3 = select_confirmation_points(summary3, conditions)
    assert sel3["selection"]["x"]["act_a2"]["nearest"] == "target_x_p020"


def test_confirmation_freeze_is_one_way(tmp_path):
    conditions = [{"condition_id": "target_x_p020", "kind": "target_shift",
                   "dx_m": 0.02, "dy_m": 0.0}]
    p = tmp_path / "summary.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["model_variant", "condition_id", "kind",
                                          "n_valid", "rate", "label"])
        w.writeheader()
        w.writerow({"model_variant": "act_a2", "condition_id": "target_x_p020",
                    "kind": "target_shift", "n_valid": 5, "rate": 0.8, "label": "x"})

    path = select_and_freeze(p, conditions, tmp_path / "out")
    assert path.exists()
    digest = (tmp_path / "out" / "confirmation_selection.sha256").read_text(encoding="utf-8")
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    # identical re-freeze is a no-op; different content is refused
    assert select_and_freeze(p, conditions, tmp_path / "out") == path
    p2 = tmp_path / "summary2.csv"
    with open(p2, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["model_variant", "condition_id", "kind",
                                          "n_valid", "rate", "label"])
        w.writeheader()
        w.writerow({"model_variant": "act_a2", "condition_id": "target_x_p020",
                    "kind": "target_shift", "n_valid": 5, "rate": 0.2, "label": "x"})
    with pytest.raises(FileExistsError):
        select_and_freeze(p2, conditions, tmp_path / "out")
