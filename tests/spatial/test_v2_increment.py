"""R01 increment tests (plan amendment 2.1 / DISPATCH_R01).

Covers the dispatch-mandated checks: shared weights across the three ACT
variants; act_step1_no_te identity (queue of 1, no TE) and its distinction
from the historical A1 (queue of 3); the queue/TE mutually-exclusive reset;
object_shift moving ONLY the object; old 26 vs new 38 condition sets;
illegal protocol rejection; and object_shift appearing in analysis output.
"""

from __future__ import annotations

import csv
import json
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import torch

from spatial import policy_adapter as PA
from spatial.conditions import (
    BUILTIN_SET_ID,
    BUILTIN_SET_ID_V2,
    build_conditions,
    build_v1_conditions,
    build_v2_conditions,
)
from spatial.contracts import load_model_variants, validate_model_variants, validate_spec
from spatial.isolation import NEW_ROOT

_V2 = NEW_ROOT / "configs" / "model_variants_v2.json"


# --------------------------------------------------------------------------- #
# variants: shared weights + step1 identity
# --------------------------------------------------------------------------- #
@pytest.mark.skipif(not _V2.exists(), reason="model_variants_v2.json absent")
def test_v2_act_variants_share_weights():
    variants = load_model_variants(_V2)
    validate_model_variants(variants, check_paths=True)
    table = variants["variants"]
    assert set(table) == {"act_a0", "act_step1_no_te", "act_a2", "diffusion"}
    fps = {json.dumps(table[v]["fingerprints"], sort_keys=True)
           for v in ("act_a0", "act_step1_no_te", "act_a2")}
    assert len(fps) == 1, "A0/step1/A2 must share the exact same weights"
    assert table["act_step1_no_te"]["inference"] == {
        "n_action_steps": 1, "temporal_ensemble_coeff": None}


def test_step1_is_not_the_historical_a1():
    """Dispatch: '确认与旧A1 queue3区别'. A1 executed 3 actions per forward;
    step1 executes exactly 1. Documented as an identity contract test."""
    variants = load_model_variants(_V2)
    step1 = variants["variants"]["act_step1_no_te"]["inference"]
    assert step1["n_action_steps"] == 1 and step1["temporal_ensemble_coeff"] is None


class FakeActPolicy:
    def __init__(self):
        self.config = SimpleNamespace(n_action_steps=6, temporal_ensemble_coeff=None,
                                      chunk_size=16)
        self._action_queue = deque([], maxlen=6)
        self.reset_calls = 0

    def reset(self):
        self.reset_calls += 1


def test_step1_uses_queue_of_one_exclusive_with_te():
    p = FakeActPolicy()
    PA.apply_inference_mode(p, {"n_action_steps": 1, "temporal_ensemble_coeff": None}, "act")
    assert isinstance(p._action_queue, deque) and p._action_queue.maxlen == 1
    assert not hasattr(p, "temporal_ensembler")

    p2 = FakeActPolicy()
    PA.apply_inference_mode(p2, {"n_action_steps": 1, "temporal_ensemble_coeff": 0.01}, "act")
    assert hasattr(p2, "temporal_ensembler") and not hasattr(p2, "_action_queue")


def test_step1_variant_rejected_with_te_or_wrong_nas():
    base = load_model_variants(_V2)
    bad = json.loads(json.dumps(base))
    bad["variants"]["act_step1_no_te"]["inference"]["temporal_ensemble_coeff"] = 0.01
    with pytest.raises(ValueError) as ei:
        validate_model_variants(bad, check_paths=False)
    assert "act_step1_no_te" in str(ei.value)


# --------------------------------------------------------------------------- #
# conditions: 26 vs 38, object_shift, illegal protocol
# --------------------------------------------------------------------------- #
def test_v1_26_unchanged_and_v2_38_adds_object_only():
    v1 = build_v1_conditions()
    v2 = build_v2_conditions()
    assert len(v1) == 26 and len(v2) == 38
    assert v2[:26] == v1, "v1_26 semantics must never change inside v2_38"
    added = v2[26:]
    assert len(added) == 12
    assert all(r["kind"] == "object_shift" for r in added)
    assert {r["condition_id"] for r in added} == {
        f"object_{a}_{s}{v:03d}" for a in ("x", "y") for s in ("p", "m") for v in (10, 20, 40)}


def test_v1_and_v2_select_work_and_unknown_rejected():
    r1 = build_conditions({"condition_specs": {"builtin": BUILTIN_SET_ID}})
    r2 = build_conditions({"condition_specs": {"builtin": BUILTIN_SET_ID_V2,
                                               "select": ["home", "object_x_p010"]}})
    assert len(r1) == 26 and [x["condition_id"] for x in r2] == ["home", "object_x_p010"]
    with pytest.raises(ValueError):
        build_conditions({"condition_specs": {"builtin": "v3_99"}})


