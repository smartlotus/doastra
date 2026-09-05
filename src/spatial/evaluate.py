"""T03 serial episode execution and tamper-evident recording.

Per-episode flow (plan sections 3.1/3.2/5-T03):
1. exactly one conditioned reset via env_adapter.apply_condition (the t0
   predicate uses the FINAL conditioned state);
2. policy.reset() (P-01) + inference RNG seeding per the V1 formula;
3. policy loop: build_inference_frame -> pre -> fix_obs_batch ->
   select_action -> post, timed with CUDA sync; image rendering and env.step
   are never inside the policy timing;
4. policy output validated (finite, shape (2,)) BEFORE touching the env;
   invalid output ends the episode as an error — the env is never stepped
   with NaN actions;
5. ground truth (block/target/EE/joints) and the full 0-180 deg yaw error are
   recorded every step for logs/metrics only — never as policy input;
6. traces are written to a .tmp file, validated (lengths, finiteness, key),
   then atomically renamed; sealed files are never overwritten. The Windows
   filename is the full SHA256 hex of the logical episode key; the JSON keeps
   the original key and the mapping is verified here.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import numpy as np

from spatial import metrics
from spatial.env_adapter import apply_condition  # default; tests may monkeypatch
from spatial.isolation import IsolationError, assert_runtime_isolated
from spatial.policy_adapter import fix_obs_batch, policy_context

ROW_FIELDS = [
    "protocol_version", "model_variant", "condition_id", "env_seed",
    "inference_repeat", "train_seed_id", "key",
    "success", "initial_success", "valid_for_primary", "steps",
    "task_sim_time_s", "episode_wall_s",
    "policy_call_count", "policy_compute_ms_total",
    "policy_latency_ms_p50", "policy_latency_ms_p95",
    "timeout", "error_type", "end_reason",
    "final_dx_m", "final_dy_m", "final_dxy_m", "final_yaw_error_deg",
    "coverage", "source_run", "trace_sha256", "trace_file",
]

DEFAULT_POS_TOL_M = 0.015
DEFAULT_YAW_TOL_DEG = 5.0

FORWARD_COUNTING_NOTE = (
    "policy_call_count counts select_action invocations, NOT network forwards. "
    "ACT queue mode (A0) and the diffusion policy BOTH fill an action queue of "
    "n_action_steps=6 with one network forward and then pop one action per step: "
    "for them roughly 1 forward serves 6 select_action calls (the queue drains "
    "once per episode after policy.reset). Temporal-ensemble mode (A2) forwards "
    "on every single call. Per-call latencies therefore mix forward-heavy and "
    "pop-only calls; see policy_latency_ms_p50/p95 for the split.")


def make_key(seeds: dict, model_variant: str, condition: dict) -> str:
    """episode key = protocol_version|model_variant|condition_id|env_seed|
    inference_repeat|train_seed_id (plan 3.1)."""
    return "|".join([
        str(seeds["protocol_version"]),
        str(model_variant),
        str(condition["condition_id"]),
        str(seeds["env_seed"]),
        str(seeds["inference_repeat"]),
        str(seeds["train_seed_id"]),
    ])


def _trace_filename(key: str) -> str:
    """Windows-safe file name: full SHA256 hex of the logical key."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def make_step_recorder(env, pos_tol_m: float, yaw_tol_deg: float):
    """Per-step ground-truth recorder for a REAL env (tests monkeypatch this)."""
    from spatial.env_adapter import get_truth, identify_bodies, load_old_env_modules

    ids = identify_bodies(env.model)
    act_adrs = [int(env.model.jnt_qposadr[j]) for j in env.act_ids]
    t_region_coverage = load_old_env_modules()["helper"]["module"].t_region_coverage

    def record() -> dict:
        truth = get_truth(env.model, env.data, ids, act_adrs)
        pred = metrics.pose_match(env.model, env.data, pos_tol_m, yaw_tol_deg,
                                  sign_site=ids["sign_site"], block_site=ids["block_site"])
        try:
            cov = float(t_region_coverage(env.model, env.data))
        except Exception:  # noqa: BLE001 - helper guards internally; belt and braces
            cov = float("nan")
        return {
            "block_xy": truth["block_xy"],
            "block_yaw_rad": truth["block_yaw_rad"],
            "target_xy": truth["target_xy"],
            "target_yaw_rad": truth["target_yaw_rad"],
            "ee_xy": truth["ee_xy"],
            "mocap_cmd_xy": truth["mocap_cmd_xy"],
            "joint_state": truth["joint_state"],
            "dxy_m": pred["dxy_m"],
            "yaw_error_deg": pred["yaw_err_deg"],
            "coverage": cov,
        }

    return record


