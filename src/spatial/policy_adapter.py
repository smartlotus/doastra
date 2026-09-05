"""T03 policy adapter: explicit-checkpoint LeRobot loading and A0/A2 switching.

Contract notes (plan section 5, T03):
- Loading re-implements the NECESSARY flow of the old ``eval_policies.load_policy``
  against the LeRobot library API (from_pretrained -> eval().to(device) ->
  make_pre_post_processors with dataset stats) WITHOUT importing the old
  module: eval_policies installs a global TDMPC monkey patch and carries old
  default paths. Normalisation is exactly the checkpoint's own pre/post
  processor pipeline — nothing is re-invented.
- A2 switching mirrors the old ``act_horizon_pilot.apply_mode``: config flag
  and the object it names must be swapped TOGETHER (temporal ensembler vs
  action queue), then policy.reset().
- Fingerprints (weights + config) are verified before every load; there is
  deliberately NO latest_checkpoint discovery anywhere in this package.
- The loaded policy carries ``_doastra_inference_context`` (dataset features +
  resolved device + variant id) so run_episode can build inference frames
  while load_policy_variant keeps its documented 4-tuple return.
"""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path

from spatial.contracts import sha256_file
from spatial.isolation import assert_runtime_isolated


def verify_checkpoint_fingerprints(model_spec: dict) -> None:
    """Re-hash the checkpoint files and compare with the declared fingerprints.
    Any mismatch is a hard stop (weights could have drifted or been swapped)."""
    ckpt = Path(model_spec["checkpoint_path"])
    for fname, expected in model_spec["fingerprints"].items():
        f = ckpt / fname
        if not f.exists():
            raise FileNotFoundError(
                f"checkpoint file missing: {f} (variant {model_spec.get('variant_id', '?')})")
        actual = sha256_file(f)
        if actual != expected:
            raise ValueError(
                f"checkpoint fingerprint mismatch for {f}: expected {expected}, found {actual}; "
                f"refusing to load (no auto-substitution)")


def verify_xml_fingerprint(xml_path: str, expected_sha256: str) -> None:
    actual = sha256_file(xml_path)
    if actual != expected_sha256:
        raise ValueError(
            f"env xml fingerprint mismatch for {xml_path}: expected {expected_sha256}, "
            f"found {actual}; refusing to run")


def _resolve_device(device: str):
    import torch

    if device == "auto":
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")
    return torch.device(device)


def apply_inference_mode(policy, inference_cfg: dict, ptype: str) -> None:
    """Apply the variant's inference configuration to a loaded ACT policy.

    Mirrors old apply_mode: n_action_steps and temporal_ensemble_coeff are
    written together, then the matching runtime object is (re)created and the
    other one deleted — otherwise A2 raises AttributeError mid-episode.
    """
    if not inference_cfg:
        return
    if ptype != "act":
        raise ValueError(
            f"inference overrides are only defined for act policies, got {ptype!r} "
            f"with {inference_cfg!r}")
    from lerobot.policies.act.modeling_act import ACTTemporalEnsembler  # noqa: PLC0415

    if "n_action_steps" in inference_cfg:
        policy.config.n_action_steps = inference_cfg["n_action_steps"]
    if "temporal_ensemble_coeff" in inference_cfg:
        policy.config.temporal_ensemble_coeff = inference_cfg["temporal_ensemble_coeff"]

    if policy.config.temporal_ensemble_coeff is not None:
        policy.temporal_ensembler = ACTTemporalEnsembler(
            policy.config.temporal_ensemble_coeff, policy.config.chunk_size)
        if hasattr(policy, "_action_queue"):
            del policy._action_queue
    else:
        if hasattr(policy, "temporal_ensembler"):
            del policy.temporal_ensembler
        policy._action_queue = deque([], maxlen=policy.config.n_action_steps)
    policy.reset()