def test_spec_rejects_object_ids_under_v1_and_accepts_under_v2(v1_spec):
    # amendment 2.1: old V1 semantics never silently grow object conditions
    spec = json.loads(json.dumps(v1_spec))
    spec["condition_specs"] = {"builtin": BUILTIN_SET_ID, "select": ["object_x_p010"]}
    with pytest.raises(ValueError) as ei:
        validate_spec(spec, check_paths=False)
    assert "object_x_p010" in str(ei.value)
    ok = json.loads(json.dumps(v1_spec))
    ok["condition_specs"] = {"builtin": BUILTIN_SET_ID_V2, "select": ["object_x_p010"]}
    validate_spec(ok, check_paths=False)


# --------------------------------------------------------------------------- #
# env: object_shift moves ONLY the object (real env, serial factory)
# --------------------------------------------------------------------------- #
def test_object_shift_moves_only_block():
    from spatial import env_adapter as EA
    from spatial.isolation import load_resources

    xml = load_resources()["resources"]["env_xml"]["path"]
    env = EA.make_env(xml, max_steps=10)
    try:
        home_cond = {"condition_id": "home", "kind": "home", "dx_m": 0.0, "dy_m": 0.0}
        obj_cond = {"condition_id": "object_x_p040", "kind": "object_shift",
                    "dx_m": 0.04, "dy_m": 0.0}
        _, home_truth = EA.apply_condition(env, home_cond, 31000)
        _, obj_truth = EA.apply_condition(env, obj_cond, 31000)
        assert obj_truth["block_xy"][0] == pytest.approx(home_truth["block_xy"][0] + 0.04, abs=1e-9)
        assert obj_truth["block_xy"][1] == pytest.approx(home_truth["block_xy"][1], abs=1e-9)
        assert obj_truth["target_xy"] == pytest.approx(home_truth["target_xy"], abs=1e-9)
        assert obj_truth["block_yaw_rad"] == pytest.approx(home_truth["block_yaw_rad"], abs=1e-9)
        # joint_shift still keeps relative geometry (already covered, re-checked here)
        joint_cond = {"condition_id": "joint_x_p040", "kind": "joint_shift",
                      "dx_m": 0.04, "dy_m": 0.0}
        _, j_truth = EA.apply_condition(env, joint_cond, 31000)
        rel_home = np.array(home_truth["target_xy"]) - np.array(home_truth["block_xy"])
        rel_joint = np.array(j_truth["target_xy"]) - np.array(j_truth["block_xy"])
        assert rel_joint == pytest.approx(rel_home, abs=1e-9)
        # no accumulation: home again restores everything
        _, back = EA.apply_condition(env, home_cond, 31000)
        assert back["block_xy"] == pytest.approx(home_truth["block_xy"], abs=1e-9)
        assert back["target_xy"] == pytest.approx(home_truth["target_xy"], abs=1e-9)
    finally:
        env.close()


# --------------------------------------------------------------------------- #
# analysis: object_shift appears in axis response and figures
# --------------------------------------------------------------------------- #
def test_object_shift_in_axis_response(tmp_path):
    from spatial.analyze import analyze_run
    from spatial.evaluate import make_key
    from spatial.verify import synthetic_run, verify_run

    conditions = [
        {"condition_id": "home", "kind": "home", "dx_m": 0.0, "dy_m": 0.0},
        {"condition_id": "object_x_p020", "kind": "object_shift", "dx_m": 0.02, "dy_m": 0.0},
    ]
    rows = []
    for seed in (31000, 31001):
        for cid in ("home", "object_x_p020"):
            key = make_key({"protocol_version": 1, "env_seed": seed,
                            "inference_repeat": 1, "train_seed_id": "author_unknown"},
                           "act_a0", {"condition_id": cid})
            dx = 0.01 * 3 - 0.05
            rows.append({
                "key": key, "model_variant": "act_a0", "condition_id": cid,
                "env_seed": seed, "inference_repeat": 1, "train_seed_id": "author_unknown",
                "success": False, "initial_success": False, "valid_for_primary": True,
                "steps": 3, "task_sim_time_s": 0.3, "episode_wall_s": 1.0,
                "policy_call_count": 3, "policy_compute_ms_total": 30.0,
                "policy_latency_ms_p50": 6.0, "policy_latency_ms_p95": 7.0,
                "timeout": True, "error_type": "", "end_reason": "timeout",
                "final_dx_m": dx, "final_dy_m": 0.0, "final_dxy_m": abs(dx),
                "final_yaw_error_deg": 5.7, "coverage": 0.5, "source_run": "syn",
                "trace_sha256": "", "trace_file": ""})
    rd = synthetic_run(tmp_path / "run", rows,
                       manifest={"schema_version": 1, "run_id": "syn", "campaign_id": "syn",
                                 "stage_id": "test",
                                 "models": [{"variant_id": "act_a0"}],
                                 "seeds": {"bootstrap_seed": 73001}},
                       conditions=conditions)
    verify_run(str(rd))
    res = analyze_run(str(rd), tmp_path / "out")
    axis = list(csv.DictReader(open(Path(res["axis_response_csv"]), encoding="utf-8")))
    obj_rows = [r for r in axis if r["kind"] == "object_shift"]
    assert obj_rows and obj_rows[0]["condition_id"] == "object_x_p020"
    assert any("object_shift" in f for f in res["figures"])

