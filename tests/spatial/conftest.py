"""Shared pytest configuration for tests/spatial.

Adds NEW_ROOT/src to sys.path so pytest can import the ``spatial`` package
when run from NEW_ROOT (the launcher enforces cwd=NEW_ROOT anyway). Does not
touch the global PYTHONPATH or any old test configuration.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

NEW_ROOT = Path(__file__).resolve().parents[2]
SRC = NEW_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def v1_spec(tmp_path) -> dict:
    """A legal protocol-V1 spec with the full 4.1 condition set and a
    temporary (hermetic) model-variant manifest. Never reads the production
    spec; never touches the old tree."""
    ckpt = tmp_path / "fake_final_model"
    ckpt.mkdir()
    weights = b"fake-weights-for-contract-tests"
    cfg = b'{"type": "act"}'
    (ckpt / "model.safetensors").write_bytes(weights)
    (ckpt / "config.json").write_bytes(cfg)
    xml = tmp_path / "human_env.xml"
    xml.write_text("<mujoco model='test'/>", encoding="utf-8")
    dataset = tmp_path / "so100-pusht"
    dataset.mkdir()

    fp_weights = _sha256_bytes(weights)
    fp_cfg = _sha256_bytes(cfg)
    variants = {
        "schema_version": 1,
        "variants": {
            "act_a0": {
                "policy_type": "act",
                "checkpoint_path": str(ckpt),
                "inference": {"n_action_steps": 6, "temporal_ensemble_coeff": None},
                "train_seed_id": "author_unknown",
                "fingerprints": {"model.safetensors": fp_weights, "config.json": fp_cfg},
            },
            "act_a2": {
                "policy_type": "act",
                "checkpoint_path": str(ckpt),
                "inference": {"n_action_steps": 1, "temporal_ensemble_coeff": 0.01},
                "train_seed_id": "author_unknown",
                "fingerprints": {"model.safetensors": fp_weights, "config.json": fp_cfg},
            },
            "diffusion": {
                "policy_type": "diffusion",
                "checkpoint_path": str(ckpt),
                "inference": {},
                "train_seed_id": "author_unknown",
                "fingerprints": {"model.safetensors": fp_weights, "config.json": fp_cfg},
            },
        },
    }
    variants_path = tmp_path / "model_variants.json"
    variants_path.write_text(json.dumps(variants), encoding="utf-8")

    return {
        "schema_version": 1,
        "protocol_version": 1,
        "protocol_id": "spatial_v1_test",
        "campaign_id": "spatial_v1",
        "stage_id": "T01_test",
        "model_variants_path": str(variants_path),
        "model_specs": ["act_a0", "act_a2", "diffusion"],
        "condition_specs": {"builtin": "v1_26"},
        "seeds": {
            "env_seeds": [31000, 31001],
            "inference_repeats": [1],
            "train_seed_id": "author_unknown",
            "inference_seed_base": 1000000,
            "inference_seed_stride": 1000,
        },
        "max_steps": 3,
        "budget_hours": 1.0,
        "output_root": str(tmp_path / "runs"),
        "success_predicate": {"pos_tol_m": 0.015, "yaw_tol_deg": 5.0},
        "initial_predicate": {"pos_tol_m": 0.015, "yaw_tol_deg": 5.0},
        "metrics": {"tau": 0.8, "bootstrap_seed": 73001, "bootstrap_resamples": 2000},
        "environment": {
            "xml_path": str(xml),
            "dataset_path": str(dataset),
        },
    }
