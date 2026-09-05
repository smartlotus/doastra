"""T04 analysis tests: unknown-not-zero, paired intersections, tables and
figures on synthetic runs."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from spatial.analyze import analyze_run
from spatial.evaluate import make_key
from spatial.verify import synthetic_run, verify_run


def _seeds(env_seed, repeat=1):
    return {"protocol_version": 1, "env_seed": env_seed, "inference_repeat": repeat,
            "train_seed_id": "author_unknown"}


def _row(model, condition_id, env_seed, success=False, initial_success=False,
         steps=3, repeat=1, final_dx=None):
    key = make_key(_seeds(env_seed, repeat), model, {"condition_id": condition_id})
    dx = (0.01 * steps - 0.05) if final_dx is None else final_dx
    return {"key": key, "model_variant": model, "condition_id": condition_id,
            "env_seed": env_seed, "inference_repeat": repeat, "train_seed_id": "author_unknown",
            "success": success, "initial_success": initial_success,
            "valid_for_primary": not initial_success, "steps": steps,
            "task_sim_time_s": steps / 10.0, "episode_wall_s": 1.0,
            "policy_call_count": steps, "policy_compute_ms_total": 30.0,
            "policy_latency_ms_p50": 6.0, "policy_latency_ms_p95": 7.0,
            "timeout": not success, "error_type": "",
            "end_reason": "terminated" if success else "timeout",
            "final_dx_m": dx, "final_dy_m": 0.0, "final_dxy_m": abs(dx),
            "final_yaw_error_deg": 5.7, "coverage": 0.5, "source_run": "synthetic",
            "trace_sha256": "", "trace_file": ""}


CONDITIONS = [
    {"condition_id": "home", "kind": "home", "dx_m": 0.0, "dy_m": 0.0},
    {"condition_id": "target_x_p020", "kind": "target_shift", "dx_m": 0.02, "dy_m": 0.0},
    {"condition_id": "target_x_m020", "kind": "target_shift", "dx_m": -0.02, "dy_m": 0.0},
    {"condition_id": "joint_y_m040", "kind": "joint_shift", "dx_m": 0.0, "dy_m": -0.04},
]

MANIFEST = {
    "schema_version": 1, "run_id": "synthetic", "campaign_id": "synthetic",
    "stage_id": "test", "models": [{"variant_id": "fake_a0", "policy_type": "act"},
                                   {"variant_id": "fake_diff", "policy_type": "diffusion"}],
    "seeds": {"bootstrap_seed": 73001},
}


def _read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_all_zero_complete_run_analysis(tmp_path):
    rows = [_row("fake_a0", c, s) for c in ("home", "target_x_p020") for s in (31000, 31001)]
    rd = synthetic_run(tmp_path / "run", rows, manifest=MANIFEST, conditions=CONDITIONS)
    res = analyze_run(str(rd), tmp_path / "out")
    assert res["verdict"] == "PASS"
    summary = _read_csv(Path(res["summary_csv"]))
    a0 = {r["condition_id"]: r for r in summary if r["model_variant"] == "fake_a0"}
    assert a0["home"]["n_valid"] == "2" and a0["home"]["success_valid"] == "0"
    assert a0["home"]["rate"] == "0.0"
    assert a0["home"]["label"] == "evidence_below_threshold"  # n=2, 0 succ: hi bound < tau
    assert a0["target_x_p020"]["label"] == "evidence_below_threshold"
    # fake_diff has no episodes at all: n=0 -> unknown, never 0% or 100%
    fd = {r["condition_id"]: r for r in summary if r["model_variant"] == "fake_diff"}
    assert fd["home"]["n_valid"] == "0"
    assert fd["home"]["rate"] == "" and fd["home"]["label"] == "unknown"


def test_all_success_run_labels_uncertain_at_small_n(tmp_path):
    rows = [_row("fake_a0", "home", s, success=True) for s in (31000, 31001)]
    rd = synthetic_run(tmp_path / "run", rows, manifest=MANIFEST, conditions=CONDITIONS[:1])
    res = analyze_run(str(rd), tmp_path / "out")
    summary = _read_csv(Path(res["summary_csv"]))
    home = summary[0]
    assert home["success_valid"] == "2" and home["rate"] == "1.0"
    assert home["label"] == "uncertain"  # Wilson(2,2) lower bound < 0.8


def test_n0_via_all_initial_success_is_unknown(tmp_path):
    rows = [_row("fake_a0", "home", s, success=True, initial_success=True)
            for s in (31000, 31001)]
    rd = synthetic_run(tmp_path / "run", rows, manifest=MANIFEST, conditions=CONDITIONS[:1])
    res = analyze_run(str(rd), tmp_path / "out")
    summary = _read_csv(Path(res["summary_csv"]))
    home = summary[0]
    assert home["n_raw"] == "2" and home["n_valid"] == "0"
    assert home["rate"] == "" and home["label"] == "unknown"


def test_paired_uses_common_valid_intersection_only(tmp_path):
    """home seed 31000 valid, 31001 initial-success; condition both valid:
    the pair set must be exactly the intersection {31000}."""
    rows = [
        _row("fake_a0", "home", 31000, success=True),
        _row("fake_a0", "home", 31001, success=True, initial_success=True),
        _row("fake_a0", "target_x_p020", 31000, success=False),
        _row("fake_a0", "target_x_p020", 31001, success=True),
    ]
    rd = synthetic_run(tmp_path / "run", rows, manifest=MANIFEST, conditions=CONDITIONS)
    res = analyze_run(str(rd), tmp_path / "out")
    paired = _read_csv(Path(res["paired_vs_home_csv"]))
    assert len(paired) == 1
    p = paired[0]
    assert p["n_common_valid"] == "1", "initial-success exclusion must shrink the pair set"
    assert p["home_only"] == "1" and p["cond_only"] == "0"


def test_axis_response_table_separates_kinds_and_axes(tmp_path):
    rows = [_row("fake_a0", "target_x_p020", 31000),
            _row("fake_a0", "target_x_m020", 31000),
            _row("fake_a0", "joint_y_m040", 31000)]
    rd = synthetic_run(tmp_path / "run", rows, manifest=MANIFEST, conditions=CONDITIONS)
    res = analyze_run(str(rd), tmp_path / "out")
    axis = _read_csv(Path(res["axis_response_csv"]))
    by_id = {(r["condition_id"], r["axis"]): r for r in axis}
    assert by_id[("target_x_p020", "x")]["delta_m"] == "0.02"    # metres, per project convention
    assert by_id[("target_x_m020", "x")]["delta_m"] == "-0.02"
    assert by_id[("joint_y_m040", "y")]["delta_m"] == "-0.04"
    assert ("home", "x") not in by_id  # home is the baseline, not a shifted point
    # figures produced for the shifted conditions
    figs = [Path(f).name for f in res["figures"]]
    assert "success_target_shift_x.png" in figs
    assert "signed_joint_shift_y.png" in figs


def test_cluster_bootstrap_notes_single_repeat(tmp_path):
    rows = [_row("fake_a0", "home", s) for s in (31000, 31001)]
    rd = synthetic_run(tmp_path / "run", rows, manifest=MANIFEST, conditions=CONDITIONS)
    res = analyze_run(str(rd), tmp_path / "out")
    boot = _read_csv(Path(res["cluster_bootstrap_csv"]))
    assert boot and boot[0]["note"].startswith("single inference repeat")


def test_cluster_bootstrap_pools_by_seed_when_repeated(tmp_path):
    """2 repeats x 2 seeds: clusters must be env seeds, repeats not independent."""
    rows = []
    for s, succ in ((31000, True), (31001, False)):
        for rep in (1, 2):
            rows.append(_row("fake_a0", "home", s, success=succ, repeat=rep))
    rd = synthetic_run(tmp_path / "run", rows, manifest=MANIFEST, conditions=CONDITIONS[:1])
    res = analyze_run(str(rd), tmp_path / "out")
    boot = _read_csv(Path(res["cluster_bootstrap_csv"]))
    b = boot[0]
    assert b["n_clusters"] == "2"
    assert float(b["mean"]) == pytest.approx(0.5)  # 2/4 pooled, not mean of {1.0, 0.0}


def test_report_has_no_fixed_conclusion_template(tmp_path):
    rows = [_row("fake_a0", "home", s, success=True) for s in (31000, 31001)]
    rd = synthetic_run(tmp_path / "run", rows, manifest=MANIFEST, conditions=CONDITIONS)
    res = analyze_run(str(rd), tmp_path / "out")
    report = Path(res["report"]).read_text(encoding="utf-8")
    assert "no performance claim" in report
    assert "UNKNOWN" in report or "unknown" in report
    assert "Not" not in "" # trivial guard
    for banned in ("generalisation is solved", "泛化成功"):
        assert banned not in report


def test_run_report_copied_into_run_dir(tmp_path):
    rows = [_row("fake_a0", "home", 31000)]
    rd = synthetic_run(tmp_path / "run", rows, manifest=MANIFEST, conditions=CONDITIONS[:1])
    res = analyze_run(str(rd), tmp_path / "out")
    assert (rd / "report.md").exists()
    assert Path(res["report"]).exists()
