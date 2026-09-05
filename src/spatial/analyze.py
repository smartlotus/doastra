"""T04 offline analysis: summaries, Wilson intervals, per-axis response
tables and figures, home-anchored paired comparisons, and the run report.

Analysis NEVER upgrades association into causality and has no fixed-conclusion
template: the report states what the data shows, marks empty conditions as
unknown (never 0%/100%), keeps initial-success exclusions explicit, pairs
conditions only on the common VALID seed intersection, and marks conditions
without expert-feasibility evidence as unknown feasibility.

Interface: analyze_run(run_dir, output_dir) -> dict (paths + headline stats).
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path

import numpy as np

from spatial import metrics
from spatial.isolation import assert_runtime_isolated, resolve_output
from spatial.verify import verify_run


def _rows_from_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        out = []
        for r in csv.DictReader(f):
            r["success"] = r["success"] == "True"
            r["initial_success"] = r["initial_success"] == "True"
            r["valid_for_primary"] = r["valid_for_primary"] == "True"
            r["timeout"] = r["timeout"] == "True"
            for k in ("env_seed", "inference_repeat", "steps", "policy_call_count"):
                r[k] = int(r[k]) if r[k] else 0
            for k in ("final_dx_m", "final_dy_m", "final_dxy_m", "final_yaw_error_deg",
                      "coverage", "task_sim_time_s", "episode_wall_s",
                      "policy_compute_ms_total", "policy_latency_ms_p50",
                      "policy_latency_ms_p95"):
                r[k] = float(r[k]) if r[k] not in ("", "nan") else float("nan")
            out.append(r)
    return out


def _cond_rows(rows: list[dict], model: str, condition_id: str) -> list[dict]:
    return [r for r in rows if r["model_variant"] == model and r["condition_id"] == condition_id]


def _summary_slot(rows: list[dict]) -> dict:
    valid = [r for r in rows if r["valid_for_primary"]]
    k = sum(1 for r in valid if r["success"])
    n = len(valid)
    ci = metrics.wilson_interval(k, n)
    return {
        "n_raw": len(rows),
        "n_valid": n,
        "success_valid": k,
        "rate": (k / n) if n else None,
        "ci_low": ci[0] if ci else None,
        "ci_high": ci[1] if ci else None,
        "label": metrics.classify_reliable(k, n, 0.8),
        "initial_success": sum(1 for r in rows if r["initial_success"]),
        "errors": sum(1 for r in rows if r["error_type"]),
        "timeouts": sum(1 for r in rows if r["timeout"]),
        "mean_final_dx_m": float(np.mean([r["final_dx_m"] for r in valid])) if valid else None,
        "mean_final_dy_m": float(np.mean([r["final_dy_m"] for r in valid])) if valid else None,
        "mean_steps": float(np.mean([r["steps"] for r in valid])) if valid else None,
    }


def _cluster_bootstrap_slot(rows: list[dict], boot_seed: int, resamples: int) -> dict:
    valid = [r for r in rows if r["valid_for_primary"]]
    if not valid:
        return {"n_clusters": 0, "mean": None, "ci_low": None, "ci_high": None}
    repeats = sorted({r["inference_repeat"] for r in valid})
    if len(repeats) < 2:
        return {"n_clusters": len(valid), "mean": None, "ci_low": None, "ci_high": None,
                "note": "single inference repeat; seed-cluster bootstrap not applicable"}
    return metrics.bootstrap_cluster_rate_ci(
        [r["env_seed"] for r in valid], [1 if r["success"] else 0 for r in valid],
        n_resamples=resamples, seed=boot_seed)


def _delta_of(condition: dict) -> tuple[float, float]:
    return float(condition["dx_m"]), float(condition["dy_m"])


def _axis_response_table(rows: list[dict], conditions: list[dict], models: list[str],
                         kind: str, axis: str) -> list[dict]:
    """Per-delta response along one axis for one kind (target/joint shift)."""
    table = []
    for cond in conditions:
        if cond["kind"] != kind:
            continue
        dx, dy = _delta_of(cond)
        delta = dx if axis == "x" else dy
        if delta == 0.0 and kind != "home":
            continue
        for model in models:
            slot = _summary_slot(_cond_rows(rows, model, cond["condition_id"]))
            table.append({
                "model_variant": model, "kind": kind, "axis": axis,
                "condition_id": cond["condition_id"], "delta_m": delta,
                "n_valid": slot["n_valid"], "success_valid": slot["success_valid"],
                "rate": slot["rate"], "ci_low": slot["ci_low"], "ci_high": slot["ci_high"],
                "label": slot["label"],
                "mean_final_signed_m": (slot["mean_final_dx_m"] if axis == "x"
                                        else slot["mean_final_dy_m"]),
            })
    return table


def _paired_vs_home(rows: list[dict], conditions: list[dict], models: list[str]) -> list[dict]:
    """Each condition vs home per model, paired ONLY on the common valid-seed
    intersection (reported explicitly; different exclusions never pooled)."""
    from spatial.inventory import paired_2x2

    out = []
    for model in models:
        home_rows = _cond_rows(rows, model, "home")
        if not home_rows:
            continue
        home_series = {int(r["env_seed"]): {
            "success": "1" if r["success"] else "0",
            "valid_for_primary": "1" if r["valid_for_primary"] else "0"} for r in home_rows}
        for cond in conditions:
            if cond["condition_id"] == "home":
                continue
            c_rows = _cond_rows(rows, model, cond["condition_id"])
            if not c_rows:
                continue
            c_series = {int(r["env_seed"]): {
                "success": "1" if r["success"] else "0",
                "valid_for_primary": "1" if r["valid_for_primary"] else "0"} for r in c_rows}
            t = paired_2x2(home_series, c_series)
            p = metrics.exact_mcnemar_p(t["a_only"], t["b_only"]) if t["n_common_valid"] else None
            out.append({
                "model_variant": model, "condition_id": cond["condition_id"],
                "kind": cond["kind"], "n_common_valid": t["n_common_valid"],
                "home_only": t["a_only"], "cond_only": t["b_only"], "both": t["both"],
                "neither": t["neither"], "mcnemar_p": p,
                "note": "a=home, b=condition; pairing restricted to seeds valid in both",
            })
    return out


def _plot_axis_response(table: list[dict], kind: str, axis: str, out_png: Path,
                        home_rate: dict[str, float | None]) -> bool:
    """Success rate vs signed delta with Wilson error bars. Returns False when
    there is nothing to draw (e.g. no shifted condition in this run)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    models = sorted({t["model_variant"] for t in table})
    if not models:
        return False
    drew = False
    fig, ax = plt.subplots(figsize=(7, 4.5))
    for model in models:
        pts = sorted([t for t in table if t["model_variant"] == model
                      and t["kind"] == kind and t["axis"] == axis], key=lambda t: t["delta_m"])
        if not pts:
            continue
        drew = True
        xs = [t["delta_m"] * 1000 for t in pts]
        ys = [t["rate"] if t["rate"] is not None else np.nan for t in pts]
        lo = [max(0.0, (t["ci_low"] if t["ci_low"] is not None else np.nan)) for t in pts]
        hi = [min(1.0, (t["ci_high"] if t["ci_high"] is not None else np.nan)) for t in pts]
        yerr = np.array([[y - l if (y == y and l == l) else 0 for y, l in zip(ys, lo)],
                         [h - y if (y == y and h == h) else 0 for y, h in zip(ys, hi)]])
        unknown = [t["label"] == "unknown" for t in pts]
        ax.errorbar(xs, ys, yerr=yerr, marker="o" if not any(unknown) else "s",
                    capsize=3, label=model)
        base = home_rate.get(model)
        if base is not None:
            ax.axhline(base, linestyle="--", linewidth=1, alpha=0.5)
    if not drew:
        plt.close(fig)
        return False
    hr = next(iter(home_rate.values()), None)
    ax.axhline(0.8, color="grey", linestyle=":", linewidth=1)
    ax.set_xlabel(f"{kind} delta ({axis}, mm)")
    ax.set_ylabel("primary success rate (valid seeds)")
    ax.set_ylim(-0.02, 1.02)
    ax.set_title(f"{kind} {axis}-axis response (dashed = home rate; dotted = tau=0.80)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_png, dpi=150)
    plt.close(fig)
    return True


def _plot_signed_response(rows: list[dict], conditions: list[dict], models: list[str],
                          kind: str, axis: str, out_png: Path) -> bool:
    """Per-seed signed endpoint offset vs delta: does the block follow the target?"""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    drew = False
    fig, ax = plt.subplots(figsize=(7, 4.5))
    for model in models:
        for cond in conditions:
            if cond["kind"] != kind:
                continue
            dx, dy = _delta_of(cond)
            delta = dx if axis == "x" else dy
            c_rows = [r for r in _cond_rows(rows, model, cond["condition_id"])
                      if r["valid_for_primary"]]
            if not c_rows:
                continue
            drew = True
            xs = [delta * 1000] * len(c_rows)
            ys = [(r["final_dx_m"] if axis == "x" else r["final_dy_m"]) * 1000 for r in c_rows]
            ax.scatter(xs, ys, alpha=0.7, s=18, label=f"{model}" if delta == xs[0] else None)
            ax.scatter([delta * 1000], [float(np.mean(ys))], marker="_", s=220, linewidths=2)
    if not drew:
        plt.close(fig)
        return False
    ax.set_xlabel(f"{kind} delta ({axis}, mm)")
    ax.set_ylabel("final signed block-target offset (mm)")
    ax.set_title(f"{kind} {axis}-axis: signed endpoint response (bar = mean)")
    handles, labels = ax.get_legend_handles_labels()
    if labels:
        ax.legend()
    fig.tight_layout()
    fig.savefig(out_png, dpi=150)
    plt.close(fig)
    return True


def analyze_run(run_dir: str, output_dir: str) -> dict:
    """Offline analysis of a verified (or verifiable) run directory."""
    assert_runtime_isolated()
    rd = Path(run_dir)
    out = resolve_output(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    gate = verify_run(str(rd))
    rows = _rows_from_csv(Path(gate["episodes_csv"]))
    conditions = json.loads((rd / "conditions.json").read_text(encoding="utf-8"))["conditions"]
    manifest = json.loads((rd / "manifest.json").read_text(encoding="utf-8"))
    models = sorted({m["variant_id"] for m in manifest.get("models", [])}) or \
        sorted({r["model_variant"] for r in rows})

    boot_seed = int((manifest.get("seeds") or {}).get("bootstrap_seed", 73001))
    resamples = 2000

    # per-condition summary per model
    summary_rows = []
    cluster_rows = []
    for model in models:
        for cond in conditions:
            c_rows = _cond_rows(rows, model, cond["condition_id"])
            slot = _summary_slot(c_rows)
            summary_rows.append({
                "model_variant": model, "condition_id": cond["condition_id"],
                "kind": cond["kind"], **slot,
                "feasibility": cond.get("feasibility", "unknown"),
            })
            boot = _cluster_bootstrap_slot(c_rows, boot_seed, resamples)
            cluster_rows.append({"model_variant": model,
                                 "condition_id": cond["condition_id"], **boot})

    home_rate = {s["model_variant"]: s["rate"] for s in summary_rows
                 if s["condition_id"] == "home"}

    axis_tables = []
    for kind in ("target_shift", "joint_shift", "object_shift"):
        for axis in ("x", "y"):
            axis_tables.extend(_axis_response_table(rows, conditions, models, kind, axis))

    paired = _paired_vs_home(rows, conditions, models)

    # --- write CSVs ------------------------------------------------------------
    def write_csv(name: str, records: list[dict]) -> Path:
        p = out / name
        if not records:
            p.write_text("", encoding="utf-8")
            return p
        keys = sorted({k for r in records for k in r})
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            for r in records:
                w.writerow({k: r.get(k, "") for k in keys})
        return p

    summary_csv = write_csv("summary_by_condition.csv", summary_rows)
    axis_csv = write_csv("axis_response.csv", axis_tables)
    cluster_csv = write_csv("cluster_bootstrap.csv", cluster_rows)
    paired_csv = write_csv("paired_vs_home.csv", paired)

    # --- figures ----------------------------------------------------------------
    fig_dir = out / "figures"
    fig_dir.mkdir(exist_ok=True)
    figures = []
    for kind in ("target_shift", "joint_shift", "object_shift"):
        for axis in ("x", "y"):
            png = fig_dir / f"success_{kind}_{axis}.png"
            if _plot_axis_response(axis_tables, kind, axis, png, home_rate):
                figures.append(str(png))
            png2 = fig_dir / f"signed_{kind}_{axis}.png"
            if _plot_signed_response(rows, conditions, models, kind, axis, png2):
                figures.append(str(png2))

    report_path = out / "report.md"
    report = _render_report(rd, gate, manifest, summary_rows, axis_tables, paired, figures)
    report_path.write_text(report, encoding="utf-8")
    run_report = rd / "report.md"
    if not run_report.exists():
        try:
            run_report.write_text(report, encoding="utf-8")
        except OSError:
            pass  # read-only run dir: report stays in output_dir

    return {
        "verdict": gate["verdict"],
        "output_dir": str(out),
        "summary_csv": str(summary_csv),
        "axis_response_csv": str(axis_csv),
        "cluster_bootstrap_csv": str(cluster_csv),
        "paired_vs_home_csv": str(paired_csv),
        "figures": figures,
        "report": str(report_path),
        "episodes_csv": gate["episodes_csv"],
        "counts": gate["counts"],
    }


def _render_report(rd: Path, gate: dict, manifest: dict, summary_rows: list[dict],
                   axis_tables: list[dict], paired: list[dict], figures: list[str]) -> str:
    lines = []
    ap = lines.append
    ap(f"# Analysis report — run `{gate.get('run_id')}`")
    ap("")
    ap(f"- Generated: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} by `spatial.analyze`")
    ap(f"- Gate verdict: **{gate['verdict']}** — completeness/consistency claim only, "
       f"no performance claim. {gate['verdict_note']}")
    ap(f"- Counts: {gate['counts']}")
    ap(f"- Spec: `{manifest.get('spec_path')}` (sha256 {manifest.get('spec_sha256')})")
    ap("")
    ap("## Method")
    ap("")
    ap("- Primary denominator: episodes whose block was NOT already in tolerance at t0 "
       "(initial_success excluded, rows retained).")
    ap("- Success: first reach of 15 mm AND yaw error (full 0-180 deg) <= 5 deg within max_steps.")
    ap("- Wilson 95% intervals per condition; n=0 conditions are UNKNOWN, never 0%/100%.")
    ap("- Paired comparisons use only the seed intersection valid in BOTH conditions; "
       "exact McNemar on the discordant pairs (exploratory, unadjusted).")
    ap("- Repeated inference is clustered by env seed for any bootstrap (never treated "
       "as independent initial states).")
    ap("- Conditions without expert/feasibility evidence are marked unknown feasibility; "
       "zero success there is NOT attributable to the model alone.")
    ap("- joint_shift moves block+target together while the arm start pose stays fixed: "
       "it is NOT a full-system translation-equivalence test.")
    ap("")
    ap("## Per-condition summary")
    ap("")
    ap("| model | condition | kind | n_valid | succ | rate | Wilson95 | label | init_succ | err | timeout |")
    ap("|---|---|---|---|---|---|---|---|---|---|---|")
    for s in summary_rows:
        rate = "unknown" if s["rate"] is None else f"{s['rate']:.3f}"
        ci = "unknown" if s["rate"] is None else \
            f"[{s['ci_low']:.3f}, {s['ci_high']:.3f}]"
        ap(f"| {s['model_variant']} | {s['condition_id']} | {s['kind']} | {s['n_valid']} "
           f"| {s['success_valid']} | {rate} | {ci} | {s['label']} "
           f"| {s['initial_success']} | {s['errors']} | {s['timeouts']} |")
    ap("")
    if axis_tables:
        ap("## Axis response (exploratory)")
        ap("")
        ap("Signed endpoint offsets and success vs delta per axis are in "
           "`axis_response.csv` and `figures/`. A rate change with delta alone does not "
           "establish target-following; the signed endpoint response is the supporting "
           "evidence (plan 4.1).")
        ap("")
    if paired:
        ap("## Paired vs home (common valid seeds only)")
        ap("")
        ap("| model | condition | n_common | home_only | cond_only | both | neither | McNemar p |")
        ap("|---|---|---|---|---|---|---|---|")
        for p_ in paired:
            ptxt = "n/a" if p_["mcnemar_p"] is None else f"{p_['mcnemar_p']:.4f}"
            ap(f"| {p_['model_variant']} | {p_['condition_id']} | {p_['n_common_valid']} "
               f"| {p_['home_only']} | {p_['cond_only']} | {p_['both']} | {p_['neither']} | {ptxt} |")
        ap("")
    ap("## Limitations")
    ap("")
    ap("- V1 is an exploratory budget, not a powered design; intervals are point-wise, "
       "not simultaneous over the condition map.")
    ap("- No claims of generalisation success or failure are made by this template; "
       "conclusions belong to the planner's review of the raw evidence.")
    ap("- The 150 mm programmatic input limit is a guard, not a reachability proof.")
    ap("- GPU/driver nondeterminism can vary repeats; determinism switches are recorded "
       "per episode.")
    ap("")
    ap("## Figures")
    ap("")
    if figures:
        for f in figures:
            ap(f"- `{f}`")
    else:
        ap("- none (no shifted conditions present in this run)")
    ap("")
    ap("## Sources")
    ap("")
    ap(f"- episodes.csv rebuilt from sealed records: `{gate['episodes_csv']}`")
    ap(f"- gate report: `{rd / 'gate_report.json'}`")
    ap(f"- manifest: `{rd / 'manifest.json'}`")
    ap("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI: spatial.analyze --run-dir RUN --output-dir NEW_ANALYSIS_DIR."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="spatial.analyze", description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args(argv)
    try:
        result = analyze_run(args.run_dir, args.output_dir)
    except (ValueError, FileNotFoundError) as exc:
        print(f"[spatial.analyze] contract error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"[spatial.analyze] runtime fault: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 4
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return 0 if result.get("verdict") == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
