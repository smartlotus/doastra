"""T01 contract tests: spec / model-variant validation with field-named errors."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from spatial.contracts import (
    inference_seed,
    load_model_variants,
    load_spec,
    resolve_model_variants,
    spec_fingerprint,
    validate_model_variants,
    validate_spec,
)
from spatial.isolation import NEW_ROOT


def test_validate_spec_accepts_v1_fixture(v1_spec):
    validate_spec(v1_spec, check_paths=True)  # must not raise


def test_nan_condition_coordinate_rejected_with_field_name(v1_spec):
    spec = copy.deepcopy(v1_spec)
    spec["condition_specs"] = [{"condition_id": "nan_row", "kind": "target_shift",
                                "dx_m": float("nan"), "dy_m": 0.0}]
    with pytest.raises(ValueError) as ei:
        validate_spec(spec)
    assert "dx_m" in str(ei.value)


def test_duplicate_condition_id_rejected(v1_spec):
    spec = copy.deepcopy(v1_spec)
    spec["condition_specs"] = [
        {"condition_id": "dup", "kind": "home", "dx_m": 0.0, "dy_m": 0.0},
        {"condition_id": "dup", "kind": "target_shift", "dx_m": 0.01, "dy_m": 0.0},
    ]
    with pytest.raises(ValueError) as ei:
        validate_spec(spec)
    assert "dup" in str(ei.value)


def test_illegal_model_variant_rejected(v1_spec):
    spec = copy.deepcopy(v1_spec)
    spec["model_specs"] = ["act_a2", "act_v9"]
    with pytest.raises(ValueError) as ei:
        validate_spec(spec)
    assert "model_specs" in str(ei.value) and "act_v9" in str(ei.value)


def test_duplicate_env_seed_rejected(v1_spec):
    spec = copy.deepcopy(v1_spec)
    spec["seeds"]["env_seeds"] = [31000, 31000]
    with pytest.raises(ValueError) as ei:
        validate_spec(spec)
    assert "seeds.env_seeds" in str(ei.value)


def test_missing_checkpoint_rejected(v1_spec, tmp_path):
    spec = copy.deepcopy(v1_spec)
    variants = load_model_variants(spec["model_variants_path"])
    variants["variants"]["act_a0"]["checkpoint_path"] = str(tmp_path / "no_such_ckpt")
    bad = tmp_path / "variants_bad.json"
    bad.write_text(json.dumps(variants), encoding="utf-8")
    with pytest.raises(FileNotFoundError) as ei:
        resolve_model_variants(spec, variants_path=bad)
    assert "act_a0" in str(ei.value) and "no_such_ckpt" in str(ei.value)


def test_checkpoint_fingerprint_mismatch_rejected(v1_spec):
    spec = copy.deepcopy(v1_spec)
    variants = load_model_variants(spec["model_variants_path"])
    variants["variants"]["act_a2"]["fingerprints"]["model.safetensors"] = "0" * 64
    bad = tmp_path = spec["model_variants_path"]
    p = Path(bad)
    original = p.read_text(encoding="utf-8")
    p.write_text(json.dumps(variants), encoding="utf-8")
    try:
        with pytest.raises(ValueError) as ei:
            resolve_model_variants(spec, check_fingerprints=True)
        assert "mismatch" in str(ei.value)
    finally:
        p.write_text(original, encoding="utf-8")


def test_nonexistent_output_root_rejected(v1_spec):
    spec = copy.deepcopy(v1_spec)
    spec["output_root"] = r"C:\Users\28389\Desktop\lerobot\poison"
    with pytest.raises(ValueError) as ei:
        validate_spec(spec, check_paths=False)
    assert "output_root" in str(ei.value)


@pytest.mark.parametrize("field,bad_value", [
    ("max_steps", 0),
    ("max_steps", "1000"),
    ("budget_hours", -1.0),
    ("budget_hours", float("nan")),
    ("protocol_version", 0),
    ("schema_version", 2),
])
def test_scalar_field_errors_carry_field_name(v1_spec, field, bad_value):
    spec = copy.deepcopy(v1_spec)
    spec[field] = bad_value
    with pytest.raises(ValueError) as ei:
        validate_spec(spec, check_paths=False)
    assert field in str(ei.value)


def test_seed_formula_v1():
    seeds = {"inference_seed_base": 1000000, "inference_seed_stride": 1000}
    assert inference_seed(seeds, repeat=1, env_seed=31000) == 1000000 + 1000 * 1 + 31000
    assert inference_seed(seeds, repeat=3, env_seed=31019) == 1000000 + 1000 * 3 + 31019


def test_spec_fingerprint_is_order_insensitive_and_stable(v1_spec):
    a = spec_fingerprint(v1_spec)
    reordered = {k: v1_spec[k] for k in reversed(list(v1_spec.keys()))}
    b = spec_fingerprint(reordered)
    assert a == b
    changed = copy.deepcopy(v1_spec)
    changed["max_steps"] = 4
    assert spec_fingerprint(changed) != a


def test_variant_identity_fields_enforced(v1_spec):
    variants = load_model_variants(v1_spec["model_variants_path"])
    validate_model_variants(variants, check_paths=True)
    assert variants["variants"]["act_a2"]["inference"]["temporal_ensemble_coeff"] == 0.01
    assert variants["variants"]["act_a2"]["inference"]["n_action_steps"] == 1
    assert variants["variants"]["act_a0"]["inference"]["temporal_ensemble_coeff"] is None
    # tampering must fail
    bad = copy.deepcopy(variants)
    bad["variants"]["act_a2"]["inference"]["temporal_ensemble_coeff"] = None
    with pytest.raises(ValueError) as ei:
        validate_model_variants(bad, check_paths=False)
    assert "act_a2" in str(ei.value)


# --------------------------------------------------------------------------- #
# real production configs (read-only; explicit skip when absent)
# --------------------------------------------------------------------------- #
_REAL_VARIANTS = NEW_ROOT / "configs" / "model_variants.json"
_REAL_SPEC = NEW_ROOT / "configs" / "protocol_v1.json"


@pytest.mark.skipif(not _REAL_VARIANTS.exists(), reason="configs/model_variants.json absent")
def test_real_model_variants_valid():
    variants = load_model_variants(_REAL_VARIANTS)
    validate_model_variants(variants, check_paths=True)
    assert set(variants["variants"]) == {"act_a0", "act_a2", "diffusion"}
    a0 = variants["variants"]["act_a0"]
    a2 = variants["variants"]["act_a2"]
    assert a0["checkpoint_path"] == a2["checkpoint_path"], "A2 must share A0 weights"
    assert a0["fingerprints"] == a2["fingerprints"]


@pytest.mark.skipif(not _REAL_SPEC.exists(), reason="configs/protocol_v1.json absent")
def test_real_protocol_v1_spec_valid():
    spec = load_spec(_REAL_SPEC)
    validate_spec(spec, check_paths=True)
    assert spec["stage_id"] == "T05_nano"
    assert spec["max_steps"] == 3
    assert spec["seeds"]["env_seeds"] == [31000, 31001]
