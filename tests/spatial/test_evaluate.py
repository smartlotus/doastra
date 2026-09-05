"""T03 evaluate tests: fake policy/env coverage of the recording contract plus
real 3-step smoke runs for A0/A2/diffusion (explicit skip when absent).

Fake tests monkeypatch the two env-touching seams (apply_condition,
make_step_recorder) so the loop, timing, key derivation, sealing and refusal
logic are exercised without MuJoCo. The real smoke runs then verify shapes
and A0/A2 switching on the actual checkpoints.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
import torch

from spatial import evaluate as EV
from spatial.isolation import NEW_ROOT, load_resources

_XML_PATH = str(Path(load_resources()["resources"]["env_xml"]["path"]))
_DS_PATH = str(Path(load_resources()["resources"]["dataset"]["path"]))
_VARIANTS = NEW_ROOT / "configs" / "model_variants.json"

DS_FEATURES = {
    "observation.images.cam_top": {"dtype": "video", "shape": [224, 224, 3],
                                   "names": ["channels", "height", "width"]},
    "observation.images.cam_side": {"dtype": "video", "shape": [224, 224, 3],
                                    "names": ["channels", "height", "width"]},
    "observation.state": {"dtype": "float32", "shape": [5],
                          "names": ["Rotation", "Pitch", "Elbow", "Wrist_Pitch", "Wrist_Roll"]},
}


def _fake_obs():
    img = np.full((224, 224, 3), 128, dtype=np.uint8)
    return {"cam_top": img, "cam_side": img.copy(),
            "Rotation": 0.0, "Pitch": 0.0, "Elbow": 0.0, "Wrist_Pitch": 0.0, "Wrist_Roll": 0.0}


def _fake_truth(initial_success=False):
    return {"initial_success": initial_success, "target_xy": [0.25, 0.0],
            "block_xy": [0.2, 0.0], "condition_id": "home"}


def _install_fake_env_seams(monkeypatch, initial_success=False, block_xy=(0.2, 0.0)):
    def fake_apply(env, condition, env_seed, pos_tol_m=0.015, yaw_tol_deg=5.0):
        return _fake_obs(), _fake_truth(initial_success)

    def fake_recorder(env, pos_tol, yaw_tol):
        def record():
            return {"block_xy": list(block_xy), "block_yaw_rad": 0.1,
                    "target_xy": [0.25, 0.0], "target_yaw_rad": 0.0,
                    "ee_xy": [0.15, 0.0], "mocap_cmd_xy": [0.15, 0.0],
                    "joint_state": [0.0] * 5, "dxy_m": 0.05, "yaw_error_deg": 5.7,
                    "coverage": 0.5}
        return record

    monkeypatch.setattr(EV, "apply_condition", fake_apply)
    monkeypatch.setattr(EV, "make_step_recorder", fake_recorder)


class FakePolicy:
    def __init__(self, variant_id="fake_a0", nan_after=None, bad_shape_after=None):
        self.variant_id = variant_id
        self.reset_calls = 0
        self.calls = 0
        self.nan_after = nan_after
        self.bad_shape_after = bad_shape_after

    def reset(self):
        self.reset_calls += 1

    def select_action(self, obs):
        self.calls += 1
        if self.nan_after is not None and self.calls > self.nan_after:
            return torch.tensor([[float("nan"), 0.0]])
        if self.bad_shape_after is not None and self.calls > self.bad_shape_after:
            return torch.tensor([[0.1, 0.0, 0.2]])
        return torch.tensor([[0.25, 0.0]])


class FakeEnv:
    def __init__(self, terminate_at=5, env_max_steps=1000):
        self.terminate_at = terminate_at
        self.env_max_steps = env_max_steps
        self.steps_taken = 0
        self.data = type("D", (), {"time": 0.0})()

    def step(self, action):
        self.steps_taken += 1
        self.data.time += 0.1
        terminated = self.steps_taken >= self.terminate_at
        truncated = self.steps_taken >= self.env_max_steps
        return _fake_obs(), -0.01, terminated, truncated, {"dxy": 0.01, "dyaw": 1.0}


def make_bundle(variant_id="fake_a0", policy=None, **policy_kw):
    p = policy if policy is not None else FakePolicy(variant_id=variant_id, **policy_kw)
    p._doastra_inference_context = {"ds_features": DS_FEATURES,
                                    "device": torch.device("cpu"),
                                    "variant_id": variant_id,
                                    "dataset_path": "fake"}
    return (p, lambda x: x, lambda x: x, "act")


def make_seeds(env_seed=31000, repeat=1):
    return {"protocol_version": 1, "env_seed": env_seed, "inference_repeat": repeat,
            "inference_seed": 1000000 + 1000 * repeat + env_seed,
            "train_seed_id": "author_unknown", "run_id": "test_run"}


CONDITION = {"condition_id": "home", "kind": "home", "dx_m": 0.0, "dy_m": 0.0}


def _expected_key(seeds, variant_id="fake_a0"):
    return "|".join([str(seeds["protocol_version"]), variant_id, "home",
                     str(seeds["env_seed"]), str(seeds["inference_repeat"]),
                     seeds["train_seed_id"]])


def _fname(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# fake-loop contract tests
# --------------------------------------------------------------------------- #
def test_success_terminates_and_seals_trace(tmp_path, monkeypatch):
    _install_fake_env_seams(monkeypatch)
    run_dir = tmp_path / "run"
    row = EV.run_episode(FakeEnv(terminate_at=5), make_bundle(), CONDITION,
                         make_seeds(), 1000, run_dir / "traces")
    assert row["success"] is True
    assert row["end_reason"] == "terminated"
    assert row["steps"] == 5
    assert row["valid_for_primary"] is True and row["initial_success"] is False
    assert row["policy_call_count"] == 5
    trace = run_dir / "traces" / f"{_fname(_expected_key(make_seeds()))}.npz"
    assert trace.exists() and not list((run_dir / "traces").glob("*.tmp"))
    with np.load(trace, allow_pickle=False) as z:
        assert z["t"].tolist() == list(range(6))
        assert z["block_xy"].shape == (6, 2)
        assert z["action_xy"].shape == (5, 2)          # t0 has no action
        assert z["joint_state"].shape == (6, 5)
        assert str(z["key"]) == _expected_key(make_seeds())
    assert row["trace_sha256"] == hashlib.sha256(trace.read_bytes()).hexdigest()
    episode = json.loads((run_dir / "episodes" /
                          f"{_fname(_expected_key(make_seeds()))}.json").read_text(encoding="utf-8"))
    assert episode["key"] == _expected_key(make_seeds())
    assert episode["row"]["steps"] == 5


def test_timeout_recorded(tmp_path, monkeypatch):
    _install_fake_env_seams(monkeypatch)
    row = EV.run_episode(FakeEnv(terminate_at=10**9), make_bundle(), CONDITION,
                         make_seeds(), 7, tmp_path / "r" / "traces")
    assert row["steps"] == 7
    assert row["timeout"] is True
    assert row["end_reason"] == "timeout"
    assert row["success"] is False


def test_initial_success_excluded_from_primary(tmp_path, monkeypatch):
    _install_fake_env_seams(monkeypatch, initial_success=True)
    row = EV.run_episode(FakeEnv(terminate_at=3), make_bundle(), CONDITION,
                         make_seeds(), 1000, tmp_path / "r" / "traces")
    assert row["initial_success"] is True
    assert row["valid_for_primary"] is False
    assert row["success"] is True  # reached again, but excluded from the primary denominator


def test_nan_policy_output_recorded_error_env_never_stepped(tmp_path, monkeypatch):
    _install_fake_env_seams(monkeypatch)
    env = FakeEnv(terminate_at=3)
    row = EV.run_episode(env, make_bundle(nan_after=0), CONDITION,
                         make_seeds(), 1000, tmp_path / "r" / "traces")
    assert row["end_reason"] == "error"
    assert row["error_type"].startswith("policy_output_invalid")
    assert env.steps_taken == 0
    assert row["steps"] == 0
    assert row["success"] is False
    with np.load(tmp_path / "r" / "traces" /
                 f"{_fname(_expected_key(make_seeds()))}.npz", allow_pickle=False) as z:
        assert z["t"].tolist() == [0]
        assert z["action_xy"].shape == (0, 2)


def test_bad_shape_output_recorded_error(tmp_path, monkeypatch):
    _install_fake_env_seams(monkeypatch)
    env = FakeEnv(terminate_at=3)
    row = EV.run_episode(env, make_bundle(bad_shape_after=0), CONDITION,
                         make_seeds(), 1000, tmp_path / "r" / "traces")
    assert row["error_type"].startswith("policy_output_invalid")
    assert env.steps_taken == 0


def test_policy_exception_recorded(tmp_path, monkeypatch):
    _install_fake_env_seams(monkeypatch)

    class Boom(FakePolicy):
        def select_action(self, obs):
            raise RuntimeError("boom")

    row = EV.run_episode(FakeEnv(), make_bundle(policy=Boom()), CONDITION,
                         make_seeds(), 1000, tmp_path / "r" / "traces")
    assert row["error_type"] == "policy_exception:RuntimeError"
    assert row["end_reason"] == "error"


def test_existing_key_refuses_overwrite(tmp_path, monkeypatch):
    _install_fake_env_seams(monkeypatch)
    traces = tmp_path / "r" / "traces"
    EV.run_episode(FakeEnv(), make_bundle(), CONDITION, make_seeds(), 1000, traces)
    with pytest.raises(FileExistsError):
        EV.run_episode(FakeEnv(), make_bundle(), CONDITION, make_seeds(), 1000, traces)


def test_cross_episode_policy_reset(tmp_path, monkeypatch):
    _install_fake_env_seams(monkeypatch)
    bundle = make_bundle()
    traces = tmp_path / "r" / "traces"
    EV.run_episode(FakeEnv(), bundle, CONDITION, make_seeds(env_seed=31000), 1000, traces)
    EV.run_episode(FakeEnv(), bundle, CONDITION, make_seeds(env_seed=31001), 1000, traces)
    assert bundle[0].reset_calls == 2  # P-01: exactly one policy.reset per episode


def test_distinct_keys_use_distinct_filenames(tmp_path, monkeypatch):
    _install_fake_env_seams(monkeypatch)
    traces = tmp_path / "r" / "traces"
    EV.run_episode(FakeEnv(), make_bundle(), CONDITION, make_seeds(env_seed=31000), 1000, traces)
    EV.run_episode(FakeEnv(), make_bundle(), CONDITION, make_seeds(env_seed=31001), 1000, traces)
    files = sorted(p.name for p in traces.glob("*.npz"))
    assert len(files) == 2 and files[0] != files[1]
    for f in files:
        assert len(f.split(".")[0]) == 64  # full sha256 hex, no logical-key chars


def test_logical_key_chars_never_reach_filenames(tmp_path, monkeypatch):
    _install_fake_env_seams(monkeypatch)
    seeds = make_seeds()
    assert "|" in _expected_key(seeds)  # the logical key contains '|'
    row = EV.run_episode(FakeEnv(), make_bundle(), CONDITION, seeds, 1000,
                         tmp_path / "r" / "traces")
    assert row["trace_file"].endswith(".npz") and "|" not in row["trace_file"]


def test_row_fields_complete(tmp_path, monkeypatch):
    _install_fake_env_seams(monkeypatch)
    row = EV.run_episode(FakeEnv(), make_bundle(), CONDITION, make_seeds(), 1000,
                         tmp_path / "r" / "traces")
    for field in EV.ROW_FIELDS:
        assert field in row, f"missing episodes.csv field {field}"


# --------------------------------------------------------------------------- #
# real smoke: A0/A2/diffusion, 3 steps each on the real env (explicit skip)
# --------------------------------------------------------------------------- #
def _smoke_spec(variant):
    return {"model_specs": [variant], "schema_version": 1, "protocol_version": 1,
            "stage_id": "smoke", "campaign_id": "smoke",
            "condition_specs": {"builtin": "v1_26"},
            "seeds": {"env_seeds": [31000], "inference_repeats": [1],
                      "train_seed_id": "author_unknown",
                      "inference_seed_base": 1000000, "inference_seed_stride": 1000},
            "max_steps": 3, "budget_hours": 1.0, "output_root": str(NEW_ROOT / "runs"),
            "model_variants_path": str(_VARIANTS)}


@pytest.mark.skipif(not (_VARIANTS.exists() and Path(_XML_PATH).exists()),
                    reason="real resources absent")
@pytest.mark.parametrize("variant", ["act_a0", "act_a2", "diffusion"])
def test_real_smoke_three_steps(tmp_path, variant):
    from spatial import env_adapter as EA
    from spatial.policy_adapter import load_policy_variant, warmup_policy
    from spatial.contracts import resolve_model_variants

    resolved = resolve_model_variants(_smoke_spec(variant))
    env = EA.make_env(_XML_PATH, max_steps=10)
    try:
        bundle = load_policy_variant(resolved[variant], _DS_PATH, "auto")
        warmup_policy(bundle, n_warmup=2)
        p = bundle[0]
        if variant == "act_a2":
            assert hasattr(p, "temporal_ensembler") and not hasattr(p, "_action_queue")
        if variant == "act_a0":
            assert hasattr(p, "_action_queue") and not hasattr(p, "temporal_ensembler")

        seeds = make_seeds(env_seed=31000)
        traces = tmp_path / variant / "traces"
        row = EV.run_episode(env, bundle, CONDITION, seeds, 3, traces)
        assert row["steps"] == 3
        assert row["policy_call_count"] == 3
        assert row["end_reason"] == "timeout"
        assert row["model_variant"] == variant
        trace = traces / row["trace_file"]
        with np.load(trace, allow_pickle=False) as z:
            assert z["t"].tolist() == [0, 1, 2, 3]
            assert z["action_xy"].shape == (3, 2)
            assert np.all(np.isfinite(z["action_xy"]))
            assert z["block_xy"].shape == (4, 2)
            assert np.all(np.isfinite(z["block_xy"]))
        gc_collect_cuda()
    finally:
        env.close()


def gc_collect_cuda():
    import gc

    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
