"""T04 verify gate tests on synthetic runs: the gate must actually gate."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from spatial.contracts import sha256_file
from spatial.evaluate import make_key
from spatial.verify import synthetic_run, verify_run

MODELS = [{"variant_id": "fake_a0", "policy_type": "act",
           "checkpoint_path": "unused", "fingerprints": {}}]


def _seeds(env_seed, repeat=1):
    return {"protocol_version": 1, "env_seed": env_seed, "inference_repeat": repeat,
            "train_seed_id": "author_unknown"}


def _row(model, condition_id, env_seed, success=False, initial_success=False, steps=3):
    key = make_key(_seeds(env_seed), model, {"condition_id": condition_id})
    dx = 0.01 * steps - 0.05  # synthetic trace geometry (block walks to 0.20+0.01*steps)
    return {"key": key, "model_variant": model, "condition_id": condition_id,
            "env_seed": env_seed, "inference_repeat": 1, "train_seed_id": "author_unknown",
            "success": success, "initial_success": initial_success,
            "valid_for_primary": not initial_success, "steps": steps,
            "task_sim_time_s": steps / 10.0, "episode_wall_s": 1.0,
            "policy_call_count": steps, "policy_compute_ms_total": 30.0,
            "policy_latency_ms_p50": 6.0, "policy_latency_ms_p95": 7.0,
            "timeout": not success, "error_type": "", "end_reason":
                "terminated" if success else "timeout",
            "final_dx_m": dx, "final_dy_m": 0.0, "final_dxy_m": abs(dx),
            "final_yaw_error_deg": 5.7, "coverage": 0.5, "source_run": "synthetic",
            "trace_sha256": "", "trace_file": ""}


def _conditions():
    return [{"condition_id": "home", "kind": "home", "dx_m": 0.0, "dy_m": 0.0},
            {"condition_id": "target_x_p020", "kind": "target_shift",
             "dx_m": 0.02, "dy_m": 0.0}]


def _full_rows(model="fake_a0"):
    rows = []
    for cond in ("home", "target_x_p020"):
        for seed in (31000, 31001):
            rows.append(_row(model, cond, seed, success=False))
    return rows


def _manifest(rows, **over):
    m = {"schema_version": 1, "run_id": "synthetic", "campaign_id": "synthetic",
         "stage_id": "test", "expected_keys": [r["key"] for r in rows],
         "expected_key_count": len(rows), "models": MODELS}
    m.update(over)
    return m


def test_zero_success_complete_run_passes(tmp_path):
    rows = _full_rows()
    rd = synthetic_run(tmp_path / "run", rows, manifest=_manifest(rows),
                       conditions=_conditions())
    gate = verify_run(str(rd))
    assert gate["verdict"] == "PASS", gate["violations"]
    assert gate["counts"]["missing"] == 0 and gate["counts"]["expected"] == 4
    # zero success with complete data is a PASS: the gate judges completeness, not performance
    assert all(v["success_valid"] == 0 for v in gate["per_condition"].values())


def test_deleted_episode_fails(tmp_path):
    rows = _full_rows()
    rd = synthetic_run(tmp_path / "run", rows, manifest=_manifest(rows),
                       conditions=_conditions())
    victim = rows[0]
    fname = hashlib.sha256(victim["key"].encode()).hexdigest()
    (rd / "episodes" / f"{fname}.json").unlink()
    (rd / "traces" / f"{fname}.npz").unlink()
    gate = verify_run(str(rd))
    assert gate["verdict"] == "FAIL"
    assert gate["counts"]["missing"] == 1
    assert any("missing episode keys" in v for v in gate["violations"])


def test_row_count_alone_is_not_enough(tmp_path):
    """Deleting one episode and one expected key must still FAIL on the trace
    of the removed key being absent from episodes... i.e. sets are compared,
    never totals: here totals match but the sets differ."""
    rows = _full_rows()
    rows[0] = _row("fake_a0", "home", 31002)  # replace one key with another
    rd = synthetic_run(tmp_path / "run", rows, manifest=_manifest(_full_rows()),
                       conditions=_conditions())
    gate = verify_run(str(rd))
    assert gate["verdict"] == "FAIL"
    assert gate["counts"]["expected"] == gate["counts"]["observed"] == 4
    assert gate["counts"]["missing"] == 1 and gate["counts"]["unexpected"] == 1


def test_tampered_checkpoint_fingerprint_fails(tmp_path):
    ckpt = tmp_path / "ckpt"
    ckpt.mkdir()
    (ckpt / "weights.bin").write_bytes(b"weights")
    good = sha256_file(ckpt / "weights.bin")
    rows = _full_rows()
    manifest = _manifest(rows, models=[{"variant_id": "fake_a0", "policy_type": "act",
                                        "checkpoint_path": str(ckpt),
                                        "fingerprints": {"weights.bin": good}}])
    rd = synthetic_run(tmp_path / "run", rows, manifest=manifest, conditions=_conditions())
    # tamper AFTER sealing the synthetic run
    (ckpt / "weights.bin").write_bytes(b"TAMPERED")
    gate = verify_run(str(rd))
    assert gate["verdict"] == "FAIL"
    assert any("fingerprint mismatch" in v for v in gate["violations"])


def test_trace_hash_mismatch_fails(tmp_path):
    rows = _full_rows()
    rd = synthetic_run(tmp_path / "run", rows, manifest=_manifest(rows),
                       conditions=_conditions())
    victim = rows[0]
    fname = hashlib.sha256(victim["key"].encode()).hexdigest()
    doc = json.loads((rd / "episodes" / f"{fname}.json").read_text(encoding="utf-8"))
    doc["row"]["trace_sha256"] = "0" * 64
    (rd / "episodes" / f"{fname}.json").write_text(json.dumps(doc), encoding="utf-8")
    gate = verify_run(str(rd))
    assert gate["verdict"] == "FAIL"
    assert any("trace_sha256 mismatch" in v for v in gate["violations"])


def test_duplicate_key_fails(tmp_path):
    rows = _full_rows()
    rd = synthetic_run(tmp_path / "run", rows, manifest=_manifest(rows),
                       conditions=_conditions())
    victim = rows[0]
    fname = hashlib.sha256(victim["key"].encode()).hexdigest()
    doc = (rd / "episodes" / f"{fname}.json").read_text(encoding="utf-8")
    # a second file with the SAME key under a bogus name simulates an
    # attempt-merge bug (two records for one logical episode)
    (rd / "episodes" / f"{'b' * 64}.json").write_text(doc, encoding="utf-8")
    gate = verify_run(str(rd))
    assert gate["verdict"] == "FAIL"
    assert gate["counts"]["duplicate_keys"] == 1


def test_missing_condition_declared_but_absent(tmp_path):
    rows = [r for r in _full_rows() if r["condition_id"] == "home"]
    conds = _conditions() + [{"condition_id": "target_x_m040", "kind": "target_shift",
                              "dx_m": -0.04, "dy_m": 0.0}]
    rd = synthetic_run(tmp_path / "run", rows, manifest=_manifest(rows), conditions=conds)
    gate = verify_run(str(rd))
    # the condition is declared but has no episodes and no expected keys: the
    # gate passes completeness (nothing expected is missing) while the
    # analysis layer must report that condition as UNKNOWN (n=0)
    assert gate["verdict"] == "PASS"
    assert gate["per_condition"]["target_x_m040"]["n_raw"] == 0


def test_gate_is_frozen_on_reverification(tmp_path):
    rows = _full_rows()
    rd = synthetic_run(tmp_path / "run", rows, manifest=_manifest(rows),
                       conditions=_conditions())
    g1 = verify_run(str(rd))
    assert g1["verdict"] == "PASS"
    # tamper after sealing: the sealed verdict must NOT change silently
    victim = rows[0]
    fname = hashlib.sha256(victim["key"].encode()).hexdigest()
    (rd / "episodes" / f"{fname}.json").unlink()
    g2 = verify_run(str(rd))
    assert g2["already_sealed"] is True
    assert g2["verdict"] == "PASS" and g2["counts"] == g1["counts"]


def test_unexpected_key_fails(tmp_path):
    rows = _full_rows() + [_row("intruder", "home", 31000)]
    rd = synthetic_run(tmp_path / "run", rows, manifest=_manifest(_full_rows()),
                       conditions=_conditions())
    gate = verify_run(str(rd))
    assert gate["verdict"] == "FAIL"
    assert gate["counts"]["unexpected"] == 1


def test_endpoint_consistency_enforced(tmp_path):
    rows = _full_rows()
    rd = synthetic_run(tmp_path / "run", rows, manifest=_manifest(rows),
                       conditions=_conditions())
    victim = rows[0]
    fname = hashlib.sha256(victim["key"].encode()).hexdigest()
    doc = json.loads((rd / "episodes" / f"{fname}.json").read_text(encoding="utf-8"))
    doc["row"]["final_dx_m"] = 99.0  # inconsistent with the sealed trace
    (rd / "episodes" / f"{fname}.json").write_text(json.dumps(doc), encoding="utf-8")
    gate = verify_run(str(rd))
    assert gate["verdict"] == "FAIL"
    assert any("final dx/dy mismatch" in v for v in gate["violations"])


def test_initial_success_exclusions_recorded(tmp_path):
    rows = [_row("fake_a0", "home", 31000, success=True, initial_success=True),
            _row("fake_a0", "home", 31001, success=True)]
    rd = synthetic_run(tmp_path / "run", rows, manifest=_manifest(rows),
                       conditions=_conditions()[:1])
    gate = verify_run(str(rd))
    assert gate["verdict"] == "PASS"
    slot = gate["per_condition"]["home"]
    assert slot["n_raw"] == 2 and slot["n_valid"] == 1 and slot["initial_success"] == 1
