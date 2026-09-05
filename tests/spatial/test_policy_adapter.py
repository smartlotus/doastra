"""T03 policy adapter tests: A0/A2 mode switching, fingerprint enforcement,
fix_obs_batch semantics, plus a real ACT load (read-only, explicit skip)."""

from __future__ import annotations

import hashlib
import json
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch

from spatial import policy_adapter as PA
from spatial.contracts import load_model_variants
from spatial.isolation import NEW_ROOT


class FakeActPolicy:
    """Mimics the ACT config/queue/ensembler surface apply_inference_mode touches."""

    def __init__(self):
        self.config = SimpleNamespace(n_action_steps=6, temporal_ensemble_coeff=None,
                                      chunk_size=16)
        self._action_queue = deque([], maxlen=6)
        self.reset_calls = 0

    def reset(self):
        self.reset_calls += 1


def test_apply_inference_mode_a2_switches_to_ensembler():
    p = FakeActPolicy()
    PA.apply_inference_mode(p, {"n_action_steps": 1, "temporal_ensemble_coeff": 0.01}, "act")
    assert p.config.n_action_steps == 1
    assert p.config.temporal_ensemble_coeff == 0.01
    assert hasattr(p, "temporal_ensembler"), "A2 requires the temporal ensembler"
    assert not hasattr(p, "_action_queue"), "the mutually exclusive queue must be deleted"
    assert p.temporal_ensembler.chunk_size == 16
    assert p.reset_calls == 1


def test_apply_inference_mode_a0_restores_queue():
    p = FakeActPolicy()
    p.temporal_ensembler = object()  # pretend A2 state first
    PA.apply_inference_mode(p, {"n_action_steps": 6, "temporal_ensemble_coeff": None}, "act")
    assert p.config.n_action_steps == 6
    assert p.config.temporal_ensemble_coeff is None
    assert not hasattr(p, "temporal_ensembler")
    assert isinstance(p._action_queue, deque) and p._action_queue.maxlen == 6
    assert p.reset_calls == 1


def test_apply_inference_mode_empty_config_is_noop():
    p = FakeActPolicy()
    PA.apply_inference_mode(p, {}, "act")
    assert p.config.n_action_steps == 6 and p.reset_calls == 0


def test_apply_inference_mode_rejected_for_non_act():
    with pytest.raises(ValueError) as ei:
        PA.apply_inference_mode(FakeActPolicy(), {"n_action_steps": 1}, "diffusion")
    assert "act" in str(ei.value)


def test_checkpoint_fingerprint_mismatch_hard_stop(tmp_path):
    ckpt = tmp_path / "final_model"
    ckpt.mkdir()
    (ckpt / "model.safetensors").write_bytes(b"real-weights")
    spec = {"checkpoint_path": str(ckpt), "variant_id": "x",
            "fingerprints": {"model.safetensors": "0" * 64}}
    with pytest.raises(ValueError) as ei:
        PA.verify_checkpoint_fingerprints(spec)
    assert "mismatch" in str(ei.value)


def test_checkpoint_file_missing_hard_stop(tmp_path):
    spec = {"checkpoint_path": str(tmp_path), "variant_id": "x",
            "fingerprints": {"model.safetensors": "0" * 64}}
    with pytest.raises(FileNotFoundError):
        PA.verify_checkpoint_fingerprints(spec)


def test_xml_fingerprint_mismatch_hard_stop(tmp_path):
    xml = tmp_path / "env.xml"
    xml.write_text("<mujoco/>")
    with pytest.raises(ValueError) as ei:
        PA.verify_xml_fingerprint(str(xml), "0" * 64)
    assert "xml fingerprint mismatch" in str(ei.value)
    good = hashlib.sha256(b"<mujoco/>").hexdigest()
    PA.verify_xml_fingerprint(str(xml), good)  # must not raise


def test_fix_obs_batch_semantics_kept():
    # Old-eval semantics, copied verbatim: squeeze(1) ONLY when an
    # observation.* tensor has a singleton SECOND dim (e.g. a (1,1,5) state
    # frame becomes (1,5)); everything else passes through unchanged.
    state = torch.zeros(1, 1, 5)                    # frame+batch singleton -> squeezed
    img = torch.zeros(1, 3, 224, 224)               # shape[1]=3 -> untouched
    other = torch.zeros(1, 2)
    out = PA.fix_obs_batch({"observation.state": state, "observation.images.cam_top": img,
                            "other": other}, "act")
    assert out["observation.state"].shape == (1, 5)
    assert out["observation.images.cam_top"].shape == (1, 3, 224, 224)
    assert out["other"].shape == (1, 2)
    obs2 = {"observation.state": torch.zeros(1, 1, 5)}
    out2 = PA.fix_obs_batch(obs2, "diffusion")
    assert out2["observation.state"].shape == (1, 1, 5)  # diffusion untouched


def test_policy_context_missing_raises():
    class Bare:
        pass

    with pytest.raises(ValueError) as ei:
        PA.policy_context((Bare(), None, None, "act"))
    assert "_doastra_inference_context" in str(ei.value)


# --------------------------------------------------------------------------- #
# real checkpoint loads (read-only; explicit skip when resources absent)
# --------------------------------------------------------------------------- #
_REAL_ACT = NEW_ROOT / "configs" / "model_variants.json"


@pytest.mark.skipif(not _REAL_ACT.exists(), reason="model_variants manifest absent")
def test_real_act_a0_and_a2_load_modes():
    from spatial.contracts import resolve_model_variants

    spec = {"model_specs": ["act_a0", "act_a2"], "schema_version": 1,
            "protocol_version": 1, "stage_id": "test", "campaign_id": "test",
            "condition_specs": {"builtin": "v1_26"},
            "seeds": {"env_seeds": [1], "inference_repeats": [1],
                      "train_seed_id": "author_unknown",
                      "inference_seed_base": 1000000, "inference_seed_stride": 1000},
            "max_steps": 3, "budget_hours": 1.0,
            "output_root": str(NEW_ROOT / "runs"),
            "model_variants_path": str(_REAL_ACT)}
    resolved = resolve_model_variants(spec)
    ds_path = r"C:\Users\28389\Desktop\lerobot\so101-workspace\work\data\so100-pusht"
    policy, pre, post, ptype = PA.load_policy_variant(resolved["act_a0"], ds_path, "cpu")
    assert ptype == "act"
    assert policy.config.n_action_steps == 6
    assert policy.config.temporal_ensemble_coeff is None
    assert hasattr(policy, "_action_queue")
    ctx = PA.policy_context((policy, pre, post, ptype))
    assert ctx["variant_id"] == "act_a0"
    assert "observation.images.cam_top" in ctx["ds_features"]

    policy2, pre2, post2, ptype2 = PA.load_policy_variant(resolved["act_a2"], ds_path, "cpu")
    assert policy2.config.n_action_steps == 1
    assert policy2.config.temporal_ensemble_coeff == 0.01
    assert hasattr(policy2, "temporal_ensembler")
    assert not hasattr(policy2, "_action_queue")
