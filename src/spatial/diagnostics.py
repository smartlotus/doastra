"""T06/T07/T08 diagnostics and reporting.

All functions operate ONLY on sealed run evidence (episodes.csv + traces +
analysis outputs) and produce reports whose language is association-only:
no causal upgrades, no fixed-conclusion templates, negative results preserved.

- build_baseline_report: T06 BASELINE_REPORT.md (new-seed home rates vs
  historical values, repeat flips, step/endpoint variability, timing).
- build_scan_extras: T07 additions (initial distance/orientation
  distribution, relative-to-home drop, feasibility table).
- old_target_response: plan T08's computable "仍向旧目标移动" evidence —
  for target_shift episodes, is the final block position closer to the OLD
  target (0.25, 0) than to the shifted one — plus the alternative
  explanations (timeout / never-engaged / barely-moved).
- four_situations: plan T08's summary of target-only-fail vs joint-stable,
  both-fail, A2-vs-Diffusion differences, small-vs-large shift.
- build_g2_packet: G2_REVIEW_PACKET.md (with literature section marked
  "awaiting external report" when none was provided).
"""

from __future__ import annotations

import csv
import hashlib
import json
import time
from pathlib import Path

import numpy as np

from spatial.isolation import NEW_ROOT

OLD_TARGET_XY = (0.25, 0.0)  # the XML-authored target pose (home condition)
ENGAGE_COVERAGE = 0.2        # below this max coverage the block likely never engaged
MOVE_MIN_M = 0.02            # block displacement below this counts as "barely moved"


def _read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _fmt(v, nd=3):
    if v is None:
        return "unknown"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


# --------------------------------------------------------------------------- #
# T06 baseline report
# --------------------------------------------------------------------------- #
def build_baseline_report(run_dir: Path, rows: list[dict], timing: dict, gate: dict) -> str:
    """BASELINE_REPORT.md for a T06 run: plan section 7-T06 deliverable."""
    rd = Path(run_dir)
    models = sorted({r["model_variant"] for r in rows})
    hist = {"act_a0": 77 / 99, "act_a2": 87 / 99, "diffusion": 82 / 99}
    hist_note = "historical values are reference points only, NOT acceptance thresholds (plan T06)"

    lines = []
    ap = lines.append
    ap(f"# BASELINE_REPORT — {gate.get('run_id')} ({gate.get('stage_id')})")
    ap("")
    ap(f"- Generated: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}")
    ap(f"- Gate: **{gate['verdict']}** (completeness claim only), counts={gate['counts']}")
    ap(f"- {hist_note}")
    ap("")

    ap("## Home success rates (new seeds 31000-31019, 3 inference repeats)")
    ap("")
    ap("| model | n_valid | success | rate | Wilson95 | historical (ref) |")
    ap("|---|---|---|---|---|---|")
    from spatial.metrics import wilson_interval
    for vid in models:
        valid = [r for r in rows if r["model_variant"] == vid
                 and r["condition_id"] == "home" and r["valid_for_primary"]]
        k = sum(1 for r in valid if r["success"])
        n = len(valid)
        ci = wilson_interval(k, n)
        lo = _fmt(ci[0]) if ci else "unknown"
        hi = _fmt(ci[1]) if ci else "unknown"
        ap(f"| {vid} | {n} | {k} | {_fmt(k / n if n else None)} | [{lo}, {hi}] "
           f"| {_fmt(hist.get(vid))} |")
    ap("")

    ap("## Repeat stability (per env seed across the 3 inference repeats)")
    ap("")
    ap("| model | seeds_with_flip | total_flips | flip_seeds |")
    ap("|---|---|---|---|")
    for vid in models:
        by_seed: dict[int, list[bool]] = {}
        for r in rows:
            if r["model_variant"] == vid and r["condition_id"] == "home" \
                    and r["valid_for_primary"]:
                by_seed.setdefault(r["env_seed"], []).append(bool(r["success"]))
        flip_seeds = [s for s, v in by_seed.items() if len(set(v)) > 1]
        flips = sum(1 for v in by_seed.values() if len(set(v)) > 1)
        ap(f"| {vid} | {len(flip_seeds)}/{len(by_seed)} | {flips} "
           f"| {sorted(flip_seeds)[:10]} |")
    ap("")

    ap("## Steps and endpoint variability")
    ap("")
    ap("| model | success steps mean±std | fail steps mean | final_dxy std (across repeats) |")
    ap("|---|---|---|---|")
    for vid in models:
        succ = [r for r in rows if r["model_variant"] == vid and r["condition_id"] == "home"
                and r["success"]]
        fail = [r for r in rows if r["model_variant"] == vid and r["condition_id"] == "home"
                and not r["success"] and r["valid_for_primary"]]
        dxy_std = float(np.std([r["final_dxy_m"] for r in rows
                                if r["model_variant"] == vid
                                and r["condition_id"] == "home"
                                and r["valid_for_primary"]])) if rows else float("nan")
        ap(f"| {vid} | {_fmt(np.mean([r['steps'] for r in succ]) if succ else None, 1)}"
           f"±{_fmt(np.std([r['steps'] for r in succ]) if succ else None, 1)} "
           f"| {_fmt(np.mean([r['steps'] for r in fail]) if fail else None, 1)} "
           f"| {_fmt(dxy_std, 4)} |")
    ap("")

    ap("## Timing (observed, not projections)")
    ap("")
    ap("| model | episodes | mean wall s/episode | policy ms/call (mean) |")
    ap("|---|---|---|---|")
    for vid, t in timing.items():
        mean_s = t["total_wall_s"] / t["episodes"] if t["episodes"] else None
        ap(f"| {vid} | {t['episodes']} | {_fmt(mean_s)} "
           f"| {_fmt(t.get('policy_ms_per_call_mean'), 1)} |")
    ap("")

    ap("## Notes and limitations")
    ap("")
    ap("- A0 reproduction deviations can arise from runtime/numerical sensitivity; "
       "episode-by-episode equality with the old CSV is NOT expected (plan T06).")
    ap("- Home anomalies trigger the technical checklist (fingerprint/normalisation/"
       "action units/reset/env version — all enforced by contract); residual "
       "differences are reported to the planner, never chased by reruns.")
    ap("- The home floor (<0.50 for any model) is a budget-saving diagnostic pause "
       "trigger, not a judgement about the research question.")
    ap("")

    report = "\n".join(lines)
    (rd / "BASELINE_REPORT.md").write_text(report, encoding="utf-8")
    return str(rd / "BASELINE_REPORT.md")


