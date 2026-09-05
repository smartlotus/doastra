"""T00 inventory tests: pure functions on small synthetic CSVs plus read-only
checks against the real historical evidence files (explicit skipif if the old
tree is absent)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from spatial import inventory
from spatial.inventory import (
    _is_valid_row,
    exact_mcnemar_two_sided,
    paired_2x2,
    read_hist_csv,
    seed_series,
    success_counts,
)


def _row(seed: int, success: int, initial: int = 0, model: str = "m") -> dict:
    return {
        "model": model,
        "seed": str(seed),
        "success": str(success),
        "initial_success": str(initial),
        "valid_for_primary": str(1 - initial),
    }


# --------------------------------------------------------------------------- #
# seed_series
# --------------------------------------------------------------------------- #
def test_seed_series_duplicate_seed_rejected():
    rows = [_row(1000, 1), _row(1000, 0)]
    with pytest.raises(ValueError) as ei:
        seed_series(rows, model="m")
    assert "duplicate seed" in str(ei.value)


def test_seed_series_filters_by_model():
    rows = [_row(1, 1, model="a"), _row(2, 0, model="b")]
    series = seed_series(rows, model="a")
    assert set(series) == {1}


# --------------------------------------------------------------------------- #
# paired 2x2
# --------------------------------------------------------------------------- #
def test_paired_2x2_excludes_initial_success_rows():
    """A seed that starts already-in-tolerance stays in the raw table but is
    excluded from the paired (primary) denominator."""
    a = seed_series([_row(1, 1, initial=1), _row(2, 1), _row(3, 0)], model="m")
    b = seed_series([_row(1, 1, initial=1), _row(2, 0), _row(3, 1)], model="m")
    t = paired_2x2(a, b)
    assert t["n_common_raw"] == 3
    assert t["n_common_valid"] == 2          # seed 1 excluded from both
    assert t["excluded_initial_a"] == 1
    assert t["excluded_initial_b"] == 1
    assert t["both"] == 0
    assert t["a_only"] == 1                  # seed 2
    assert t["b_only"] == 1                  # seed 3
    assert t["neither"] == 0


def test_paired_2x2_disjoint_seeds_zero_intersection():
    """Disjoint seed sets must yield an empty intersection — never a fake
    denominator built from unequal sets."""
    a = seed_series([_row(1, 1), _row(2, 1)], model="m")
    b = seed_series([_row(3, 1), _row(4, 0)], model="m")
    t = paired_2x2(a, b)
    assert t["n_common_valid"] == 0
    assert t["both"] == t["a_only"] == t["b_only"] == t["neither"] == 0


def test_paired_2x2_counts_match_manual_expectation():
    a = seed_series([_row(1, 1), _row(2, 1), _row(3, 0), _row(4, 0)], model="m")
    b = seed_series([_row(1, 1), _row(2, 0), _row(3, 1), _row(4, 0)], model="m")
    t = paired_2x2(a, b)
    assert (t["both"], t["a_only"], t["b_only"], t["neither"], t["n_common_valid"]) == (1, 1, 1, 1, 4)


# --------------------------------------------------------------------------- #
# success counts / validity
# --------------------------------------------------------------------------- #
def test_success_counts_separate_raw_and_valid():
    series = seed_series([_row(1, 1, initial=1), _row(2, 1), _row(3, 0)], model="m")
    c = success_counts(series)
    assert c == {"n_raw": 3, "n_valid": 2, "success_raw": 2, "success_valid": 1}


def test_is_valid_row_requires_explicit_flag():
    assert _is_valid_row({"valid_for_primary": "1"})
    assert not _is_valid_row({"valid_for_primary": "0"})
    assert _is_valid_row({})  # default: no initial-success info -> valid


# --------------------------------------------------------------------------- #
# exact McNemar helper
# --------------------------------------------------------------------------- #
def test_exact_mcnemar_symmetric_case():
    r = exact_mcnemar_two_sided(5, 5)
    assert r["n_discordant"] == 10
    assert abs(r["p_double_tail"] - 1.0) < 1e-12  # P(X<=5|n=10,.5) = .623 -> capped at 1


def test_exact_mcnemar_no_discordant():
    assert exact_mcnemar_two_sided(0, 0)["p_double_tail"] == 1.0


def test_exact_mcnemar_matches_historical_value():
    """Historical A2/Diffusion discordants are 15/10; analysis.json claims
    p=0.424356. The double-tail binomial must reproduce it."""
    r = exact_mcnemar_two_sided(15, 10)
    assert abs(r["p_double_tail"] - 0.42435622215270996) < 1e-9


# --------------------------------------------------------------------------- #
# real historical evidence (read-only; explicit skip when old tree absent)
# --------------------------------------------------------------------------- #
_HIST_PRESENT = inventory.A2_CSV.exists() and inventory.DIFFUSION_CSV.exists()


@pytest.mark.skipif(not _HIST_PRESENT,
                    reason="historical CSVs not present (declared read-only resources missing)")
def test_recompute_real_history_matches_plan_claims():
    hist = inventory.recompute_history()
    t = hist["a2_vs_diffusion_2x2"]
    assert t["matches_plan_claim"], f"recomputed table {t['recomputed']} != claim {t['plan_claim']}"
    assert t["recomputed"]["n_common_valid"] == 99
    for model, counts in hist["per_model_success"].items():
        assert counts["matches_claim"], f"{model}: {counts}"
        assert counts["n_raw"] == 100 and counts["n_valid"] == 99
    for label, comp in hist["csv_completeness"].items():
        assert comp["all_seeds_1000_1099_present"], f"{label} missing seeds"
    assert hist["a2_shared_weights_check"]["match"], "A2 probe weights differ from ACT checkpoint"


@pytest.mark.skipif(not inventory.LABEL_REPORT.exists(),
                    reason="label_report.json not present")
def test_target_localisation_full_accounting():
    audit = inventory.target_localisation_audit()
    s = audit["summary"]
    assert s["total_episodes_in_report"] == 208
    assert s["localised"] == 204
    assert s["missing"] == 4
    assert s["missing_episode_ids"] == [11, 102, 113, 187]
    assert len(audit["episodes"]) == 204
    shifts = [e["shift_from_xml_mm"] for e in audit["episodes"]]
    assert all(x is not None for x in shifts)
    assert s["shift_from_xml_mm"]["max"] <= 60.0  # ~51.8mm observed max
    # The report's episodes_at_xml_pose=195 corresponds to the small-shift
    # cluster (calibration residual ~1-3mm over the XML pose); <5mm must
    # reproduce 195 exactly.
    assert s["episodes_shift_below_5mm"] == 195
    assert sum(s["shift_histogram"].values()) == 204


@pytest.mark.skipif(not _HIST_PRESENT, reason="historical CSVs not present")
def test_complete_flag_artifact_documented():
    hist = inventory.recompute_history()
    art = hist["complete_flag_artifact"]
    assert art["historical_complete_flags"] == {
        "A0_queue6": False, "A1_queue3": False, "A2_temporal_ens": False}
    assert "99" in art["explanation"] and "100" in art["explanation"]


# --------------------------------------------------------------------------- #
# build_inventory failure path (no real runs started here)
# --------------------------------------------------------------------------- #
def test_build_inventory_missing_resource_names_path(tmp_path, monkeypatch):
    """A missing declared resource must produce FileNotFoundError naming the
    resource path — never a silent substitute."""
    cfg = json.loads((Path(inventory.NEW_ROOT) / "configs" / "resources.json").read_text(encoding="utf-8"))
    bogus = tmp_path / "no_such_resource.json"
    cfg["resources"]["label_report"]["path"] = str(bogus)
    cfg_path = tmp_path / "resources_broken.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    with pytest.raises(FileNotFoundError) as ei:
        inventory.build_inventory(tmp_path / "out", cfg_path)
    assert "label_report" in str(ei.value)


def test_build_inventory_requires_isolated_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "0")
    with pytest.raises(Exception) as ei:
        inventory.build_inventory(tmp_path / "out")
    assert "isolation" in str(ei.value).lower() or isinstance(ei.value, Exception) and "runtime isolation" in str(ei.value)
