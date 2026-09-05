"""T08 confirmation-set design (plan section 7-T08).

Pre-registered selection rule, applied to the SEALED T07 exploration results:
  - for each axis (x, y) and each model, pick the target_shift delta whose
    success rate is CLOSEST to tau=0.80; ties resolve to the SMALLER |delta|;
  - include the adjacent available deltas on that axis (next smaller and next
    larger magnitude) as neighbouring context points;
  - the union of selected condition ids is frozen (JSON + SHA256) BEFORE any
    confirmation episode runs; confirmation uses NEW seeds 33000-33099 and
    never writes back into the exploration results;
  - the repeat count / primary comparison / multiplicity handling / budget
    are NOT decided here — the planner freezes them at G2.
"""

from __future__ import annotations

import csv
import hashlib
import json
import time
from pathlib import Path

from spatial.isolation import NEW_ROOT

TAU = 0.80


def select_confirmation_points(summary_csv: Path, conditions: list[dict],
                               tau: float = TAU) -> dict:
    """Apply the pre-registered rule to an analysis summary_by_condition.csv.

    ``conditions`` is the sealed run's condition table (id -> dx_m/dy_m), used
    for exact deltas instead of re-parsing id strings. Returns the frozen-
    selection payload (condition ids, per-model nearest points, neighbours,
    and the rule text).
    """
    delta_of = {}
    for c in conditions:
        if c["kind"] != "target_shift":
            continue
        delta_of[c["condition_id"]] = abs(c["dx_m"] if (c.get("dy_m") or 0) == 0
                                          else c["dy_m"])

    rows = []
    with open(summary_csv, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r["kind"] != "target_shift" or r["condition_id"] == "home" \
                    or r["condition_id"] not in delta_of:
                continue
            rate = r["rate"]
            rows.append({
                "model_variant": r["model_variant"],
                "condition_id": r["condition_id"],
                "axis": "x" if r["condition_id"].startswith("target_x") else "y",
                "delta_m": delta_of[r["condition_id"]],
                "rate": float(rate) if rate not in ("", "None") else None,
                "n_valid": int(r["n_valid"]) if r["n_valid"] else 0,
                "label": r.get("label", "unknown"),
            })

    selection = {"x": {}, "y": {}}
    for model in sorted({r["model_variant"] for r in rows}):
        for axis in ("x", "y"):
            pts = [r for r in rows if r["model_variant"] == model
                   and r["axis"] == axis and r["rate"] is not None and r["n_valid"] > 0]
            if not pts:
                selection[axis][model] = {"nearest": None,
                                          "note": "no measurable point on this axis"}
                continue
            pts_sorted = sorted(pts, key=lambda r: (r["delta_m"],))
            # round the tau distance before comparing: float noise between
            # e.g. 0.75/0.85 and 0.80 must not decide the tie — |delta| does
            nearest = min(pts_sorted,
                          key=lambda r: (round(abs(r["rate"] - tau), 9), r["delta_m"]))
            idx = pts_sorted.index(nearest)
            neighbours = [pts_sorted[i]["condition_id"] for i in (idx - 1, idx + 1)
                          if 0 <= i < len(pts_sorted) and i != idx]
            selection[axis][model] = {
                "nearest": nearest["condition_id"],
                "nearest_rate": nearest["rate"],
                "neighbours": neighbours,
            }

    selected_ids = sorted({v["nearest"] for axis in selection.values()
                           for v in axis.values() if v.get("nearest")}
                          | {n for axis in selection.values() for v in axis.values()
                             for n in v.get("neighbours", [])})
    return {
        "schema_version": 1,
        "rule": ("per axis and model: target_shift point with rate closest to tau=0.80, "
                 "ties to smaller |delta|; plus the adjacent available deltas on that axis"),
        "tau": tau,
        "selection": selection,
        "selected_condition_ids": selected_ids,
        "confirmation_note": ("confirmation runs use NEW env seeds 33000-33099 and never "
                              "write back into the exploration run; repeat count, primary "
                              "comparison, multiplicity handling and budget are frozen by "
                              "the planner at G2, not by this tool"),
        "exploration_summary": str(summary_csv),
    }


def select_and_freeze(summary_csv: Path, conditions: list[dict], output_dir: Path,
                      tau: float = TAU) -> Path:
    """Freeze the selection: write JSON + SHA256 sidecar into output_dir
    (refuses to overwrite an existing frozen selection with different content)."""
    payload = select_confirmation_points(summary_csv, conditions, tau)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "confirmation_selection.json"
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        provenance = {"exploration_summary", "frozen_at_utc"}
        new_core = {k: v for k, v in payload.items() if k not in provenance}
        old_core = {k: v for k, v in existing.items() if k not in provenance}
        if new_core == old_core:
            return path
        raise FileExistsError(
            f"frozen confirmation selection already exists at {path} with different "
            f"content; freezing is one-way (plan T08: 选择记录冻结)")
    payload["frozen_at_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    body = json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True)
    path.write_bytes(body.encode("utf-8"))  # bytes: digest must survive Windows newline handling
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    (out / "confirmation_selection.sha256").write_text(digest, encoding="utf-8")
    return path
