"""Stage-runner and launch-chain tests (fake deps, selftest campaign only).

Covers: authorization gate, end-to-end mini T06 stage with BASELINE_REPORT,
home-floor pause rule, budget exhaustion, resume after fault, condition
permutation recording, layout screenshots, deterministic trace selection,
and the runtime ticket gate-hash fill inside the chain.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
import torch

from spatial import campaign as C
from spatial import evaluate as EV
from spatial.isolation import NEW_ROOT
from spatial.conditions import BUILTIN_SET_ID_V2

SELFTEST = "_selftest_chain"


@pytest.fixture(autouse=True)
def _clean_selftest_campaign_state():
    """Stage-runner tests must start from a clean selftest campaign: stale
    campaign_state entries would trigger the (by-design) skip logic."""
    import shutil

    shutil.rmtree(NEW_ROOT / "runs" / SELFTEST, ignore_errors=True)
    yield
    shutil.rmtree(NEW_ROOT / "runs" / SELFTEST, ignore_errors=True)


# --------------------------------------------------------------------------- #
# fixtures / fakes
# --------------------------------------------------------------------------- #
def _fake_obs():
    img = np.full((224, 224, 3), 128, dtype=np.uint8)
    return {"cam_top": img, "cam_side": img.copy(),
            "Rotation": 0.0, "Pitch": 0.0, "Elbow": 0.0, "Wrist_Pitch": 0.0, "Wrist_Roll": 0.0}


@pytest.fixture
def seams(monkeypatch):
    def fake_apply(env, condition, env_seed, pos_tol_m=0.015, yaw_tol_deg=5.0):
        return _fake_obs(), {"initial_success": False, "target_xy": [0.25, 0.0],
                             "block_xy": [0.2, 0.0], "condition_id": condition["condition_id"]}

    def fake_recorder(env, pos_tol, yaw_tol):
        def record():
            return {"block_xy": [0.2, 0.0], "block_yaw_rad": 0.1, "target_xy": [0.25, 0.0],
                    "target_yaw_rad": 0.0, "ee_xy": [0.15, 0.0], "mocap_cmd_xy": [0.15, 0.0],
                    "joint_state": [0.0] * 5, "dxy_m": 0.05, "yaw_error_deg": 5.7,
                    "coverage": 0.5}
        return record

    monkeypatch.setattr(EV, "apply_condition", fake_apply)
    monkeypatch.setattr(EV, "make_step_recorder", fake_recorder)
    # the layout-screenshot path re-applies conditions via env_adapter directly
    from spatial import env_adapter as EA
    monkeypatch.setattr(EA, "apply_condition", fake_apply)
    # keep the real pipeline_state.json untouched by tests
    monkeypatch.setattr(C, "update_pipeline_state",
                        lambda *a, **k: Path(".runtime/tmp/pipeline_state_teststub.json"))


class FakePolicy:
    def __init__(self, variant_id):
        self.variant_id = variant_id
        self.reset_calls = 0

    def reset(self):
        self.reset_calls += 1

    def select_action(self, obs):
        return torch.tensor([[0.25, 0.0]])


class FakeEnv:
    def __init__(self, xml_path, max_steps, terminate_at=10 ** 9):
        self.max_steps = max_steps
        self.terminate_at = terminate_at
        self.data = type("D", (), {"time": 0.0})()

    def step(self, action):
        self.data.time += 0.1
        terminated = self.steps_taken >= self.terminate_at if hasattr(self, "steps_taken") else False
        self.steps_taken = getattr(self, "steps_taken", 0) + 1
        terminated = self.steps_taken >= self.terminate_at
        return _fake_obs(), -0.01, terminated, False, {}

    def render(self):
        return np.zeros((448, 896, 3), dtype=np.uint8)

    def close(self):
        pass


def fake_deps(terminate_at=10 ** 9, fault_at_call=None):
    calls = {"n": 0}

    def load_variant(model_spec, dataset_path, device):
        p = FakePolicy(model_spec["variant_id"])
        p._doastra_inference_context = {"ds_features": {}, "device": torch.device("cpu"),
                                        "variant_id": model_spec["variant_id"],
                                        "dataset_path": dataset_path}
        return (p, lambda x: x, lambda x: x, "act")

    real_run = EV.run_episode

    def run_episode(env, bundle, condition, seeds, max_steps, trace_path):
        calls["n"] += 1
        if fault_at_call is not None and calls["n"] == fault_at_call:
            raise RuntimeError("injected stage fault")
        return real_run(env, bundle, condition, seeds, max_steps, trace_path)

    return {"load_variant": load_variant,
            "make_env": lambda xml, max_steps: FakeEnv(xml, max_steps, terminate_at),
            "warmup": lambda bundle: None,
            "run_episode": run_episode}


def make_spec(tmp_path, name, *, seeds=(1, 2, 3), models=("act_a0", "act_a2"),
              max_steps=2, budget_hours=1.0, condition_order_seed=None,
              home_floor=None, screenshots=False):
    ckpt = tmp_path / f"ckpt_{name}"
    ckpt.mkdir(exist_ok=True)
    (ckpt / "model.safetensors").write_bytes(b"w")
    (ckpt / "config.json").write_bytes(b"{}")
    fp_w = hashlib.sha256(b"w").hexdigest()
    fp_c = hashlib.sha256(b"{}").hexdigest()
    variants = {"schema_version": 1, "variants": {}}
    for vid in models:
        if vid == "act_a2":
            inference = {"n_action_steps": 1, "temporal_ensemble_coeff": 0.01}
            ptype = "act"
        elif vid == "diffusion":
            inference = {}
            ptype = "diffusion"
        else:
            inference = {"n_action_steps": 6, "temporal_ensemble_coeff": None}
            ptype = "act"
        variants["variants"][vid] = {
            "policy_type": ptype, "checkpoint_path": str(ckpt),
            "inference": inference,
            "train_seed_id": "author_unknown",
            "fingerprints": {"model.safetensors": fp_w, "config.json": fp_c}}
    vp = tmp_path / f"variants_{name}.json"
    vp.write_text(json.dumps(variants), encoding="utf-8")
    xml = tmp_path / "env.xml"
    xml.write_text("<mujoco/>")
    ds = tmp_path / "ds"
    ds.mkdir(exist_ok=True)

    runner = {"baseline_report": True, "scan_report": True,
              "trace_selection": "min_seed_fail_success_per_condition_model",
              "feasibility": {"default": "unknown"}}
    if home_floor is not None:
        runner["home_floor"] = home_floor
    if screenshots:
        runner["screenshots"] = {"enabled": True}
    spec = {
        "schema_version": 1, "protocol_version": 1, "protocol_id": "selftest",
        "campaign_id": SELFTEST, "stage_id": name,
        "model_variants_path": str(vp), "model_specs": list(models),
        "condition_specs": {"builtin": "v1_26", "select": ["home"]},
        "seeds": {"env_seeds": list(seeds), "inference_repeats": [1],
                  "train_seed_id": "author_unknown", "inference_seed_base": 1000000,
                  "inference_seed_stride": 1000},
        "max_steps": max_steps, "budget_hours": budget_hours,
        "output_root": str(tmp_path / "runs"),
        "environment": {"xml_path": str(xml), "dataset_path": str(ds)},
        "stage_runner": runner,
    }
    if condition_order_seed is not None:
        spec["condition_order_seed"] = condition_order_seed
    spec_path = tmp_path / f"spec_{name}.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    return spec, spec_path


def make_ticket(spec_path, stage_id, max_wall_hours=12.0, max_episodes=1000):
    return {
        "schema_version": 1, "stage_id": stage_id, "decision": "APPROVED",
        "protocol_sha256": hashlib.sha256(Path(spec_path).read_bytes()).hexdigest(),
        "prerequisite_gate_path": str(spec_path),  # any existing file for the hash chain
        "prerequisite_gate_sha256": hashlib.sha256(Path(spec_path).read_bytes()).hexdigest(),
        "max_episodes": max_episodes, "max_wall_hours": max_wall_hours,
        "allow_training": False, "allow_hardware_motion": False,
        "allowed_write_roots": [str(Path(spec_path).parent)],
        "issued_by": "user_direct_launch", "issued_at_utc": "2026-09-05T00:00:00Z",
    }


# --------------------------------------------------------------------------- #
# runner behaviour
# --------------------------------------------------------------------------- #
def test_stage_runs_end_to_end_with_baseline_report(tmp_path, seams):
    spec, spec_path = make_spec(tmp_path, "T06_test", home_floor=0.5)
    # terminate_at == max_steps -> every episode reaches the predicate -> rate 1.0
    res = C.run_spec_campaign(str(spec_path), ticket=make_ticket(spec_path, "T06_test"),
                              deps=fake_deps(terminate_at=2))
    assert res["gate_verdict"] == "PASS"
    assert res["episodes_sealed"] == 6
    rd = Path(res["run_dir"])
    assert (rd / "BASELINE_REPORT.md").exists()
    assert (rd / "terminal.json").exists()
    assert (rd / "trace_selection.json").exists()
    term = json.loads((rd / "terminal.json").read_text(encoding="utf-8"))
    assert term["home_rates"] == {"act_a0": 1.0, "act_a2": 1.0}
    assert res["paused_reason"] is None


def test_home_floor_pauses(tmp_path, seams):
    spec, spec_path = make_spec(tmp_path, "T06_low", home_floor=0.5)
    # fake env never terminates -> zero success -> floor 0.5 trips
    res = C.run_spec_campaign(str(spec_path), ticket=make_ticket(spec_path, "T06_low"),
                              deps=fake_deps(terminate_at=10 ** 9))
    assert res["gate_verdict"] == "PASS"          # complete data still PASSes the gate
    assert res["paused_reason"] and "below 0.5" in res["paused_reason"]
    assert res["exit_code"] == 3


def test_budget_exhaustion_stops_launching(tmp_path, seams):
    spec, spec_path = make_spec(tmp_path, "T06_budget")
    res = C.run_spec_campaign(str(spec_path),
                              ticket=make_ticket(spec_path, "T06_budget", max_wall_hours=1e-7),
                              deps=fake_deps())
    assert res["fault"] == "budget_margin_exhausted"
    assert res["episodes_sealed"] < 6  # 0 sealed is honest when budget dies before first launch
    assert res["verdict"] == "PARTIAL"
    rd = Path(res["run_dir"])
    term = json.loads((rd / "terminal.json").read_text(encoding="utf-8"))
    assert term["exit_code"] == 3


def test_resume_after_fault_no_duplicate_keys(tmp_path, seams):
    spec, spec_path = make_spec(tmp_path, "T06_res")
    deps1 = fake_deps(fault_at_call=3)
    res1 = C.run_spec_campaign(str(spec_path), ticket=make_ticket(spec_path, "T06_res"),
                               deps=deps1)
    assert res1["episodes_sealed"] == 2 and res1["gate_verdict"] == "FAIL"
    res2 = C.run_spec_campaign(str(spec_path), ticket=make_ticket(spec_path, "T06_res"),
                               deps=fake_deps(), resume_from=res1["run_id"])
    assert res2["gate_verdict"] == "PASS" and res2["episodes_sealed"] == 4
    keys1 = {json.loads(f.read_text(encoding="utf-8"))["key"]
             for f in (Path(res1["run_dir"]) / "episodes").glob("*.json")}
    keys2 = {json.loads(f.read_text(encoding="utf-8"))["key"]
             for f in (Path(res2["run_dir"]) / "episodes").glob("*.json")}
    assert not (keys1 & keys2) and len(keys1 | keys2) == 6


def test_condition_permutation_recorded_and_deterministic(tmp_path, seams):
    spec, spec_path = make_spec(tmp_path, "T07_ord", condition_order_seed=74001)
    res1 = C.run_spec_campaign(str(spec_path), ticket=make_ticket(spec_path, "T07_ord"),
                               deps=fake_deps())
    res2 = C.run_spec_campaign(str(spec_path), ticket=make_ticket(spec_path, "T07_ord"),
                               deps=fake_deps())
    m1 = json.loads((Path(res1["run_dir"]) / "manifest.json").read_text(encoding="utf-8"))
    m2 = json.loads((Path(res2["run_dir"]) / "manifest.json").read_text(encoding="utf-8"))
    assert m1["condition_execution_order"] == m2["condition_execution_order"] == ["home"]


def test_screenshots_captured_for_first_seed(tmp_path, seams):
    spec, spec_path = make_spec(tmp_path, "T07_shot", screenshots=True)
    res = C.run_spec_campaign(str(spec_path), ticket=make_ticket(spec_path, "T07_shot"),
                              deps=fake_deps())
    rd = Path(res["run_dir"])
    shots = list((rd / "screenshots").glob("*.png"))
    assert len(shots) == 1 and shots[0].name == "home.png"


# --------------------------------------------------------------------------- #
# chain behaviour
# --------------------------------------------------------------------------- #
def test_launch_chain_requires_authorization(tmp_path, seams):
    with pytest.raises(ValueError) as ei:
        C.launch_chain(str(tmp_path / "nope.json"), user_authorized=False)
    assert "explicit user authorization" in str(ei.value)


def test_chain_runtime_gate_fill_and_stop_rule(tmp_path, seams):
    """Two-stage chain: stage2's ticket gate fields are filled from stage1's
    sealed gate; a tripped home floor pauses the chain before stage2."""
    spec1, spec_path1 = make_spec(tmp_path, "C06", home_floor=0.5)
    spec2, spec_path2 = make_spec(tmp_path, "C07")
    t1 = make_ticket(spec_path1, "C06")
    t2 = make_ticket(spec_path2, "C07")
    t2["prerequisite_gate_path"] = "RUNTIME:FILLED"
    t2["prerequisite_gate_sha256"] = "RUNTIME:FILLED"
    plan = {"name": "selftest_chain", "stages": [
        {"id": "C06", "spec": str(spec_path1), "ticket": str(tmp_path / "t1.json"),
         "prereq_gate": "", "stop_rules": [{"type": "home_point_estimate_below",
                                            "threshold": 0.5, "action": "PAUSE_CHAIN"}]},
        {"id": "C07", "spec": str(spec_path2), "ticket": str(tmp_path / "t2.json"),
         "prereq_gate": "runtime:C06"}]}
    (tmp_path / "t1.json").write_text(json.dumps(t1), encoding="utf-8")
    (tmp_path / "t2.json").write_text(json.dumps(t2), encoding="utf-8")
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    res = C.launch_chain(str(plan_path), user_authorized=True, deps=fake_deps(terminate_at=10 ** 9))
    assert res["exit_code"] == 3
    assert res["chain_fault"] and "C06" in res["chain_fault"]
    assert res["results"][0]["stage_id"] == "C06"
    assert len(res["results"]) == 1  # C07 never started


def test_chain_runs_through_passing_stages(tmp_path, seams):
    spec1, spec_path1 = make_spec(tmp_path, "D06")
    spec2, spec_path2 = make_spec(tmp_path, "D07")
    t1 = make_ticket(spec_path1, "D06")
    t2 = make_ticket(spec_path2, "D07")
    t2["prerequisite_gate_path"] = "RUNTIME:FILLED"
    t2["prerequisite_gate_sha256"] = "RUNTIME:FILLED"
    (tmp_path / "t1.json").write_text(json.dumps(t1), encoding="utf-8")
    (tmp_path / "t2.json").write_text(json.dumps(t2), encoding="utf-8")
    plan = {"name": "selftest_chain2", "stages": [
        {"id": "D06", "spec": str(spec_path1), "ticket": str(tmp_path / "t1.json"),
         "prereq_gate": ""},
        {"id": "D07", "spec": str(spec_path2), "ticket": str(tmp_path / "t2.json"),
         "prereq_gate": "runtime:D06"}]}
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    res = C.launch_chain(str(plan_path), user_authorized=True, deps=fake_deps())
    assert res["exit_code"] == 0 and res["chain_fault"] is None
    assert [r["stage_id"] for r in res["results"]] == ["D06", "D07"]
    assert all(r["gate_verdict"] == "PASS" for r in res["results"])


def test_condition_order_seed_accepted_under_seeds(tmp_path, seams):
    """condition_order_seed may live under spec.seeds (protocol_v2_t07 shape)
    or at spec top level; both must drive the permutation and the manifest."""
    spec, spec_path = make_spec(tmp_path, "T07_seeds")
    spec["condition_specs"] = {"builtin": BUILTIN_SET_ID_V2}
    spec["seeds"]["condition_order_seed"] = 74001
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    res = C.run_spec_campaign(str(spec_path), ticket=make_ticket(spec_path, "T07_seeds"),
                              deps=fake_deps())
    m = json.loads((Path(res["run_dir"]) / "manifest.json").read_text(encoding="utf-8"))
    assert m["condition_order_seed"] == 74001
    assert m["condition_execution_order"] is not None
    assert sorted(m["condition_execution_order"]) == sorted(
        r["condition_id"] for r in __import__("spatial.conditions", fromlist=["x"]).build_v2_conditions())
