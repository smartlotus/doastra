"""T05 nano chain: the full pipeline on 2 env seeds x 3 models x 3 steps x
home = 6 episodes, through real load -> condition -> record -> verify ->
analyze, plus budget/disk estimation for T06/T07.

Nano is an infrastructure proof, NOT a performance estimate and NOT a precise
cost model (3-step episodes cannot see the cost of 1000-step timeout episodes;
that is stated in every projection).

Fault injection for the resume contract is exercised through the injectable
``deps`` seams in tests — real runs are never interrupted on purpose.
"""

from __future__ import annotations

import gc
import json
import secrets
import sys
import time
from pathlib import Path

import numpy as np

from spatial import campaign
from spatial import evaluate as _evaluate
from spatial.conditions import build_conditions
from spatial.contracts import inference_seed, resolve_model_variants, sha256_file
from spatial.isolation import NEW_ROOT, assert_runtime_isolated, resolve_output
from spatial.policy_adapter import verify_xml_fingerprint
from spatial.verify import verify_run


def new_run_id() -> str:
    """UTC timestamp + 8-hex random suffix (plan 3.1)."""
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(4)


def _git_info() -> dict:
    try:
        from spatial.inventory import git_status
        return git_status()
    except Exception:  # noqa: BLE001 - manifest must record, not crash
        return {"available": None}


def _dir_size_bytes(path: Path) -> int:
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            total += p.stat().st_size
    return total


def _project_costs(timing: dict, nano_steps: int) -> dict:
    """Rough T06/T07 cost projection from nano timings, with honest caveats."""
    per_model = {}
    for vid, t in timing.items():
        if t["episodes"] <= 0:
            continue
        mean_s = t["total_wall_s"] / t["episodes"]
        scale = 1000.0 / float(nano_steps)
        per_model[vid] = {
            "nano_episodes": t["episodes"],
            "nano_mean_wall_s_per_episode": round(mean_s, 3),
            "policy_ms_per_call_mean": round(t.get("policy_ms_per_call_mean", float("nan")), 2),
            "est_1000step_episode_s": round(mean_s * scale, 1),
        }
        t06 = per_model[vid]["est_1000step_episode_s"] * 180
        t07 = per_model[vid]["est_1000step_episode_s"] * 520  # A2+diffusion share of 1040
        per_model[vid]["est_T06_180ep_hours"] = round(t06 / 3600, 2)
        per_model[vid]["est_T07_520ep_hours"] = round(t07 / 3600, 2)
    return {
        "per_model": per_model,
        "caveats": [
            "nano episodes run 3 steps; projections scale linearly to 1000 steps and ignore "
            "fixed per-episode overhead, so they are rough bounds, not estimates of record",
            "episodes that never succeed run the FULL 1000 steps (timeout): failure-heavy "
            "conditions cost more than these projections suggest",
            "queue-mode models (A0 and diffusion, n_action_steps=6) fill their queue with ONE "
            "forward per episode at nano scale (3 steps < 6), so linear scaling OVERSTATES "
            "their 1000-step cost by up to ~6x on the forward side; A2 (forward every step) "
            "scales most faithfully",
            "observed nano call pattern, 3-step episodes: A0 p95 ~18ms (forward) then ~2ms "
            "pops; A2 every call ~20ms; diffusion first call ~1.6s (denoising chain) then "
            "~2ms pops; the diffusion steady-state denoise cost dominates its 1000-step cost",
            "nano cannot serve as a precise cost estimate; T06's own first episodes refine it",
        ],
    }


DEFAULT_DEPS = None  # built lazily: real loaders


def _default_deps() -> dict:
    from spatial import env_adapter
    from spatial import policy_adapter

    return {
        "load_variant": policy_adapter.load_policy_variant,
        "make_env": env_adapter.make_env,
        "warmup": policy_adapter.warmup_policy,
        "run_episode": _evaluate.run_episode,
    }