def _policy_step(policy, pre, post, ptype: str, obs: dict, ctx: dict):
    """One timed select_action with CUDA-synchronised device work."""
    import torch  # noqa: PLC0415 - after isolation check
    from lerobot.policies.utils import build_inference_frame  # noqa: PLC0415

    device = ctx["device"]
    if device.type == "cuda":
        torch.cuda.synchronize()
    t0 = time.perf_counter()
    with torch.inference_mode():
        frame = build_inference_frame(observation=obs, ds_features=ctx["ds_features"],
                                      device=device)
        obs_t = fix_obs_batch(pre(frame), ptype)
        acts = post(policy.select_action(obs_t))
        if isinstance(acts, dict):
            acts = acts.get("action", acts)
    if device.type == "cuda":
        torch.cuda.synchronize()
    return acts, (time.perf_counter() - t0) * 1000.0


def run_episode(env, policy_bundle: tuple, condition: dict, seeds: dict,
                max_steps: int, trace_path: str) -> dict:
    """Run ONE conditioned episode and seal its trace + episode record.

    trace_path is the traces DIRECTORY; the trace file is
    <sha256(key)>.npz inside it and the episode record <sha256(key)>.json in
    the sibling episodes/ directory. Returns the episodes.csv row dict.
    """
    assert_runtime_isolated()
    policy, pre, post, ptype = policy_bundle
    ctx = policy_context(policy_bundle)

    for field in ("protocol_version", "env_seed", "inference_repeat",
                  "inference_seed", "train_seed_id"):
        if field not in seeds:
            raise ValueError(f"seeds.{field}: missing required seed field")
    key = make_key(seeds, ctx["variant_id"], condition)
    fname = _trace_filename(key)

    traces_dir = Path(trace_path)
    episodes_dir = traces_dir.parent / "episodes"
    traces_dir.mkdir(parents=True, exist_ok=True)
    episodes_dir.mkdir(parents=True, exist_ok=True)
    trace_final = traces_dir / f"{fname}.npz"
    trace_tmp = traces_dir / f"{fname}.npz.tmp"
    episode_final = episodes_dir / f"{fname}.json"
    if trace_final.exists() or episode_final.exists():
        raise FileExistsError(
            f"episode key already sealed for this run; overwrite refused: {key}")

    pos_tol = float(seeds.get("pos_tol_m", DEFAULT_POS_TOL_M))
    yaw_tol = float(seeds.get("yaw_tol_deg", DEFAULT_YAW_TOL_DEG))

    import torch  # noqa: PLC0415

    wall_start = time.perf_counter()
    obs, truth = apply_condition(env, condition, int(seeds["env_seed"]),
                                 pos_tol_m=pos_tol, yaw_tol_deg=yaw_tol)
    policy.reset()  # P-01: clear action/observation queues between episodes

    torch.manual_seed(int(seeds["inference_seed"]))
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(int(seeds["inference_seed"]))

    record = make_step_recorder(env, pos_tol, yaw_tol)
    runtime_flags = {
        "torch_deterministic": bool(torch.are_deterministic_algorithms_enabled()),
        "cudnn_benchmark": bool(torch.backends.cudnn.benchmark),
        "cuda_available": bool(torch.cuda.is_available()),
        "device": str(ctx["device"]),
    }

    t0_rec = record()
    initial_target = np.array(truth["target_xy"], dtype=float)
    per_step: list[dict] = [{"t": 0, "action_xy": None, "reward": None, **t0_rec}]

    latencies_ms: list[float] = []
    steps = 0
    terminated = False
    truncated = False
    error_type: str | None = None
    error_detail: str | None = None
    reward = float("nan")

    while not (terminated or truncated) and error_type is None:
        try:
            acts, latency = _policy_step(policy, pre, post, ptype, obs, ctx)
        except Exception as exc:  # noqa: BLE001 - recorded, never retried silently
            error_type = f"policy_exception:{type(exc).__name__}"
            error_detail = str(exc)[:500]
            break
        latencies_ms.append(latency)
        try:
            action = acts[0].detach().cpu().numpy()
        except Exception as exc:  # noqa: BLE001
            error_type = f"policy_output_unreadable:{type(exc).__name__}"
            error_detail = str(exc)[:500]
            break
        action = np.asarray(action, dtype=np.float64).reshape(-1)
        if action.shape != (2,) or not np.all(np.isfinite(action)):
            error_type = "policy_output_invalid"
            error_detail = f"shape={list(action.shape)} finite={np.all(np.isfinite(action))}"
            break  # never hand a NaN action to the environment

        try:
            obs, reward, terminated, truncated, info = env.step(action)
        except Exception as exc:  # noqa: BLE001
            error_type = f"env_exception:{type(exc).__name__}"
            error_detail = str(exc)[:500]
            break
        terminated = bool(terminated)
        truncated = bool(truncated)
        steps += 1
        per_step.append({"t": steps, "action_xy": [float(action[0]), float(action[1])],
                         "reward": float(reward), **record()})
        if steps >= int(max_steps):
            truncated = True
        elif truncated:
            pass

    end_reason = "terminated" if terminated else ("error" if error_type else "timeout")
    wall_s = time.perf_counter() - wall_start

    last = per_step[-1]
    final_block = np.array(last["block_xy"], dtype=float)
    final_dx = float(final_block[0] - initial_target[0])
    final_dy = float(final_block[1] - initial_target[1])
    final_dxy = float(np.linalg.norm(final_block - initial_target))

    try:
        task_sim_time_s = float(env.data.time)
    except Exception:  # noqa: BLE001 - fake envs in tests may not model sim time
        task_sim_time_s = float("nan")

    row = {
        "protocol_version": int(seeds["protocol_version"]),
        "model_variant": ctx["variant_id"],
        "condition_id": condition["condition_id"],
        "env_seed": int(seeds["env_seed"]),
        "inference_repeat": int(seeds["inference_repeat"]),
        "train_seed_id": seeds["train_seed_id"],
        "key": key,
        "success": bool(terminated and error_type is None),
        "initial_success": bool(truth["initial_success"]),
        "valid_for_primary": not bool(truth["initial_success"]),
        "steps": int(steps),
        "task_sim_time_s": task_sim_time_s,
        "episode_wall_s": float(wall_s),
        "policy_call_count": len(latencies_ms),
        "policy_compute_ms_total": float(np.sum(latencies_ms)) if latencies_ms else 0.0,
        "policy_latency_ms_p50": float(np.percentile(latencies_ms, 50)) if latencies_ms else float("nan"),
        "policy_latency_ms_p95": float(np.percentile(latencies_ms, 95)) if latencies_ms else float("nan"),
        "timeout": bool(end_reason == "timeout"),
        "error_type": error_type or "",
        "end_reason": end_reason,
        "final_dx_m": final_dx,
        "final_dy_m": final_dy,
        "final_dxy_m": final_dxy,
        "final_yaw_error_deg": float(last["yaw_error_deg"]),
        "coverage": float(last["coverage"]),
        "source_run": str(seeds.get("run_id", "")),
        "trace_sha256": "",  # filled after sealing
        "trace_file": trace_final.name,
    }

    arrays = _build_arrays(per_step, steps)
    _validate_arrays(arrays, steps, key)
    trace_sha = _seal_trace(trace_tmp, trace_final, arrays, key, seeds, condition,
                            ctx["variant_id"], runtime_flags, error_detail)
    row["trace_sha256"] = trace_sha

    episode_doc = {
        "key": key,
        "key_sha256": fname,
        "row": row,
        "initial_truth": truth,
        "seeds": {k: (v if isinstance(v, (int, str, float, bool)) else str(v))
                  for k, v in seeds.items()},
        "condition": condition,
        "runtime_flags": runtime_flags,
        "policy_forward_counting": FORWARD_COUNTING_NOTE,
        "error_detail": error_detail,
        "sealed_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    episode_tmp = episodes_dir / f"{fname}.json.tmp"
    episode_tmp.write_text(json.dumps(episode_doc, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    os.replace(episode_tmp, episode_final)

    if row["trace_sha256"] != trace_sha:  # pragma: no cover - defensive
        raise RuntimeError("trace hash changed after sealing")
    return row


def _build_arrays(per_step: list[dict], steps: int) -> dict:
    def col(name: str, dtype=np.float64) -> list:
        return [s[name] for s in per_step]

    return {
        "t": np.array(col("t"), dtype=np.int64),
        "block_xy": np.array(col("block_xy"), dtype=np.float64),
        "block_yaw": np.array(col("block_yaw_rad"), dtype=np.float64),
        "target_xy": np.array(col("target_xy"), dtype=np.float64),
        "target_yaw": np.array(col("target_yaw_rad"), dtype=np.float64),
        "ee_xy": np.array(col("ee_xy"), dtype=np.float64),
        "action_xy": np.array([s["action_xy"] if s["action_xy"] is not None else [np.nan, np.nan]
                               for s in per_step[1:]], dtype=np.float64).reshape(-1, 2),
        "joint_state": np.array(col("joint_state"), dtype=np.float64),
        "dxy": np.array(col("dxy_m"), dtype=np.float64),
        "yaw_error_deg": np.array(col("yaw_error_deg"), dtype=np.float64),
        "coverage": np.array(col("coverage"), dtype=np.float64),
        "reward": np.array([np.nan] + [s["reward"] for s in per_step[1:]], dtype=np.float64),
    }


def _validate_arrays(arrays: dict, steps: int, key: str) -> None:
    """Pre-seal validation: t0 included, lengths consistent, finiteness
    (coverage may be NaN when the helper cannot measure)."""
    n = steps + 1
    for name in ("t", "block_xy", "block_yaw", "target_xy", "target_yaw",
                 "ee_xy", "joint_state", "dxy", "yaw_error_deg", "coverage"):
        if len(arrays[name]) != n:
            raise ValueError(
                f"trace validation failed for {key}: array {name} has length "
                f"{len(arrays[name])}, expected {n}")
    if len(arrays["action_xy"]) != steps:
        raise ValueError(
            f"trace validation failed for {key}: action_xy has length "
            f"{len(arrays['action_xy'])}, expected {steps}")
    for name in ("block_xy", "block_yaw", "target_xy", "target_yaw", "ee_xy",
                 "joint_state", "dxy", "yaw_error_deg"):
        if not np.all(np.isfinite(arrays[name])):
            raise ValueError(f"trace validation failed for {key}: non-finite values in {name}")


def _seal_trace(trace_tmp: Path, trace_final: Path, arrays: dict, key: str, seeds: dict,
                condition: dict, model_variant: str, runtime_flags: dict,
                error_detail: str | None) -> str:
    # Write through a file object: np.savez appended '.npz' to the '.tmp'
    # suffix path otherwise, which would break the atomic-seal contract.
    with open(trace_tmp, "wb") as f:
        np.savez(
            f,
            key=np.array(key),
            model_variant=np.array(model_variant),
            env_seed=np.int64(seeds["env_seed"]),
            inference_repeat=np.int64(seeds["inference_repeat"]),
            condition_id=np.array(condition["condition_id"]),
            condition_kind=np.array(condition["kind"]),
            runtime_deterministic=np.array(json.dumps(runtime_flags)),
            error_detail=np.array(error_detail or ""),
            **arrays,
        )
    sha = hashlib.sha256(trace_tmp.read_bytes()).hexdigest()
    os.replace(trace_tmp, trace_final)  # atomic seal; never overwrites (checked earlier)
    return sha