def load_policy_variant(model_spec: dict, dataset_path: str, device: str) -> tuple:
    """Load one model variant from its explicit checkpoint.

    Returns (policy, preprocessor, postprocessor, policy_type). The policy
    object also carries ``_doastra_inference_context`` = {"ds_features",
    "device", "variant_id"} used by evaluate.run_episode.
    """
    assert_runtime_isolated()
    verify_checkpoint_fingerprints(model_spec)

    import torch  # noqa: PLC0415 - after isolation check
    from lerobot.datasets.lerobot_dataset import LeRobotDatasetMetadata  # noqa: PLC0415
    from lerobot.policies.factory import (  # noqa: PLC0415
        get_policy_class,
        make_pre_post_processors,
    )

    ckpt = Path(model_spec["checkpoint_path"])
    with open(ckpt / "config.json", encoding="utf-8") as f:
        ptype = json.load(f)["type"]
    if ptype != model_spec["policy_type"]:
        raise ValueError(
            f"checkpoint policy type {ptype!r} != declared {model_spec['policy_type']!r} "
            f"for variant {model_spec.get('variant_id', '?')}")

    ds_meta = LeRobotDatasetMetadata(Path(dataset_path).absolute())
    device_t = _resolve_device(device)

    policy = get_policy_class(ptype).from_pretrained(pretrained_name_or_path=str(ckpt.absolute()))
    policy.eval().to(device_t)
    pre, post = make_pre_post_processors(
        policy.config, dataset_stats=ds_meta.stats, pretrained_path=str(ckpt.absolute()))

    policy._doastra_inference_context = {
        "ds_features": ds_meta.features,
        "device": device_t,
        "variant_id": model_spec.get("variant_id", "unknown"),
        "dataset_path": str(Path(dataset_path).absolute()),
    }

    apply_inference_mode(policy, dict(model_spec.get("inference", {})), ptype)
    return policy, pre, post, ptype


def fix_obs_batch(obs_tensor, ptype: str):
    """Old-eval semantics kept verbatim: ACT needs the singleton batch dim of
    every observation.* tensor squeezed (training-serving shape mismatch)."""
    import torch  # noqa: PLC0415

    if ptype == "act":
        for k in list(obs_tensor):
            t = obs_tensor[k]
            if isinstance(t, torch.Tensor) and t.ndim > 1 and t.shape[1] == 1 \
                    and k.startswith("observation."):
                obs_tensor[k] = t.squeeze(1)
    return obs_tensor


def policy_context(policy_bundle_or_policy) -> dict:
    """Fetch the inference context attached by load_policy_variant."""
    policy = policy_bundle_or_policy[0] if isinstance(policy_bundle_or_policy, tuple) \
        else policy_bundle_or_policy
    ctx = getattr(policy, "_doastra_inference_context", None)
    if ctx is None:
        raise ValueError(
            "policy has no _doastra_inference_context; load it via "
            "spatial.policy_adapter.load_policy_variant")
    return ctx


def warmup_policy(policy_bundle: tuple, n_warmup: int = 3) -> None:
    """Independent timing warmup on synthetic zero frames.

    The caller MUST re-reset the policy and the environment afterwards
    (run_episode does both); warmup happens outside any measured episode.
    """
    import numpy as np  # noqa: PLC0415
    import torch  # noqa: PLC0415
    from lerobot.policies.utils import build_inference_frame  # noqa: PLC0415

    policy, pre, post, ptype = policy_bundle
    ctx = policy_context(policy_bundle)
    ds_features = ctx["ds_features"]
    device = ctx["device"]

    img = np.zeros((224, 224, 3), dtype=np.uint8)
    obs = {"cam_top": img, "cam_side": img.copy()}
    for name in ("Rotation", "Pitch", "Elbow", "Wrist_Pitch", "Wrist_Roll"):
        obs[name] = 0.0
    for _ in range(int(n_warmup)):
        with torch.inference_mode():
            frame = build_inference_frame(observation=obs, ds_features=ds_features, device=device)
            obs_t = fix_obs_batch(pre(frame), ptype)
            acts = post(policy.select_action(obs_t))
            if isinstance(acts, dict):
                acts = acts.get("action", acts)
            _ = acts[0].detach().cpu().numpy()
    if device.type == "cuda":
        torch.cuda.synchronize()
    policy.reset()