def run_nano(spec_path: str, resume_from: str | None = None, deps: dict | None = None) -> dict:
    """Run the 6-episode nano chain end to end. Returns a result dict whose
    ``exit_code`` follows the campaign contract (0/2/3/4)."""
    assert_runtime_isolated()
    deps = deps or _default_deps()
    started_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    t_start = time.perf_counter()

    spec = campaign.load_frozen_spec(spec_path)
    spec_sha = sha256_file(spec_path)
    campaign_id = spec["campaign_id"]
    plan = campaign.plan_from_spec(spec)

    preflight = campaign.gpu_preflight()
    if preflight.get("busy"):
        return {"exit_code": 3, "verdict": "NOT_STARTED",
                "reason": "GPU busy; launch refused (no preemption)", "preflight": preflight}

    runs_root = resolve_output(NEW_ROOT / "runs" / campaign_id)
    run_id = new_run_id()
    run_dir = runs_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    expected_keys = list(plan["expected_keys"])
    episodes_plan = list(plan["episodes"])
    resumed_keys: dict[str, str] = {}
    resume_note = None
    if resume_from is not None:
        orig_dir = runs_root / resume_from
        orig_manifest = json.loads((orig_dir / "manifest.json").read_text(encoding="utf-8"))
        sealed = {}
        for f in sorted((orig_dir / "episodes").glob("*.json")):
            doc = json.loads(f.read_text(encoding="utf-8"))
            sealed[doc["key"]] = doc["row"].get("trace_sha256", "")
        resumed_keys = {k: sealed[k] for k in plan["expected_keys"] if k in sealed}
        missing = [k for k in plan["expected_keys"] if k not in sealed]
        if not missing:
            return {"exit_code": 0, "verdict": "PASS", "run_id": run_id,
                    "reason": f"resume-from {resume_from}: nothing missing, no new run needed"}
        expected_keys = missing
        episodes_plan = [e for e in plan["episodes"] if e["key"] in set(missing)]
        resume_note = (f"attempt run: reuses {len(resumed_keys)} sealed episodes from "
                       f"{resume_from} by explicit key+hash reference; executes only the "
                       f"{len(missing)} missing keys; duplicate keys across attempts are "
                       f"forbidden and checked")

    # --- freeze manifest + conditions (write-once) -----------------------------
    conditions = build_conditions(spec)
    conditions_path = run_dir / "conditions.json"
    conditions_path.write_text(
        json.dumps({"schema_version": 1, "conditions": conditions},
                   ensure_ascii=False, indent=1), encoding="utf-8")

    variants = resolve_model_variants(spec, check_fingerprints=True)
    device = spec.get("environment", {}).get("device", "auto")
    import torch  # noqa: PLC0415 - after isolation check

    manifest = {
        "schema_version": 1,
        "run_id": run_id,
        "campaign_id": campaign_id,
        "stage_id": spec["stage_id"],
        "created_at_utc": started_utc,
        "resume_from_run": resume_from,
        "resume_note": resume_note,
        "resumed_sealed_keys": resumed_keys,
        "spec_path": str(Path(spec_path).absolute()),
        "spec_sha256": spec_sha,
        "protocol_version": spec["protocol_version"],
        "expected_keys": expected_keys,
        "expected_key_count": len(expected_keys),
        "models": [variants[vid] for vid in spec["model_specs"]],
        "conditions_sha256": sha256_file(conditions_path),
        "seeds": spec["seeds"],
        "max_steps": spec["max_steps"],
        "budget_hours": spec["budget_hours"],
        "environment": {
            "xml_path": spec["environment"]["xml_path"],
            "xml_sha256": spec["environment"].get("xml_sha256"),
            "dataset_path": spec["environment"]["dataset_path"],
            "device_requested": device,
        },
        "code": {"spatial_version": _spatial_version(), "git": _git_info()},
        "python": sys.version,
        "torch": torch.__version__,
        "plan_fingerprint": sha256_str(json.dumps(expected_keys)),
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                           encoding="utf-8")

    lock = campaign.CampaignLock(campaign_id)
    lock.acquire()
    heartbeat = campaign.Heartbeat(run_dir, total_episodes=len(expected_keys))
    heartbeat.start()

    terminal: dict = {}
    exit_code = 0
    timing: dict[str, dict] = {vid: {"episodes": 0, "total_wall_s": 0.0,
                                     "policy_ms_sum": 0.0, "policy_calls": 0}
                               for vid in spec["model_specs"]}
    rows: list[dict] = []
    fault: str | None = None

    env = None
    try:
        xml_fp = spec["environment"].get("xml_sha256")
        if xml_fp:
            verify_xml_fingerprint(spec["environment"]["xml_path"], xml_fp)
        env = deps["make_env"](spec["environment"]["xml_path"], int(spec["max_steps"]))

        budget_s = float(spec["budget_hours"]) * 3600.0
        slowest_s = 0.0

        for vid in spec["model_specs"]:
            model_spec = variants[vid]
            bundle = deps["load_variant"](model_spec,
                                          spec["environment"]["dataset_path"], device)
            try:
                deps["warmup"](bundle)
                for ep in [e for e in episodes_plan if e["model_variant"] == vid]:
                    elapsed = time.perf_counter() - t_start
                    if elapsed + 1.5 * slowest_s > budget_s:
                        fault = "budget_margin_exhausted"
                        break
                    ep_t0 = time.perf_counter()
                    seeds = {
                        "protocol_version": spec["protocol_version"],
                        "env_seed": ep["env_seed"],
                        "inference_repeat": ep["inference_repeat"],
                        "inference_seed": ep["inference_seed"],
                        "train_seed_id": spec["seeds"]["train_seed_id"],
                        "run_id": run_id,
                    }
                    row = deps["run_episode"](env, bundle, ep["condition"], seeds,
                                              int(spec["max_steps"]),
                                              run_dir / "traces")
                    wall = time.perf_counter() - ep_t0
                    slowest_s = max(slowest_s, wall)
                    slot = timing[vid]
                    slot["episodes"] += 1
                    slot["total_wall_s"] += wall
                    slot["policy_ms_sum"] += row.get("policy_compute_ms_total", 0.0)
                    slot["policy_calls"] += row.get("policy_call_count", 0)
                    rows.append(row)
                    heartbeat.advance(row["key"])
                if fault:
                    break
            finally:
                # unload the model before the next variant (serial GPU discipline)
                del bundle
                gc.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
    except Exception as exc:  # noqa: BLE001 - recorded into terminal; never silent
        fault = f"runtime_fault:{type(exc).__name__}: {exc}"
        exit_code = 4
    finally:
        if env is not None:
            try:
                env.close()
            except Exception:  # noqa: BLE001
                pass
        heartbeat.stop()
        lock.release()

    for vid, slot in timing.items():
        slot["policy_ms_per_call_mean"] = (slot["policy_ms_sum"] / slot["policy_calls"]
                                           if slot["policy_calls"] else float("nan"))

    # --- verify + analyze -------------------------------------------------------
    gate = verify_run(str(run_dir))
    analysis = None
    try:
        from spatial.analyze import analyze_run
        analysis = analyze_run(str(run_dir), str(run_dir / "analysis"))
    except Exception as exc:  # noqa: BLE001 - keep the run terminal even if analysis fails
        fault = fault or f"analysis_fault:{type(exc).__name__}: {exc}"

    if fault and exit_code == 0:
        exit_code = 3 if fault == "budget_margin_exhausted" else 4
    verdict = gate["verdict"]
    if fault and verdict == "PASS":
        verdict = "NOT_COMPLETED"  # a fault with a complete gate cannot happen; defensive

    disk = _dir_size_bytes(run_dir)
    terminal = {
        "schema_version": 1,
        "run_id": run_id,
        "campaign_id": campaign_id,
        "stage_id": spec["stage_id"],
        "started_at_utc": started_utc,
        "ended_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "wall_s": round(time.perf_counter() - t_start, 3),
        "episodes_sealed": len(rows),
        "episodes_expected": len(expected_keys),
        "gate_verdict": gate["verdict"],
        "verdict": verdict,
        "fault": fault,
        "exit_code": exit_code if not fault else (exit_code or 4),
        "timing_by_model": timing,
        "budget": {"hours": spec["budget_hours"],
                   "used_s": round(time.perf_counter() - t_start, 3)},
        "disk_usage_bytes": disk,
        "preflight": preflight,
        "projection_T06_T07": _project_costs(timing, int(spec["max_steps"])),
        "analysis": analysis,
        "write_once_note": "terminal.json is written exactly once per attempt run",
    }
    terminal_path = run_dir / "terminal.json"
    if terminal_path.exists():
        raise FileExistsError(f"terminal.json already sealed in {run_dir}")
    terminal_path.write_text(json.dumps(terminal, ensure_ascii=False, indent=1, default=str),
                             encoding="utf-8")

    campaign.record_run_state(campaign_id, run_id, spec["stage_id"], verdict,
                              str(run_dir), extra={"exit_code": terminal["exit_code"]})

    return {"exit_code": terminal["exit_code"], "verdict": verdict, "run_id": run_id,
            "run_dir": str(run_dir), "gate_verdict": gate["verdict"],
            "episodes_sealed": len(rows), "episodes_expected": len(expected_keys),
            "timing": timing, "projection": terminal["projection_T06_T07"],
            "fault": fault}


def _spatial_version() -> str:
    from spatial import __version__
    return __version__


def sha256_str(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="spatial.nano", description=__doc__)
    parser.add_argument("--spec", required=True, help="absolute path to the frozen spec JSON")
    parser.add_argument("--resume-from", default=None,
                        help="original run_id whose sealed episodes are reused")
    args = parser.parse_args(argv)
    try:
        result = run_nano(args.spec, resume_from=args.resume_from)
    except (ValueError, FileNotFoundError) as exc:
        print(f"[spatial.nano] contract error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"[spatial.nano] runtime fault: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 4
    print(json.dumps({k: v for k, v in result.items() if k != "gate"}, ensure_ascii=False,
                     indent=1, default=str))
    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
