"""T05 campaign/nano tests: tickets, locks, heartbeat, check-only, and the
fault-injection -> resume contract on a fake-deps nano chain.

Test campaign id is `_selftest_nano` (clearly separated from real campaigns
in runs/). No GPU work happens here: policy/env are fakes; only the sealing,
gate, resume-key accounting and dispatch rules are real code paths.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import numpy as np
import pytest
import torch

from spatial import campaign
from spatial import evaluate as EV
from spatial.campaign import (
    CampaignLock,
    Heartbeat,
    check_only,
    dispatch_stage,
    gpu_preflight,
    load_ticket,
    plan_from_spec,
    record_run_state,
    validate_ticket,
)
from spatial.isolation import NEW_ROOT

SELFTEST_CAMPAIGN = "_selftest_nano"


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
@pytest.fixture
def nano_spec(v1_spec, tmp_path):
    """A legal nano spec (home only, 3 models x 2 seeds = 6 keys) written to a
    frozen file for the ticket/hash chain, under a selftest campaign id."""
    spec = dict(v1_spec)
    spec["campaign_id"] = SELFTEST_CAMPAIGN
    spec["stage_id"] = "T05_nano"
    spec["condition_specs"] = {"builtin": "v1_26", "select": ["home"]}
    spec["budget_hours"] = 1.0
    spec_path = tmp_path / "nano_spec.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    return spec, spec_path


class FakePolicy:
    def __init__(self, variant_id):
        self.variant_id = variant_id
        self.reset_calls = 0

    def reset(self):
        self.reset_calls += 1

    def select_action(self, obs):
        return torch.tensor([[0.25, 0.0]])


class FakeEnv:
    def __init__(self, xml_path, max_steps):
        self.max_steps = max_steps
        self.data = type("D", (), {"time": 0.0})()

    def step(self, action):
        img = np.zeros((224, 224, 3), dtype=np.uint8)
        obs = {"cam_top": img, "cam_side": img.copy(),
               "Rotation": 0.0, "Pitch": 0.0, "Elbow": 0.0, "Wrist_Pitch": 0.0, "Wrist_Roll": 0.0}
        return obs, -0.01, False, False, {}

    def close(self):
        pass


def _fake_obs():
    img = np.full((224, 224, 3), 128, dtype=np.uint8)
    return {"cam_top": img, "cam_side": img.copy(),
            "Rotation": 0.0, "Pitch": 0.0, "Elbow": 0.0, "Wrist_Pitch": 0.0, "Wrist_Roll": 0.0}


@pytest.fixture
def fake_env_seams(monkeypatch):
    """Monkeypatch the env-touching seams of evaluate for fake-deps nano runs."""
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


def fake_deps(spec):
    def load_variant(model_spec, dataset_path, device):
        p = FakePolicy(model_spec["variant_id"])
        p._doastra_inference_context = {
            "ds_features": {}, "device": torch.device("cpu"),
            "variant_id": model_spec["variant_id"], "dataset_path": dataset_path}
        return (p, lambda x: x, lambda x: x, "act")

    return {
        "load_variant": load_variant,
        "make_env": FakeEnv,
        "warmup": lambda bundle: None,
        "run_episode": EV.run_episode,
    }


# --------------------------------------------------------------------------- #
# stage tickets
# --------------------------------------------------------------------------- #
def _valid_ticket(spec_path, stage_id="T06", gate_path=None):
    gate = gate_path or spec_path  # any existing file works for the hash chain
    return {
        "schema_version": 1,
        "stage_id": stage_id,
        "decision": "APPROVED",
        "protocol_sha256": hashlib.sha256(Path(spec_path).read_bytes()).hexdigest(),
        "prerequisite_gate_path": str(gate),
        "prerequisite_gate_sha256": hashlib.sha256(Path(gate).read_bytes()).hexdigest(),
        "max_episodes": 180,
        "max_wall_hours": 12,
        "allow_training": False,
        "allow_hardware_motion": False,
        "accept_spatial_nano_for_this_campaign": True,
        "allowed_write_roots": ["C:\\Users\\28389\\Desktop\\doastra\\runs"],
        "stop_after": stage_id,
        "limitations_accepted": [],
        "issued_by": "planner",
        "issued_at_utc": "2026-09-05T12:00:00Z",
    }


def test_valid_ticket_accepted(nano_spec):
    _, spec_path = nano_spec
    t = validate_ticket(_valid_ticket(spec_path), spec_path, "T06")
    assert t["stage_id"] == "T06"


def test_ticket_rejects_placeholders_and_empty_roots(nano_spec):
    _, spec_path = nano_spec
    bad = _valid_ticket(spec_path)
    bad["protocol_sha256"] = "REPLACE_WITH_VERIFIED_HASH"
    with pytest.raises(ValueError) as ei:
        validate_ticket(bad, spec_path, "T06")
    assert "placeholder" in str(ei.value)

    bad2 = _valid_ticket(spec_path)
    bad2["allowed_write_roots"] = []
    with pytest.raises(ValueError) as ei:
        validate_ticket(bad2, spec_path, "T06")
    assert "allowed_write_roots" in str(ei.value)


def test_ticket_rejects_hash_chain_breaks(nano_spec, tmp_path):
    _, spec_path = nano_spec
    bad = _valid_ticket(spec_path)
    bad["protocol_sha256"] = "0" * 64
    with pytest.raises(ValueError) as ei:
        validate_ticket(bad, spec_path, "T06")
    assert "protocol_sha256" in str(ei.value)

    bad2 = _valid_ticket(spec_path)
    bad2["prerequisite_gate_path"] = str(tmp_path / "missing_gate.json")
    bad2["prerequisite_gate_sha256"] = "0" * 64
    with pytest.raises(ValueError) as ei:
        validate_ticket(bad2, spec_path, "T06")
    assert "missing" in str(ei.value)

    bad3 = _valid_ticket(spec_path)
    bad3["allow_hardware_motion"] = True
    with pytest.raises(ValueError) as ei:
        validate_ticket(bad3, spec_path, "T06")
    assert "hardware" in str(ei.value)

    bad4 = _valid_ticket(spec_path)
    bad4["issued_by"] = "exec"
    with pytest.raises(ValueError) as ei:
        validate_ticket(bad4, spec_path, "T06")
    assert "issued_by" in str(ei.value)


def test_dispatch_refuses_t06_without_ticket(nano_spec):
    spec, spec_path = nano_spec
    with pytest.raises(ValueError) as ei:
        dispatch_stage(str(spec_path), "T06", None)
    assert "no stage ticket" in str(ei.value)


# --------------------------------------------------------------------------- #
# lock + heartbeat
# --------------------------------------------------------------------------- #
def test_lock_lifecycle_and_reacquire():
    with CampaignLock(SELFTEST_CAMPAIGN) as lock:
        assert lock.path.exists()
        doc = json.loads(lock.path.read_text(encoding="utf-8"))
        assert doc["pid"] > 0
        with pytest.raises(RuntimeError) as ei:
            CampaignLock(SELFTEST_CAMPAIGN).acquire()
        assert "LIVE process" in str(ei.value)
    assert not lock.path.exists()  # released
    with CampaignLock(SELFTEST_CAMPAIGN):  # reacquire works
        pass


def test_lock_takes_over_stale_lock_only():
    lock_path = campaign.campaign_lock_path(SELFTEST_CAMPAIGN)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    dead_pid = 999999
    lock_path.write_text(json.dumps({"pid": dead_pid, "acquired_at_utc": "2020-01-01T00:00:00Z"}))
    try:
        with CampaignLock(SELFTEST_CAMPAIGN) as lock:
            doc = json.loads(lock.path.read_text(encoding="utf-8"))
            assert doc["pid"] != dead_pid
            assert doc.get("previous_holder_pid") == dead_pid
    finally:
        if lock_path.exists():
            lock_path.unlink()


def test_heartbeat_updates_atomically(tmp_path):
    hb = Heartbeat(tmp_path, total_episodes=6, interval_s=0.2)
    hb.start()
    hb.advance("k1")
    hb.advance("k2")
    time.sleep(0.5)
    hb.stop()
    doc = json.loads((tmp_path / "heartbeat.json").read_text(encoding="utf-8"))
    assert doc["episodes_done"] == 2
    assert doc["episodes_total"] == 6
    assert doc["last_episode_key"] == "k2"
    assert not (tmp_path / "heartbeat.json.tmp").exists()


def test_gpu_preflight_structure():
    doc = gpu_preflight()
    assert "checked_at_utc" in doc
    assert isinstance(doc.get("gpus", []), list)


# --------------------------------------------------------------------------- #
# spec planning + check-only
# --------------------------------------------------------------------------- #
def test_plan_is_deterministic_and_complete(nano_spec):
    spec, _ = nano_spec
    p1 = plan_from_spec(spec)
    p2 = plan_from_spec(spec)
    assert p1["expected_keys"] == p2["expected_keys"]
    assert p1["expected_key_count"] == 6
    assert len({e["key"] for e in p1["episodes"]}) == 6


@pytest.mark.skipif(not (NEW_ROOT / "configs" / "protocol_v1.json").exists(),
                    reason="production spec absent")
def test_check_only_on_real_nano_spec():
    res = check_only(str(NEW_ROOT / "configs" / "protocol_v1.json"))
    assert res["stage_id"] == "T05_nano"
    assert res["expected_key_count"] == 6
    assert res["conditions"] == ["home"]
    assert set(res["model_variants"]) == {"act_a0", "act_a2", "diffusion"}


def test_record_run_state_roundtrip():
    p = record_run_state(SELFTEST_CAMPAIGN, "run-x", "T05_nano", "PASS", "dir/run-x")
    state = json.loads(p.read_text(encoding="utf-8"))
    assert state["campaign_id"] == SELFTEST_CAMPAIGN
    assert state["stage_status"]["T05_nano"]["last_verdict"] == "PASS"


# --------------------------------------------------------------------------- #
# nano chain: fault injection -> resume (fake deps, real sealing/gates)
# --------------------------------------------------------------------------- #
def test_nano_fault_injection_then_resume_no_duplicate_keys(nano_spec, tmp_path,
                                                            fake_env_seams, monkeypatch):
    spec, spec_path = nano_spec
    deps = fake_deps(spec)

    # --- first attempt: a fake env error at the third episode ---------------
    calls = {"n": 0}
    real_run = deps["run_episode"]

    def faulty_run_episode(env, bundle, condition, seeds, max_steps, trace_path):
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("injected fake env fault at episode 3")
        return real_run(env, bundle, condition, seeds, max_steps, trace_path)

    deps1 = dict(deps)
    deps1["run_episode"] = faulty_run_episode
    from spatial.nano import run_nano
    res1 = run_nano(str(spec_path), deps=deps1)

    assert res1["episodes_sealed"] == 2
    assert res1["gate_verdict"] == "FAIL"
    assert res1["fault"] and "injected fake env fault" in res1["fault"]
    run1_dir = Path(res1["run_dir"])
    assert (run1_dir / "terminal.json").exists()
    term1 = json.loads((run1_dir / "terminal.json").read_text(encoding="utf-8"))
    assert term1["gate_verdict"] == "FAIL"
    gate1 = json.loads((run1_dir / "gate_report.json").read_text(encoding="utf-8"))
    assert gate1["counts"]["missing"] == 4

    # --- second attempt: explicit resume-from, only missing keys -------------
    res2 = run_nano(str(spec_path), resume_from=res1["run_id"], deps=deps)
    assert res2["verdict"] == "PASS"
    assert res2["episodes_sealed"] == 4
    run2_dir = Path(res2["run_dir"])
    manifest2 = json.loads((run2_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest2["resume_from_run"] == res1["run_id"]
    assert len(manifest2["resumed_sealed_keys"]) == 2

    # --- no duplicate keys across attempts ------------------------------------
    keys1 = {json.loads(f.read_text(encoding="utf-8"))["key"]
             for f in (run1_dir / "episodes").glob("*.json")}
    keys2 = {json.loads(f.read_text(encoding="utf-8"))["key"]
             for f in (run2_dir / "episodes").glob("*.json")}
    assert len(keys1) == 2 and len(keys2) == 4
    assert not (keys1 & keys2), "the same key must never be executed twice across attempts"
    combined = keys1 | keys2
    assert combined == set(plan_from_spec(spec)["expected_keys"])


def test_nano_resume_with_nothing_missing_is_noop(nano_spec, fake_env_seams):
    spec, spec_path = nano_spec
    from spatial.nano import run_nano
    res1 = run_nano(str(spec_path), deps=fake_deps(spec))
    assert res1["verdict"] == "PASS"
    res2 = run_nano(str(spec_path), resume_from=res1["run_id"], deps=fake_deps(spec))
    assert res2["exit_code"] == 0
    assert "nothing missing" in res2["reason"]


def test_terminal_and_gate_are_write_once(nano_spec, fake_env_seams):
    spec, spec_path = nano_spec
    from spatial.nano import run_nano
    res = run_nano(str(spec_path), deps=fake_deps(spec))
    run_dir = Path(res["run_dir"])
    term_before = (run_dir / "terminal.json").read_bytes()
    # a second nano on the SAME spec creates a NEW run (new run_id), never rewrites
    res2 = run_nano(str(spec_path), deps=fake_deps(spec))
    assert res2["run_id"] != res["run_id"]
    assert (run_dir / "terminal.json").read_bytes() == term_before
