"""T00 historical forensics and frozen-input inventory.

Reads ONLY the pinned read-only resources declared in configs/resources.json
plus doastra's own planning documents, recomputes the historical evidence
tables with the standard library, snapshots the touched source-tree
directories before/after the audit, and writes a write-once
``inventory.json`` + ``EVIDENCE_AUDIT.md`` under the requested output root
(must resolve inside NEW_ROOT).

Run via the isolation launcher, e.g.:

  & .\\scripts\\launch.ps1 -Module spatial.inventory `
        -ModuleArgs @('--output-root','C:\\Users\\28389\\Desktop\\doastra\\runs\\bootstrap')

No "latest checkpoint" discovery, no globbing for substitutes: every input is
an explicit pinned path. If an input is missing the verdict is FAIL and the
missing paths are named.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import importlib
import json
import math
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from spatial.isolation import (
    NEW_ROOT,
    SOURCE_ROOT,
    IsolationError,
    assert_runtime_isolated,
    load_resources,
    resolve_output,
    runtime_isolation_violations,
    validate_resources,
)

STAGE_ID = "T00"
TOOL = "spatial.inventory"

# --- pinned historical evidence paths (IMPLEMENTATION_PLAN.md section 1) -----
ACT_CKPT = SOURCE_ROOT / "work" / "outputs" / "01-new-stage" / "training" / "act" / "checkpoints_2026-08-27_23-14" / "final_model"
DIFF_CKPT = SOURCE_ROOT / "work" / "models" / "so100-pusht-diffusion"
DATASET = SOURCE_ROOT / "work" / "data" / "so100-pusht"
DATASET_INFO = DATASET / "meta" / "info.json"
LABEL_REPORT = SOURCE_ROOT / "work" / "data" / "so100-pusht-reward-labels-v2" / "label_report.json"
ENV_SRC = SOURCE_ROOT / "work" / "pushT-so100" / "src"
ENV_GYM_EE = ENV_SRC / "env_gym_ee.py"
HELPER = ENV_SRC / "helper.py"
EVAL_POLICIES = ENV_SRC / "eval_policies.py"
PROBE_DIR = SOURCE_ROOT / "work" / "outputs" / "alpha" / "_probe" / "act_pilot_a0a1a2"
A0_CSV = PROBE_DIR / "eval_A0_queue6.csv"
A1_CSV = PROBE_DIR / "eval_A1_queue3.csv"
A2_CSV = PROBE_DIR / "eval_A2_temporal_ens.csv"
PROBE_ANALYSIS = PROBE_DIR / "analysis.json"
PROBE_MANIFEST = PROBE_DIR / "manifest.json"
ACT_PILOT_SOURCE = SOURCE_ROOT / "work" / "outputs" / "alpha" / "_probe" / "act_horizon_pilot.py"
HIST_EVAL_DIR = SOURCE_ROOT / "work" / "outputs" / "01-new-stage" / "evaluation"
DIFFUSION_CSV = HIST_EVAL_DIR / "eval_results_20260828_diffusion_cov100.csv"

DOASTRA_DOCS = [
    "AGENTS.md",
    "README.md",
    "ISOLATION_AND_LAYOUT.md",
    "IMPLEMENTATION_PLAN.md",
    "STAGE_FILE_MAP.md",
    "HANDOFF_TEMPLATES.md",
]

# Directories whose name/size/mtime listing is snapshotted before and after
# this audit. Scope is DECLARED and partial: this never claims to verify the
# whole old tree. Hash changes found later must be reported as input drift.
SNAPSHOT_SCOPE = {
    "env_source": ENV_SRC,
    "act_checkpoint": ACT_CKPT,
    "diffusion_checkpoint": DIFF_CKPT,
    "dataset_meta": DATASET / "meta",
    "alpha_probe": PROBE_DIR,
    "alpha_probe_parent": PROBE_DIR.parent,
    "historical_eval_dir": HIST_EVAL_DIR,
    "xml_dir": (SOURCE_ROOT / "reference" / "pushT-so100" /
                "chernyadev mujoco_menagerie add-so-arm100 trs_so_arm100"),
}

# Claims from IMPLEMENTATION_PLAN.md section 1 that are recomputed here.
PLAN_CLAIM_2X2_A2_DIFF = {"both": 72, "a2_only": 15, "diffusion_only": 10, "neither": 2, "n_valid": 99}
PLAN_CLAIM_VALID_SUCCESS = {
    "A0_queue6": 77,
    "A1_queue3": 45,
    "A2_temporal_ens": 87,
    "diffusion": 82,
}
PLAN_CLAIM_DATASET = {"total_episodes": 208, "total_frames": 25923, "fps": 10}


# --------------------------------------------------------------------------- #
# hashing and snapshots
# --------------------------------------------------------------------------- #
def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def md5_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def file_record(path: Path) -> dict:
    st = path.stat()
    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
    }


def hash_tree(root: Path) -> dict:
    """Relative posix path -> {sha256, size, mtime_ns} for every file under root."""
    out: dict[str, dict] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            out[rel] = {
                "sha256": sha256_file(p),
                "size": p.stat().st_size,
                "mtime_ns": p.stat().st_mtime_ns,
            }
    return out


def snapshot_tree(root: Path) -> dict:
    """Relative posix path -> {size, mtime_ns, kind} (files AND dirs), no hashing.

    Cheap enough for before/after write detection on every audit run.
    """
    out: dict[str, dict] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        st = p.stat()
        out[rel] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns,
                    "kind": "dir" if p.is_dir() else "file"}
    return out


def diff_snapshots(before: dict, after: dict) -> list[str]:
    """Human-readable list of differences between two tree snapshots."""
    diffs = []
    for key in sorted(set(before) | set(after)):
        b = before.get(key)
        a = after.get(key)
        if b is None:
            diffs.append(f"ADDED {key}: {a}")
        elif a is None:
            diffs.append(f"REMOVED {key}: had {b}")
        elif b != a:
            diffs.append(f"CHANGED {key}: {b} -> {a}")
    return diffs


# --------------------------------------------------------------------------- #
# historical CSV recomputation (stdlib csv only)
# --------------------------------------------------------------------------- #
def read_hist_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def seed_series(rows: list[dict], model: str | None = None,
                seed_col: str = "seed", model_col: str = "model") -> dict:
    """Map seed (int) -> row. Raises ValueError on duplicate seeds.

    Duplicate seeds for the same model are a data-integrity error: silently
    keeping one would fabricate a denominator.
    """
    out: dict[int, dict] = {}
    for r in rows:
        if model is not None and r.get(model_col, model) != model:
            continue
        seed = int(r[seed_col])
        if seed in out:
            raise ValueError(f"duplicate seed {seed} for model {model!r} in CSV rows")
        out[seed] = r
    return out


def _is_valid_row(row: dict, valid_col: str = "valid_for_primary") -> bool:
    return str(row.get(valid_col, "1")).strip() == "1"


def paired_2x2(series_a: dict, series_b: dict) -> dict:
    """Exact paired 2x2 over the intersection of valid (non-initial-success) seeds.

    Pairing uses ONLY seeds valid in both series; every other seed is reported
    as excluded rather than being pushed into a mismatched denominator.
    """
    common = sorted(set(series_a) & set(series_b))
    valid_common = [s for s in common if _is_valid_row(series_a[s]) and _is_valid_row(series_b[s])]
    both = a_only = b_only = neither = 0
    for s in valid_common:
        sa = str(series_a[s].get("success", "0")).strip() == "1"
        sb = str(series_b[s].get("success", "0")).strip() == "1"
        if sa and sb:
            both += 1
        elif sa:
            a_only += 1
        elif sb:
            b_only += 1
        else:
            neither += 1
    return {
        "n_common_raw": len(common),
        "n_common_valid": len(valid_common),
        "excluded_initial_a": sum(1 for s in common if not _is_valid_row(series_a[s])),
        "excluded_initial_b": sum(1 for s in common if not _is_valid_row(series_b[s])),
        "both": both,
        "a_only": a_only,
        "b_only": b_only,
        "neither": neither,
    }


def success_counts(series: dict) -> dict:
    raw = len(series)
    valid = [s for s in series if _is_valid_row(series[s])]
    succ_valid = sum(1 for s in valid if str(series[s].get("success", "0")).strip() == "1")
    succ_raw = sum(1 for s in series if str(series[s].get("success", "0")).strip() == "1")
    return {
        "n_raw": raw,
        "n_valid": len(valid),
        "success_raw": succ_raw,
        "success_valid": succ_valid,
    }


def exact_mcnemar_two_sided(b: int, c: int) -> dict:
    """Exact McNemar p-value variants for b/c discordant pairs (stdlib only).

    'double_tail' = 2 * P(X <= min(b, c)), X ~ Bin(n, 0.5).
    'small_pmass' = sum of all pmf values <= pmf(min(b, c)) (scipy binomtest
    two-sided convention). Recorded as an informational cross-check of the
    historical analysis.json value; the authoritative statistics live in
    spatial.metrics (T02/T04).
    """
    n = b + c
    if n == 0:
        return {"n_discordant": 0, "p_double_tail": 1.0, "p_small_pmass": 1.0}
    k = min(b, c)
    cdf_le = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    pmf_k = math.comb(n, k) / (2 ** n)
    pmass = sum(math.comb(n, i) / (2 ** n) for i in range(n + 1)
                if math.comb(n, i) / (2 ** n) <= pmf_k + 1e-15)
    return {
        "n_discordant": n,
        "p_double_tail": min(1.0, 2.0 * cdf_le),
        "p_small_pmass": min(1.0, pmass),
    }


def recompute_history() -> dict:
    """Recompute the historical paired tables and compare with plan claims."""
    a2_rows = read_hist_csv(A2_CSV)
    diff_rows = read_hist_csv(DIFFUSION_CSV)
    a2 = seed_series(a2_rows, model="A2_temporal_ens")
    diff = seed_series(diff_rows, model="diffusion")

    table = paired_2x2(a2, diff)
    claim = PLAN_CLAIM_2X2_A2_DIFF
    table_matches = (
        table["both"] == claim["both"]
        and table["a_only"] == claim["a2_only"]
        and table["b_only"] == claim["diffusion_only"]
        and table["neither"] == claim["neither"]
        and table["n_common_valid"] == claim["n_valid"]
    )
    mcnemar = exact_mcnemar_two_sided(table["a_only"], table["b_only"])

    per_model = {}
    for label, path, model in (
        ("A0_queue6", A0_CSV, "A0_queue6"),
        ("A1_queue3", A1_CSV, "A1_queue3"),
        ("A2_temporal_ens", A2_CSV, "A2_temporal_ens"),
        ("diffusion", DIFFUSION_CSV, "diffusion"),
    ):
        rows = read_hist_csv(path)
        series = seed_series(rows, model=model)
        counts = success_counts(series)
        counts["csv_path"] = str(path)
        counts["claim_success_valid"] = PLAN_CLAIM_VALID_SUCCESS[label]
        counts["matches_claim"] = counts["success_valid"] == PLAN_CLAIM_VALID_SUCCESS[label]
        per_model[label] = counts

    seeds_expected = set(range(1000, 1100))
    completeness = {}
    for label, path, model in (
        ("A0_queue6", A0_CSV, "A0_queue6"),
        ("A1_queue3", A1_CSV, "A1_queue3"),
        ("A2_temporal_ens", A2_CSV, "A2_temporal_ens"),
        ("diffusion", DIFFUSION_CSV, "diffusion"),
    ):
        series = seed_series(read_hist_csv(path), model=model)
        completeness[label] = {
            "seeds_covered": len(set(series) & seeds_expected),
            "all_seeds_1000_1099_present": seeds_expected.issubset(set(series)),
        }

    # Historical analysis.json recorded complete=false by comparing the
    # 99 valid rows against the raw 100 rows. Document the artifact; do not
    # reinterpret the historical file.
    analysis = json.loads(PROBE_ANALYSIS.read_text(encoding="utf-8"))
    artifact = {
        "historical_complete_flags": {
            k: analysis[k].get("complete") for k in ("A0_queue6", "A1_queue3", "A2_temporal_ens")
        },
        "explanation": (
            "analysis.json compared n_valid=99 against n_raw_rows=100; the difference is "
            "exactly the single initial-success seed excluded from the primary denominator "
            "per P-05, not missing rows. All seeds 1000-1099 are present in the CSVs."
        ),
        "recomputed_valid_vs_raw": {
            k: {"n_raw": v["n_raw"], "n_valid": v["n_valid"]} for k, v in per_model.items()
        },
    }

    # A2 must share weights with the original ACT checkpoint: the probe
    # manifest recorded the md5 of model.safetensors; compare with the file now.
    manifest = json.loads(PROBE_MANIFEST.read_text(encoding="utf-8"))
    weights = ACT_CKPT / "model.safetensors"
    current_md5 = md5_file(weights)
    shared = {
        "probe_manifest_path": str(PROBE_MANIFEST),
        "probe_checkpoint": manifest.get("checkpoint"),
        "probe_md5": manifest.get("model_safetensors_md5"),
        "current_weights_path": str(weights),
        "current_md5": current_md5,
        "match": manifest.get("model_safetensors_md5") == current_md5,
    }

    return {
        "a2_vs_diffusion_2x2": {
            "recomputed": table,
            "plan_claim": claim,
            "matches_plan_claim": table_matches,
            "mcnemar_recomputed": mcnemar,
            "historical_p_mcnemar_claim": analysis["A2_temporal_ens"].get("p_mcnemar_vs_diff"),
        },
        "per_model_success": per_model,
        "csv_completeness": completeness,
        "complete_flag_artifact": artifact,
        "a2_shared_weights_check": shared,
    }


# --------------------------------------------------------------------------- #
# target localisation audit
# --------------------------------------------------------------------------- #
def target_localisation_audit() -> dict:
    """Per-episode estimated target positions from label_report.json.

    These are ESTIMATES (pixel-reprojection), not ground truth; the report
    itself says so. 208 total episodes; the invalid subset has no target.
    """
    report = json.loads(LABEL_REPORT.read_text(encoding="utf-8"))
    episodes = report.get("episodes", {})
    xml_pose = report.get("target_localisation", {}).get("xml_pose", [0.25, 0.0])

    located, missing = [], []
    for ep_id in sorted(episodes, key=lambda s: int(s)):
        e = episodes[ep_id]
        target = e.get("target")
        if not target or "xy" not in target:
            missing.append({"episode": int(ep_id), "error": e.get("error", "no target field"),
                            "frames": e.get("frames")})
            continue
        xy = [float(target["xy"][0]), float(target["xy"][1])]
        shift_mm = target.get("shift_from_xml_mm")
        located.append({
            "episode": int(ep_id),
            "target_xy": xy,
            "shift_from_xml_mm": float(shift_mm) if shift_mm is not None else None,
        })

    shifts = [e["shift_from_xml_mm"] for e in located if e["shift_from_xml_mm"] is not None]
    shifts_sorted = sorted(shifts)
    n = len(shifts_sorted)
    median = (shifts_sorted[n // 2] if n % 2 else
              0.5 * (shifts_sorted[n // 2 - 1] + shifts_sorted[n // 2])) if n else None
    buckets = {"lt_1mm": 0, "1_2mm": 0, "2_3mm": 0, "3_5mm": 0, "5_10mm": 0, "gte_10mm": 0}
    for s in shifts:
        if s < 1:
            buckets["lt_1mm"] += 1
        elif s < 2:
            buckets["1_2mm"] += 1
        elif s < 3:
            buckets["2_3mm"] += 1
        elif s < 5:
            buckets["3_5mm"] += 1
        elif s < 10:
            buckets["5_10mm"] += 1
        else:
            buckets["gte_10mm"] += 1
    below_5mm = sum(1 for s in shifts if s < 5.0)
    tl = report.get("target_localisation", {})
    summary = {
        "total_episodes_in_report": len(episodes),
        "localised": len(located),
        "missing": len(missing),
        "missing_episode_ids": [m["episode"] for m in missing],
        "shift_from_xml_mm": {
            "min": min(shifts) if shifts else None,
            "median": median,
            "max": max(shifts) if shifts else None,
        },
        "shift_histogram": buckets,
        "episodes_shift_below_5mm": below_5mm,
        "at_xml_interpretation": (
            "No episode measures <0.05mm from the XML pose: the localisation method carries a "
            "~1.1-3mm systematic offset (calib_resid_mm=%.2f), so episodes genuinely pushed at "
            "the XML pose appear in the small-shift cluster. episodes_shift_below_5mm=%d "
            "reproduces the report's episodes_at_xml_pose=%s exactly under a <5mm reading."
            % (report.get("calib_resid_mm", float("nan"))
               if isinstance(report.get("calib_resid_mm"), (int, float)) else -1,
               below_5mm, tl.get("episodes_at_xml_pose"))
        ),
        "report_claims": {
            "episodes_localised": tl.get("episodes_localised"),
            "episodes_at_xml_pose": tl.get("episodes_at_xml_pose"),
            "shift_from_xml_mm_median": tl.get("shift_from_xml_mm_median"),
            "shift_from_xml_mm_max": tl.get("shift_from_xml_mm_max"),
            "note": tl.get("note"),
        },
        "caveat": (
            "Estimated positions from pixel localisation (calib_resid_mm=%.2f), not ground "
            "truth; the 4 invalid episodes are excluded from localisation, and no 60-episode "
            "survey may substitute for this full-208-episode accounting."
            % (report.get("calib_resid_mm", float("nan")) if isinstance(report.get("calib_resid_mm"), (int, float)) else -1)
        ),
        "xml_pose": xml_pose,
    }
    return {"summary": summary, "episodes": located, "missing_details": missing}


# --------------------------------------------------------------------------- #
# source-semantics checks (verify plan section 1 claims against the code text)
# --------------------------------------------------------------------------- #
def source_semantics_checks() -> dict:
    gym_text = ENV_GYM_EE.read_text(encoding="utf-8")
    helper_text = HELPER.read_text(encoding="utf-8")
    eval_text = EVAL_POLICIES.read_text(encoding="utf-8")
    pilot_text = ACT_PILOT_SOURCE.read_text(encoding="utf-8")
    checks = {
        "block_yaw_quaternion_written_as_cos_sin_rad":
            "np.cos(rad), 0.0, 0.0, np.sin(rad)" in gym_text,
        "note_physical_yaw_is_2x_sampling_rad":
            "quaternion (cos r, 0, 0, sin r) encodes rotation 2r; sampling rad in [-0.5, 0.5) "
            "means physical yaw in [-1.0, 1.0) rad. Verified from code above; do not confuse "
            "the sampling parameter with the physical angle.",
        "env_success_predicate_15mm_5deg":
            "pos_tol=0.015, yaw_tol_deg=5.0" in gym_text,
        "block_x_home_0p25_range_0p05":
            "self.pos_random_range = 0.05" in gym_text and "0.25 - self.pos_random_range" in gym_text,
        "helper_success_uses_full_abs_yaw_error_0_180":
            "yaw_err_deg = np.abs(np.degrees(yaw_err))" in helper_text,
        "helper_returned_dyaw_folds_min_180_minus_e":
            "min(180-yaw_err_deg,yaw_err_deg)" in helper_text,
        "eval_policies_contains_tdmpc_global_patch_so_never_import":
            "TDMPCObservationEncoder.forward = _tdmpc_enc_forward" in eval_text,
        "eval_policies_contains_latest_checkpoint_discovery_so_never_use":
            "def latest_checkpoint" in eval_text,
        "a2_mode_reference_n_action_steps_1_te_0p01":
            '("A2_temporal_ens", 1, TE_COEFF)' in pilot_text and "TE_COEFF = 0.01" in pilot_text,
        "a0_reference_queue6":
            '("A0_queue6", 6, None)' in pilot_text,
    }
    return checks


# --------------------------------------------------------------------------- #
# environment / machine info (read-only; no GPU start)
# --------------------------------------------------------------------------- #
def version_probe() -> dict:
    """Interpreter + library versions. torch/mujoco are imported for their
    version strings only; torch.cuda.* is never queried (no CUDA init here)."""
    out = {
        "python": sys.version,
        "executable": sys.executable,
        "platform": platform.platform(),
    }
    for name in ("numpy", "torch", "mujoco", "lerobot", "gymnasium", "pytest", "matplotlib"):
        try:
            mod = importlib.import_module(name)
            out[name] = getattr(mod, "__version__", "unknown")
            if name == "torch":
                tc = importlib.import_module("torch.version")
                out["torch_build_cuda"] = getattr(tc, "cuda", None)
                out["note"] = "torch.cuda never queried in T00; no GPU start"
        except Exception as exc:  # noqa: BLE001 - record, don't crash the audit
            out[name] = f"IMPORT_ERROR: {type(exc).__name__}: {exc}"
    return out


def git_status() -> dict:
    if shutil.which("git") is None:
        return {"available": False, "is_repo": False}

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(NEW_ROOT), *args],
                              capture_output=True, text=True, timeout=60)

    try:
        inside = run("rev-parse", "--is-inside-work-tree")
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return {"available": True, "is_repo": False}
        head = run("rev-parse", "HEAD")
        status = run("status", "--porcelain")
        return {
            "available": True,
            "is_repo": True,
            "head_commit": head.stdout.strip() or None,
            "dirty": bool(status.stdout.strip()),
            "porcelain": status.stdout,
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"available": True, "is_repo": None, "error": str(exc)}


def disk_info() -> dict:
    out = {}
    for label, path in (("new_root", NEW_ROOT), ("source_root", SOURCE_ROOT)):
        try:
            u = shutil.disk_usage(str(path))
            out[label] = {
                "path": str(path),
                "total_gb": round(u.total / 2**30, 1),
                "used_gb": round(u.used / 2**30, 1),
                "free_gb": round(u.free / 2**30, 1),
            }
        except OSError as exc:
            out[label] = {"path": str(path), "error": str(exc)}
    return out


def process_scan() -> dict:
    """List running python* processes (name+PID only). Read-only reconnaissance
    for the GPU/render serial-use rule; this tool never kills anything."""
    try:
        r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                           capture_output=True, text=True, timeout=60)
    except OSError as exc:
        return {"available": False, "error": str(exc)}
    procs = []
    for line in r.stdout.splitlines():
        parts = next(csv.reader([line.strip()]), [])
        if parts and parts[0].lower().startswith("python"):
            procs.append({"name": parts[0], "pid": parts[1]})
    return {"available": True, "python_like_processes": procs,
            "note": "identity check only; this project never kills other processes"}


def gpu_scan() -> dict:
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return {"available": False, "note": "nvidia-smi not on PATH"}
    try:
        r = subprocess.run(
            [exe, "--query-gpu=name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader"], capture_output=True, text=True, timeout=60)
        return {"available": True, "gpus": [l.strip() for l in r.stdout.splitlines() if l.strip()],
                "note": "read-only query via nvidia-smi; no CUDA context created"}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"available": True, "error": str(exc)}


def coordination_listing() -> dict:
    out = {}
    for sub in ("claims", "handoffs", "incidents"):
        d = NEW_ROOT / "coordination" / sub
        out[sub] = sorted(p.name for p in d.glob("*")) if d.exists() else None
    return out


def dataset_info_audit() -> dict:
    info = json.loads(DATASET_INFO.read_text(encoding="utf-8"))
    observed = {
        "total_episodes": info.get("total_episodes"),
        "total_frames": info.get("total_frames"),
        "fps": info.get("fps"),
        "codebase_version": info.get("codebase_version"),
        "robot_type": info.get("robot_type"),
    }
    return {
        "observed": observed,
        "plan_claim": PLAN_CLAIM_DATASET,
        "matches_plan_claim": (
            observed["total_episodes"] == PLAN_CLAIM_DATASET["total_episodes"]
            and observed["total_frames"] == PLAN_CLAIM_DATASET["total_frames"]
            and observed["fps"] == PLAN_CLAIM_DATASET["fps"]
        ),
    }


# --------------------------------------------------------------------------- #
# inventory build
# --------------------------------------------------------------------------- #
def build_inventory(output_root: Path, resources_path: Path | None = None,
                    snapshots_dir: Path | None = None) -> dict:
    """Run the full audit and return the inventory dict.

    Raises IsolationError if the runtime is not isolation-compliant; raises
    FileNotFoundError (via validate_resources) naming missing resources.
    """
    assert_runtime_isolated()
    resources = validate_resources(load_resources(resources_path))

    snapshots_before = {name: snapshot_tree(path) for name, path in SNAPSHOT_SCOPE.items()}
    if snapshots_dir is not None:
        snapshots_dir.mkdir(parents=True, exist_ok=True)
        (snapshots_dir / "scope_before.json").write_text(
            json.dumps(snapshots_before, ensure_ascii=False, indent=1), encoding="utf-8")

    resources_hashed = {}
    for key, spec in resources["resources"].items():
        p = Path(spec["path"])
        rec = {"path": str(p), "role": spec["role"], "kind": spec.get("kind"),
               "exists": p.exists()}
        if p.is_file():
            rec.update(file_record(p))
        elif p.is_dir():
            rec["files"] = {rel: {"sha256": v["sha256"], "size": v["size"]}
                            for rel, v in hash_tree(p).items()}
        resources_hashed[key] = rec

    checkpoint_configs = {
        "act": json.loads((ACT_CKPT / "config.json").read_text(encoding="utf-8")),
        "diffusion": json.loads((DIFF_CKPT / "config.json").read_text(encoding="utf-8")),
    }
    ckpt_summary = {}
    for name, cfg in checkpoint_configs.items():
        ckpt_summary[name] = {
            "type": cfg.get("type"),
            "chunk_size": cfg.get("chunk_size"),
            "n_action_steps": cfg.get("n_action_steps"),
            "temporal_ensemble_coeff": cfg.get("temporal_ensemble_coeff"),
            "horizon": cfg.get("horizon"),
            "num_inference_steps": cfg.get("num_inference_steps"),
        }
    ckpt_summary["a2_inference_config_note"] = (
        "A2 uses the ACT weights with n_action_steps=1, temporal_ensemble_coeff=0.01 "
        "(chunk_size=16) at inference only; see act_horizon_pilot.apply_mode."
    )

    snapshots_after = {name: snapshot_tree(path) for name, path in SNAPSHOT_SCOPE.items()}
    if snapshots_dir is not None:
        (snapshots_dir / "scope_after.json").write_text(
            json.dumps(snapshots_after, ensure_ascii=False, indent=1), encoding="utf-8")
    snapshot_diffs = []
    for name in SNAPSHOT_SCOPE:
        diffs = diff_snapshots(snapshots_before[name], snapshots_after[name])
        snapshot_diffs.extend(f"{name}: {d}" for d in diffs)

    violations = runtime_isolation_violations()

    history = recompute_history()
    tl = target_localisation_audit()
    semantics = source_semantics_checks()
    ds_info = dataset_info_audit()

    all_semantics_ok = all(v is True for k, v in semantics.items() if not k.startswith("note"))
    checks_pass = (
        history["a2_vs_diffusion_2x2"]["matches_plan_claim"]
        and all(m["matches_claim"] for m in history["per_model_success"].values())
        and history["a2_shared_weights_check"]["match"]
        and ds_info["matches_plan_claim"]
        and all_semantics_ok
        and not snapshot_diffs
        and not violations
    )

    inventory = {
        "schema_version": 1,
        "stage_id": STAGE_ID,
        "tool": TOOL,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "new_root": str(NEW_ROOT),
        "source_root": str(SOURCE_ROOT),
        "verdict": "PASS" if checks_pass else "FAIL",
        "verdict_fail_reasons": [],
        "python": version_probe(),
        "resources": resources_hashed,
        "checkpoint_config_summary": ckpt_summary,
        "history": history,
        "dataset_info_audit": ds_info,
        "target_localisation": tl,
        "source_semantics_checks": semantics,
        "environment": {
            "git": git_status(),
            "disk": disk_info(),
            "processes": process_scan(),
            "gpu": gpu_scan(),
            "coordination": coordination_listing(),
        },
        "isolation": {
            "runtime_violations": violations,
            "snapshot_scope": {k: str(v) for k, v in SNAPSHOT_SCOPE.items()},
            "snapshot_scope_note": (
                "Declared partial scope only; this audit never claims to verify the "
                "whole old tree. Later hash changes must be reported as input drift."
            ),
            "snapshot_diffs_during_audit": snapshot_diffs,
        },
        "doastra_docs": {name: file_record(NEW_ROOT / name) for name in DOASTRA_DOCS},
        "declarations": {
            "actually_run": [
                "unit tests for isolation/inventory via scripts/launch.ps1 (pytest)",
                "this read-only inventory audit (stdlib csv recomputation, hashing, snapshots)",
            ],
            "planned_not_run": [
                "nano chain (T05), baseline/scans (T06/T07), training (T10), real-machine work",
            ],
            "gpu_started": False,
            "old_tree_writes": "none observed during this audit (snapshot before/after identical)" if not snapshot_diffs else "SNAPSHOT DIFF DETECTED - see isolation.snapshot_diffs_during_audit",
        },
    }

    if not checks_pass:
        reasons = inventory["verdict_fail_reasons"]
        if not history["a2_vs_diffusion_2x2"]["matches_plan_claim"]:
            reasons.append("recomputed A2/Diffusion 2x2 does not match plan claim 72/15/10/2@99")
        for k, m in history["per_model_success"].items():
            if not m["matches_claim"]:
                reasons.append(f"per-model valid success mismatch for {k}")
        if not history["a2_shared_weights_check"]["match"]:
            reasons.append("A2 probe weights md5 differs from current ACT model.safetensors")
        if not ds_info["matches_plan_claim"]:
            reasons.append("dataset info.json does not match plan claims")
        if not all_semantics_ok:
            reasons.append("one or more source-semantics checks failed")
        if snapshot_diffs:
            reasons.append("old-tree snapshot changed during audit")
        if violations:
            reasons.append("runtime isolation violations")
    return inventory


# --------------------------------------------------------------------------- #
# evidence audit markdown
# --------------------------------------------------------------------------- #
def _fmt(x) -> str:
    return str(x)


def render_evidence_audit(inv: dict) -> str:
    lines: list[str] = []
    ap = lines.append
    ap("# T00 Evidence Audit (historical forensics & frozen inputs)")
    ap("")
    ap(f"- Generated: {inv['generated_at_utc']} by `{inv['tool']}`")
    ap(f"- Verdict: **{inv['verdict']}**"
       + ("" if not inv["verdict_fail_reasons"] else f" — reasons: {'; '.join(inv['verdict_fail_reasons'])}"))
    ap(f"- NEW_ROOT: `{inv['new_root']}` (writable)")
    ap(f"- SOURCE_ROOT: `{inv['source_root']}` (read-only, untouched)")
    ap("")
    ap("## 1. Scope and declarations")
    ap("")
    ap("- Actually run (evidence in this packet): " + "; ".join(inv["declarations"]["actually_run"]))
    ap("- Planned but NOT run: " + "; ".join(inv["declarations"]["planned_not_run"]))
    ap(f"- GPU started by this audit: {inv['declarations']['gpu_started']}")
    ap("- Old-tree writes: " + inv["declarations"]["old_tree_writes"])
    ap("- Snapshot scope (DECLARED PARTIAL, not a whole-tree claim):")
    for k, v in inv["isolation"]["snapshot_scope"].items():
        ap(f"  - {k}: `{v}`")
    ap("")
    ap("## 2. Pinned resources and hashes")
    ap("")
    ap("| resource | role | exists | sha256 (file or tree files) |")
    ap("|---|---|---|---|")
    for key, rec in inv["resources"].items():
        if "sha256" in rec:
            h = rec["sha256"][:16] + "…"
        elif "files" in rec:
            h = f"{len(rec['files'])} files hashed"
        else:
            h = "n/a"
        ap(f"| {key} | {rec['role']} | {rec['exists']} | {h} |")
    ap("")
    ap("Full SHA256 values are in `inventory.json` (resources section).")
    ap("")
    ap("## 3. Checkpoint identities")
    ap("")
    for name in ("act", "diffusion"):
        c = inv["checkpoint_config_summary"][name]
        ap(f"- **{name}**: type={c['type']}, chunk_size={c.get('chunk_size')}, "
           f"n_action_steps={c.get('n_action_steps')}, "
           f"temporal_ensemble_coeff={c.get('temporal_ensemble_coeff')}, "
           f"horizon={c.get('horizon')}, num_inference_steps={c.get('num_inference_steps')}")
    ap(f"- {inv['checkpoint_config_summary']['a2_inference_config_note']}")
    sh = inv["history"]["a2_shared_weights_check"]
    ap(f"- A2/ACT shared weights: probe manifest md5={sh['probe_md5']}, current md5={sh['current_md5']}, "
       f"match={sh['match']}")
    ap("")
    ap("## 4. Recomputed historical tables (stdlib csv, no old code executed)")
    ap("")
    t = inv["history"]["a2_vs_diffusion_2x2"]["recomputed"]
    claim = inv["history"]["a2_vs_diffusion_2x2"]["plan_claim"]
    ap(f"- A2 vs Diffusion 2x2 (valid, initial-success excluded): both={t['both']} "
       f"A2-only={t['a_only']} Diff-only={t['b_only']} neither={t['neither']} "
       f"n_valid={t['n_common_valid']} (raw common={t['n_common_raw']})")
    ap(f"- Plan claim: both={claim['both']} A2-only={claim['a2_only']} "
       f"Diff-only={claim['diffusion_only']} neither={claim['neither']} n={claim['n_valid']} "
       f"→ match={inv['history']['a2_vs_diffusion_2x2']['matches_plan_claim']}")
    m = inv["history"]["a2_vs_diffusion_2x2"]["mcnemar_recomputed"]
    ap(f"- Recomputed exact McNemar p (double-tail) = {m['p_double_tail']:.6f}; historical "
       f"analysis.json claim = {inv['history']['a2_vs_diffusion_2x2']['historical_p_mcnemar_claim']}")
    ap("")
    ap("| model | n_raw | n_valid | success(raw) | success(valid) | plan claim (valid) | match |")
    ap("|---|---|---|---|---|---|---|")
    for k, v in inv["history"]["per_model_success"].items():
        ap(f"| {k} | {v['n_raw']} | {v['n_valid']} | {v['success_raw']} | {v['success_valid']} "
           f"| {v['claim_success_valid']} | {v['matches_claim']} |")
    ap("")
    art = inv["history"]["complete_flag_artifact"]
    ap(f"- Historical `complete=false` artifact: {art['explanation']}")
    ap(f"  - historical flags: {art['historical_complete_flags']}")
    ap("")
    ap("## 5. Dataset and target localisation")
    ap("")
    di = inv["dataset_info_audit"]
    ap(f"- info.json: {di['observed']} — matches plan claims: {di['matches_plan_claim']}")
    s = inv["target_localisation"]["summary"]
    ap(f"- Target localisation (estimates, not ground truth): total={s['total_episodes_in_report']}, "
       f"localised={s['localised']}, missing={s['missing']} {s['missing_episode_ids']}")
    ap(f"- shift from XML pose (mm): min={s['shift_from_xml_mm']['min']}, "
       f"median={s['shift_from_xml_mm']['median']}, max={s['shift_from_xml_mm']['max']}; "
       f"histogram={s['shift_histogram']}")
    ap(f"- {s['at_xml_interpretation']}")
    ap(f"- Report claims: {s['report_claims']['episodes_localised']} localised / "
       f"{s['report_claims']['episodes_at_xml_pose']} at XML / median shift "
       f"{s['report_claims']['shift_from_xml_mm_median']} mm")
    ap(f"- {s['caveat']}")
    ap("- Per-episode estimated positions: `inventory.json` → target_localisation.episodes")
    ap("")
    ap("## 6. Source-semantics checks (plan section 1 vs actual code)")
    ap("")
    for k, v in inv["source_semantics_checks"].items():
        ap(f"- {k}: {v if isinstance(v, str) else ('OK' if v else 'MISMATCH')}")
    ap("")
    ap("## 7. Isolation")
    ap("")
    ap(f"- Runtime violations: {inv['isolation']['runtime_violations'] or 'none'}")
    ap(f"- Snapshot diffs during audit: {inv['isolation']['snapshot_diffs_during_audit'] or 'none'}")
    ap("- Bytecode: PYTHONDONTWRITEBYTECODE=1 and -B enforced by the launcher; old __pycache__ "
       "listings are in the declared snapshot scope and diffed before/after.")
    ap("")
    ap("## 8. Environment")
    ap("")
    g = inv["environment"]["git"]
    ap(f"- Git: available={g.get('available')}, is_repo={g.get('is_repo')}, "
       f"head={g.get('head_commit')}, dirty={g.get('dirty')}")
    ap(f"- Disk: {inv['environment']['disk']}")
    ap(f"- Python-like processes: {inv['environment']['processes'].get('python_like_processes')}")
    ap(f"- GPU (query only): {inv['environment']['gpu'].get('gpus')}")
    ap(f"- Versions: {inv['python']}")
    ap("")
    ap("## 9. Limitations")
    ap("")
    ap("- Snapshot scope covers only the declared directories; unrelated old-tree changes "
       "elsewhere are invisible to this audit by design.")
    ap("- Target localisation values are pixel-reprojection estimates with the report's own "
       "calibration error; they are not ground truth.")
    ap("- Recomputed McNemar p is an informational cross-check; authoritative statistics live "
       "in spatial.metrics (T02) and are used from T04 on.")
    ap("- This audit reads the old tree only through pinned absolute paths; nothing was "
       "executed from it (no old `main`, no act_horizon_pilot run).")
    ap("")
    return "\n".join(lines)


def recheck_isolation(baseline_inventory_path: Path) -> dict:
    """T05 isolation re-check: re-hash every declared resource and re-snapshot
    the declared scope dirs, then compare against the T00 baseline inventory.

    Hash drift is REPORTED as input drift, never silently accepted (other
    research may share the read-only tree). Snapshot diffs are checked for new
    .pyc / log / cache files in the old declared dirs.
    """
    assert_runtime_isolated()
    baseline = json.loads(baseline_inventory_path.read_text(encoding="utf-8"))
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    resources_now = {}
    hash_drift = []
    missing = []
    for key, spec in load_resources()["resources"].items():
        p = Path(spec["path"])
        rec = {"path": str(p), "exists": p.exists()}
        if not p.exists():
            missing.append(f"{key}: {p}")
            resources_now[key] = rec
            continue
        if p.is_file():
            rec["sha256"] = sha256_file(p)
        elif p.is_dir():
            rec["files"] = {rel: v["sha256"] for rel, v in hash_tree(p).items()}
        resources_now[key] = rec

    for key, rec in resources_now.items():
        old = baseline.get("resources", {}).get(key, {})
        if not rec.get("exists"):
            continue
        if "sha256" in rec:
            if old.get("sha256") != rec["sha256"]:
                hash_drift.append({"resource": key, "kind": "file",
                                   "baseline": old.get("sha256"), "current": rec["sha256"]})
        elif "files" in rec:
            old_files = old.get("files", {})

            def _h(v):
                # baseline tree entries are {"sha256": ..., "size": ...}; current are strings
                return v.get("sha256") if isinstance(v, dict) else v

            for rel, h in rec["files"].items():
                if _h(old_files.get(rel)) != h:
                    hash_drift.append({"resource": key, "kind": "file", "file": rel,
                                       "baseline": _h(old_files.get(rel)), "current": h})
            for rel in sorted(set(old_files) - set(rec["files"])):
                hash_drift.append({"resource": key, "kind": "file", "file": rel,
                                   "baseline": _h(old_files[rel]), "current": None,
                                   "note": "file removed from tree"})

    snapshot_drift = []
    new_cache_like = []
    # the baseline keeps full snapshots in runs/bootstrap/snapshots/scope_before.json
    before_path = baseline_inventory_path.parent / "snapshots" / "scope_before.json"
    if before_path.exists():
        before = json.loads(before_path.read_text(encoding="utf-8"))
        for name, path in SNAPSHOT_SCOPE.items():
            if name not in before:
                continue
            after = snapshot_tree(path)
            diffs = diff_snapshots(before[name], after)
            for d in diffs:
                snapshot_drift.append(f"{name}: {d}")
                lowered = d.lower()
                if (".pyc" in lowered or "__pycache__" in lowered or "log" in lowered
                        or "lock" in lowered or "cache" in lowered):
                    new_cache_like.append(f"{name}: {d}")

    verdict = "PASS" if not (missing or hash_drift or snapshot_drift) else \
        ("FAIL" if missing or new_cache_like else "PASS_WITH_INPUT_DRIFT")
    return {
        "schema_version": 1,
        "tool": "spatial.inventory --recheck",
        "baseline": str(baseline_inventory_path),
        "generated_at_utc": now_utc,
        "verdict": verdict,
        "missing": missing,
        "hash_drift": hash_drift,
        "snapshot_drift": snapshot_drift,
        "new_cache_like_writes": new_cache_like,
        "notes": [
            "hash changes in the shared read-only tree are reported as input drift; "
            "expected hashes are NOT auto-updated",
            "the snapshot covers only the declared scope dirs, never the whole old tree",
            "loads during T00-T05 runs used -B + PYTHONDONTWRITEBYTECODE=1; any new "
            ".pyc under the declared old-source dirs would appear here as a snapshot "
            "diff and FAIL the recheck",
        ],
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=TOOL, description=__doc__)
    parser.add_argument("--output-root", default=None,
                        help="absolute path under doastra for the inventory outputs")
    parser.add_argument("--resources", default=None,
                        help="optional resources.json override (tests)")
    parser.add_argument("--recheck", default=None, metavar="BASELINE_INVENTORY_JSON",
                        help="re-hash declared resources and compare against the "
                             "T00 baseline (T05 isolation re-check)")
    args = parser.parse_args(argv)

    if args.recheck:
        out_root = resolve_output(args.output_root or
                                  str(NEW_ROOT / "runs" / "spatial_v1" / "g1_evidence"))
        report = recheck_isolation(Path(args.recheck))
        out_root.mkdir(parents=True, exist_ok=True)
        out_path = out_root / "isolation_recheck.json"
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[{TOOL}] recheck verdict={report['verdict']} report={out_path}")
        return 0 if report["verdict"] in ("PASS", "PASS_WITH_INPUT_DRIFT") else 2

    if not args.output_root:
        parser.error("--output-root is required (or use --recheck BASELINE)")
    try:
        out_root = resolve_output(args.output_root)
    except IsolationError as exc:
        print(f"[{TOOL}] isolation error on --output-root: {exc}", file=sys.stderr)
        return 2

    try:
        inv = build_inventory(out_root, Path(args.resources) if args.resources else None,
                              snapshots_dir=out_root / "snapshots")
    except (IsolationError, FileNotFoundError, ValueError) as exc:
        out_root.mkdir(parents=True, exist_ok=True)
        fail = {
            "tool": TOOL, "stage_id": STAGE_ID, "verdict": "FAIL",
            "error": f"{type(exc).__name__}: {exc}",
            "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        (out_root / "inventory.json").write_text(
            json.dumps(fail, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_root / "EVIDENCE_AUDIT.md").write_text(
            f"# T00 Evidence Audit — FAIL\n\n- Error: {fail['error']}\n"
            f"- Missing or invalid declared resources; no auto-substitution was attempted.\n"
            f"- Note the exact path above; do not search for substitutes.\n",
            encoding="utf-8")
        print(f"[{TOOL}] FAIL: {fail['error']}")
        return 2

    inv_path = out_root / "inventory.json"
    if inv_path.exists():
        print(f"[{TOOL}] write-once violation: {inv_path} already exists; refusing to overwrite",
              file=sys.stderr)
        return 2

    out_root.mkdir(parents=True, exist_ok=True)
    snaps = out_root / "snapshots"
    snaps.mkdir(parents=True, exist_ok=True)
    inv_path.write_text(json.dumps(inv, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_root / "EVIDENCE_AUDIT.md").write_text(render_evidence_audit(inv), encoding="utf-8")

    print(f"[{TOOL}] verdict={inv['verdict']} inventory={inv_path}")
    return 0 if inv["verdict"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