# --------------------------------------------------------------------------- #
# T07 scan extras
# --------------------------------------------------------------------------- #
def build_scan_extras(run_dir: Path, rows: list[dict], conditions: list[dict]) -> list[str]:
    """T07 additions: initial distance/orientation distribution CSV and the
    relative-to-home drop + feasibility table (returns written paths)."""
    rd = Path(run_dir)
    out: list[str] = []

    initial = []
    truth_by_key = {}
    for f in sorted((rd / "episodes").glob("*.json")):
        doc = json.loads(f.read_text(encoding="utf-8"))
        t = doc.get("initial_truth", {})
        truth_by_key[doc["key"]] = t
    for r in rows:
        t = truth_by_key.get(r["key"], {})
        bx, by = t.get("block_xy", [None, None])
        tx, ty = t.get("target_xy", [None, None])
        if bx is None:
            continue
        initial.append({
            "model_variant": r["model_variant"], "condition_id": r["condition_id"],
            "env_seed": r["env_seed"],
            "initial_dist_m": float(np.hypot(bx - tx, by - ty)),
            "initial_block_yaw_deg": float(np.degrees(t.get("block_yaw_rad", float("nan")))),
        })
    p1 = rd / "initial_state_distribution.csv"
    if initial:
        keys = sorted({k for r in initial for k in r})
        with open(p1, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(initial)
    out.append(str(p1))

    home_rates = {}
    for r in rows:
        if r["condition_id"] == "home" and r["valid_for_primary"]:
            key = r["model_variant"]
            home_rates.setdefault(key, [0, 0])
            home_rates[key][1] += 1
            home_rates[key][0] += 1 if r["success"] else 0
    home_rate = {k: v[0] / v[1] for k, v in home_rates.items() if v[1]}

    drop = []
    by_mc: dict[tuple, list[dict]] = {}
    for r in rows:
        if r["valid_for_primary"]:
            by_mc.setdefault((r["model_variant"], r["condition_id"]), []).append(r)
    cond_by_id = {c["condition_id"]: c for c in conditions}
    for (vid, cid), rs in sorted(by_mc.items()):
        c = cond_by_id.get(cid, {})
        k = sum(1 for r in rs if r["success"])
        n = len(rs)
        drop.append({
            "model_variant": vid, "condition_id": cid, "kind": c.get("kind", "?"),
            "dx_m": c.get("dx_m"), "dy_m": c.get("dy_m"),
            "rate": round(k / n, 4) if n else None,
            "home_rate": round(home_rate.get(vid), 4) if home_rate.get(vid) is not None else None,
            "drop_vs_home": (round(k / n - home_rate[vid], 4)
                             if n and home_rate.get(vid) is not None else None),
            "feasibility": c.get("feasibility", "unknown"),
            "note": "target_shift inherently changes the relative task difficulty (plan T07)",
        })
    p2 = rd / "rate_drop_vs_home.csv"
    with open(p2, "w", newline="", encoding="utf-8") as f:
        keys = ["model_variant", "condition_id", "kind", "dx_m", "dy_m", "rate",
                "home_rate", "drop_vs_home", "feasibility", "note"]
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(drop)
    out.append(str(p2))
    return out


# --------------------------------------------------------------------------- #
# T08: old-target response + alternative explanations
# --------------------------------------------------------------------------- #
def old_target_response(run_dir: Path) -> tuple[list[dict], Path]:
    """Computable endpoint-response evidence: for every target_shift episode,
    compare final block distance to the OLD target vs the SHIFTED target.

    Returns (rows, csv_path). toward_old=True means the final block position
    is closer to the old target than to the new one — evidence CONSISTENT with
    still-moving-toward-the-old-target, never proof of it.
    """
    rd = Path(run_dir)
    out = []
    for f in sorted((rd / "episodes").glob("*.json")):
        doc = json.loads(f.read_text(encoding="utf-8"))
        row = doc["row"]
        cond = doc.get("condition", {})
        if cond.get("kind") != "target_shift":
            continue
        new_target = (OLD_TARGET_XY[0] + float(cond.get("dx_m", 0.0)),
                      OLD_TARGET_XY[1] + float(cond.get("dy_m", 0.0)))
        final_block = (row["final_dx_m"] + new_target[0], row["final_dy_m"] + new_target[1])
        d_old = float(np.hypot(final_block[0] - OLD_TARGET_XY[0],
                               final_block[1] - OLD_TARGET_XY[1]))
        d_new = float(np.hypot(final_block[0] - new_target[0],
                               final_block[1] - new_target[1]))
        # alternatives from the sealed row + trace
        alternatives = []
        if row["timeout"]:
            alternatives.append("timeout")
        trace = rd / "traces" / row["trace_file"]
        max_cov = None
        moved = None
        if trace.exists():
            with np.load(trace, allow_pickle=False) as z:
                max_cov = float(np.nanmax(z["coverage"])) if len(z["coverage"]) else None
                moved = float(np.hypot(*(np.array(z["block_xy"][-1]) -
                                         np.array(z["block_xy"][0]))))
        if max_cov is not None and max_cov < ENGAGE_COVERAGE:
            alternatives.append("never_engaged_target_region")
        if moved is not None and moved < MOVE_MIN_M:
            alternatives.append("barely_moved")
        out.append({
            "model_variant": row["model_variant"], "condition_id": row["condition_id"],
            "env_seed": row["env_seed"], "dx_m": cond.get("dx_m"), "dy_m": cond.get("dy_m"),
            "final_block_x": round(final_block[0], 4), "final_block_y": round(final_block[1], 4),
            "dist_to_old_m": round(d_old, 4), "dist_to_new_m": round(d_new, 4),
            "toward_old": bool(d_new > d_old),
            "success": row["success"], "steps": row["steps"],
            "alternatives": ";".join(alternatives),
        })
    csv_path = rd / "analysis" / "old_target_response.csv"
    csv_path.parent.mkdir(exist_ok=True)
    if out:
        keys = list(out[0].keys())
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(out)
    return out, csv_path


def _rates(rows: list[dict]) -> dict:
    by: dict[tuple, list[dict]] = {}
    for r in rows:
        if r["valid_for_primary"]:
            by.setdefault((r["model_variant"], r["condition_id"]), []).append(r)
    return {k: (sum(1 for r in v if r["success"]), len(v)) for k, v in by.items()}


def four_situations(run_dir: Path, conditions: list[dict]) -> tuple[dict, Path]:
    """Plan T08 four-situation summary. Association-only grouping rules that
    are pre-registered here (descriptive thresholds, no significance claims):
      A target-only-fail & joint-stable: target rate < 0.5, joint rate >= 0.7 (same axis+delta)
      B both fail: both < 0.5
      C A2 vs Diffusion: paired exact McNemar per condition (common valid seeds)
      D small vs large shift: per axis |d|<=0.01 vs |d|>=0.04 descriptive contrast
    """
    rd = Path(run_dir)
    rows = []
    with open(rd / "episodes.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            r["success"] = r["success"] == "True"
            r["valid_for_primary"] = r["valid_for_primary"] == "True"
            r["env_seed"] = int(r["env_seed"])
            rows.append(r)
    rates = _rates(rows)
    cond_by_id = {c["condition_id"]: c for c in conditions}

    A, B = [], []
    for cid_t, c in cond_by_id.items():
        if c["kind"] != "target_shift" or c["condition_id"] == "home":
            continue
        axis = "x" if (c.get("dy_m") or 0) == 0 else "y"
        delta = abs(c["dx_m"] if axis == "x" else c["dy_m"])
        # the joint_shift counterpart shares the EXACT signed delta vector
        partner = next((j for j in cond_by_id.values()
                        if j["kind"] == "joint_shift"
                        and float(j.get("dx_m", 0.0)) == float(c.get("dx_m", 0.0))
                        and float(j.get("dy_m", 0.0)) == float(c.get("dy_m", 0.0))), None)
        for vid in sorted({r["model_variant"] for r in rows}):
            kt, nt = rates.get((vid, cid_t), (0, 0))
            rt = kt / nt if nt else None
            if partner is None or not nt:
                continue
            kj, nj = rates.get((vid, partner["condition_id"]), (0, 0))
            rj = kj / nj if nj else None
            entry = {"model_variant": vid, "axis": axis, "delta_m": delta,
                     "target_condition": cid_t, "joint_condition": partner["condition_id"],
                     "target_rate": rt, "joint_rate": rj}
            if rt is not None and rj is not None:
                if rt < 0.5 and rj >= 0.7:
                    A.append(entry)
                elif rt < 0.5 and rj < 0.5:
                    B.append(entry)

    # C: A2 vs Diffusion paired per condition
    from spatial.inventory import paired_2x2
    from spatial.metrics import exact_mcnemar_p
    C = []
    vids = sorted({r["model_variant"] for r in rows})
    if len(vids) >= 2:
        for cid in sorted({r["condition_id"] for r in rows}):
            s = {}
            for vid in vids[:2]:
                s[vid] = {r["env_seed"]: {"success": "1" if r["success"] else "0",
                                          "valid_for_primary":
                                          "1" if r["valid_for_primary"] else "0"}
                          for r in rows if r["model_variant"] == vid and r["condition_id"] == cid}
            t = paired_2x2(s[vids[0]], s[vids[1]])
            C.append({"condition_id": cid,
                      "pair": f"{vids[0]} vs {vids[1]}",
                      "n_common_valid": t["n_common_valid"],
                      "both": t["both"], f"{vids[0]}_only": t["a_only"],
                      f"{vids[1]}_only": t["b_only"], "neither": t["neither"],
                      "mcnemar_p": exact_mcnemar_p(t["a_only"], t["b_only"])
                      if t["n_common_valid"] else None})

    # D: small vs large per axis
    D = []
    for vid in sorted({r["model_variant"] for r in rows}):
        for kind in ("target_shift", "joint_shift"):
            for axis in ("x", "y"):
                small_k = small_n = large_k = large_n = 0
                for cid, c in cond_by_id.items():
                    if c["kind"] != kind:
                        continue
                    # dy==0 marks an x-axis condition; otherwise y-axis
                    d = abs(c["dx_m"] if (c.get("dy_m") or 0) == 0 else c["dy_m"])
                    k, n = rates.get((vid, cid), (0, 0))
                    if not n:
                        continue
                    if 0 < d <= 0.01:
                        small_k += k
                        small_n += n
                    elif d >= 0.04:
                        large_k += k
                        large_n += n
                if small_n and large_n:
                    D.append({"model_variant": vid, "kind": kind, "axis": axis,
                              "small_rate": round(small_k / small_n, 4), "small_n": small_n,
                              "large_rate": round(large_k / large_n, 4), "large_n": large_n})

    payload = {"A_target_only_fail_joint_stable": A, "B_both_fail": B,
               "C_a2_vs_diffusion_paired": C, "D_small_vs_large": D}
    csv_path = rd / "analysis" / "four_situations.json"
    csv_path.parent.mkdir(exist_ok=True)
    csv_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return payload, csv_path


# --------------------------------------------------------------------------- #
# T08: G2 packet
# --------------------------------------------------------------------------- #
def build_g2_packet(t07_run_dir: Path, t06_run_dir: Path | None, output_dir: Path) -> Path:
    """G2_REVIEW_PACKET.md from sealed T07 (and optional T06) evidence.
    Answers, with evidence only: strongest bottleneck, indistinguishable
    explanations, and the evidence split between T09 (data coverage) and
    T10 (representation). The decision itself belongs to the planner."""
    rd = Path(t07_run_dir)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    gate = json.loads((rd / "gate_report.json").read_text(encoding="utf-8"))
    conditions = json.loads((rd / "conditions.json").read_text(encoding="utf-8"))["conditions"]
    resp, resp_csv = old_target_response(Path(t07_run_dir))
    situations, sit_json = four_situations(Path(t07_run_dir), conditions)

    summary = _read_csv(rd / "analysis" / "summary_by_condition.csv")
    toward_old = [r for r in resp if r["toward_old"] and not r["success"]]

    lines = []
    ap = lines.append
    ap("# G2_REVIEW_PACKET — 空间扫描解释与确认设计")
    ap("")
    ap(f"- Generated: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}")
    ap(f"- T07 run: {rd}")
    ap(f"- T07 gate: {gate['verdict']} (counts={gate['counts']})")
    if t06_run_dir:
        ap(f"- T06 run: {t06_run_dir}")
    ap("")
    ap("## 最有证据的瓶颈（关联，非因果）")
    ap("")
    for name, entries in situations.items():
        ap(f"### {name}")
        if entries:
            for e in entries[:12]:
                ap(f"- {json.dumps(e, ensure_ascii=False)}")
        else:
            ap("- （本 run 数据中无符合该分组规则的条件组合）")
        ap("")
    ap("## “仍向旧目标移动”终点响应证据")
    ap("")
    n_fail = len([r for r in resp if not r["success"]])
    ap(f"- target_shift 失败集 {len(toward_old)}/{n_fail} 终点更接近旧目标而非新目标"
       f"（原始值见 `{resp_csv.name}`；toward_old 仅是与假设一致的证据，不是证明）")
    alts: dict[str, int] = {}
    for r in resp:
        for a in (r["alternatives"].split(";") if r["alternatives"] else []):
            if a:
                alts[a] = alts.get(a, 0) + 1
    ap(f"- 替代解释计数：{alts or 'none recorded'}")
    ap("")
    ap("## 尚无法区分的解释")
    ap("")
    ap("- 旧目标吸引（表示问题）vs 新目标不可达/更难（任务难度）vs 执行噪声："
       "target_shift 与 joint_shift 的差值部分控制了任务难度，但表示与执行因素"
       "在本设计下不能分离。")
    ap("- 可行性：除 home 外全部条件 expert 证据为 unknown，零成功不能归因于模型。")
    ap("")
    ap("## T09（数据覆盖） vs T10（表示干预）的证据拆分")
    ap("")
    ap("- 若 joint_shift 稳而 target_shift 失败 → 偏向数据覆盖（T09）：模型对绝对"
       "目标位置敏感，扩大目标位置分布可能直接有效。")
    ap("- 若 joint_shift 同样退化 → 偏向表示/执行（T10）：问题不在目标位置分布，"
       "而在平移等变能力本身。")
    ap("- 实际分组结果见上文 four_situations；最终选择由规划者冻结。")
    ap("")
    ap("## 文献")
    ap("")
    ap("- 外部 AI 文献报告：**未收到**（占位空缺；本包不做创新性声明）。")
    ap("")
    ap("## 证据文件")
    ap("")
    ap(f"- summary: `{rd / 'analysis' / 'summary_by_condition.csv'}`")
    ap(f"- four situations: `{sit_json}`")
    ap(f"- old-target response: `{resp_csv}`")
    ap(f"- gate: `{rd / 'gate_report.json'}`")
    ap("")
    ap("## G2 停止声明")
    ap("")
    ap("- 本包在 G2 停止：不训练、不采集、不把“需要新示范”写成已采集完成。")
    ap("- 确认集（每轴最接近 tau 的点及相邻点、同距离取小位移）已由 "
      "confirmation_design 从本 run 冻结，见 G2 包附件；确认运行使用 33000—33099 "
      "新 seed，且必须等待规划者的主比较/多重比较/预算冻结票。")

    packet = out / "G2_REVIEW_PACKET.md"
    packet.write_text("\n".join(lines), encoding="utf-8")
    return packet
