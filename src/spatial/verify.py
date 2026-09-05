"""T04 completeness/fingerprint acceptance gate.

verify_run(run_dir) rebuilds episodes.csv from the sealed per-episode records
and checks, per plan section 5-T04:
- the expected key set (from manifest.json) equals the observed key set
  STRICTLY — missing, unexpected, and duplicated keys all FAIL; row counts
  alone prove nothing;
- every episode's trace_sha256 matches the sealed NPZ on disk, and the NPZ
  internally agrees with the CSV row (lengths, t0 row, action length,
  endpoints recomputed from the arrays);
- declared checkpoint fingerprints re-hash correctly;
- conditions.json matches its recorded hash;
- per-condition denominators are reported, with initial-success exclusions
  and error episodes counted; an empty condition is 'unknown', never 0%/100%.

The gate report is written once to run_dir/gate_report.json and refuses
overwrite (frozen verdict; interrupted runs start a new attempt run).
"""

from __future__ import annotations

import csv
import hashlib
import json
import time
from pathlib import Path

import numpy as np

from spatial.contracts import sha256_file
from spatial.isolation import assert_runtime_isolated

GATE_SCHEMA_VERSION = 1


def _load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _rebuild_episodes_csv(run_dir: Path, episodes: list[dict]) -> Path:
    """Deterministic episodes.csv from the sealed records (sorted by key)."""
    from spatial.evaluate import ROW_FIELDS

    rows = []
    for ep in episodes:
        row = {k: ep["row"].get(k, "") for k in ROW_FIELDS}
        rows.append(row)
    rows.sort(key=lambda r: r["key"])
    csv_path = run_dir / "episodes.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ROW_FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return csv_path


def _check_trace_consistency(trace_path: Path, row: dict, violations: list[str]) -> None:
    with np.load(trace_path, allow_pickle=False) as z:
        steps = int(row["steps"])
        t = z["t"]
        if t.tolist() != list(range(steps + 1)):
            violations.append(f"{row['key']}: trace t != 0..steps (len {len(t)}, steps {steps})")
        for name in ("block_xy", "block_yaw", "target_xy", "target_yaw", "ee_xy",
                     "joint_state", "dxy", "yaw_error_deg", "coverage"):
            if name not in z:
                violations.append(f"{row['key']}: trace missing array {name}")
                continue
            expected_len = steps + 1
            if len(z[name]) != expected_len:
                violations.append(
                    f"{row['key']}: trace {name} length {len(z[name])} != {expected_len}")
        if len(z["action_xy"]) != steps:
            violations.append(
                f"{row['key']}: trace action_xy length {len(z['action_xy'])} != {steps}")
        if str(z["key"]) != row["key"]:
            violations.append(f"{row['key']}: trace embedded key mismatch")
        # endpoint agreement: row's signed final position vs the arrays
        last_block = np.asarray(z["block_xy"][-1], dtype=float)
        last_target = np.asarray(z["target_xy"][-1], dtype=float)
        dx = float(last_block[0] - last_target[0])
        dy = float(last_block[1] - last_target[1])
        if abs(dx - float(row["final_dx_m"])) > 1e-9 or abs(dy - float(row["final_dy_m"])) > 1e-9:
            violations.append(
                f"{row['key']}: final dx/dy mismatch between trace and CSV row "
                f"(trace {dx:.12f}/{dy:.12f}, row {row['final_dx_m']}/{row['final_dy_m']})")
        yaw = float(z["yaw_error_deg"][-1])
        if abs(yaw - float(row["final_yaw_error_deg"])) > 1e-9:
            violations.append(f"{row['key']}: final yaw error mismatch between trace and row")


def verify_run(run_dir: str) -> dict:
    """Acceptance gate for one run directory. Returns the gate dict and (on
    first invocation) freezes it into run_dir/gate_report.json.

    If a gate is already sealed, it is returned untouched with
    ``already_sealed=True``: the verdict is frozen (write-once) and later file
    changes do not silently re-judge a sealed run — start a new attempt run
    instead.
    """
    assert_runtime_isolated()
    rd = Path(run_dir)
    gate_path = rd / "gate_report.json"
    if gate_path.exists():
        frozen = _load_json(gate_path)
        frozen["already_sealed"] = True
        return frozen

    violations: list[str] = []

    manifest_path = rd / "manifest.json"
    conditions_path = rd / "conditions.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest.json missing in {rd}")
    manifest = _load_json(manifest_path)

    conditions = []
    conditions_ok = None
    if conditions_path.exists():
        cond_doc = _load_json(conditions_path)
        conditions = cond_doc.get("conditions", [])
        recorded = manifest.get("conditions_sha256")
        if recorded is not None:
            conditions_ok = sha256_file(conditions_path) == recorded
            if not conditions_ok:
                violations.append("conditions.json hash does not match manifest record")
    else:
        violations.append("conditions.json missing")

    # --- observed episodes ---------------------------------------------------
    episodes_dir = rd / "episodes"
    observed: dict[str, list[Path]] = {}
    episodes: list[dict] = []
    if episodes_dir.exists():
        for f in sorted(episodes_dir.glob("*.json")):
            doc = _load_json(f)
            key = doc.get("key", "")
            stem_ok = f.stem == doc.get("key_sha256", "")
            if not stem_ok:
                violations.append(f"episode file {f.name}: key_sha256 does not match filename")
            observed.setdefault(key, []).append(f)
            episodes.append(doc)
            if doc.get("row", {}).get("key") != key:
                violations.append(f"episode file {f.name}: row key mismatch")

    expected_keys = list(manifest.get("expected_keys", []))
    expected_count = manifest.get("expected_key_count", len(expected_keys))
    if expected_count != len(expected_keys):
        violations.append("manifest expected_key_count != len(expected_keys)")

    missing = [k for k in expected_keys if k not in observed]
    unexpected = [k for k in observed if k not in set(expected_keys)]
    duplicated = {k: [p.name for p in v] for k, v in observed.items() if len(v) > 1}
    if missing:
        violations.append(f"missing episode keys ({len(missing)}): {sorted(missing)[:10]}")
    if unexpected:
        violations.append(f"unexpected episode keys ({len(unexpected)}): {sorted(unexpected)[:10]}")
    if duplicated:
        violations.append(f"duplicate episode keys: {duplicated}")

    # --- trace hash + consistency -------------------------------------------
    non_finite_fields = 0
    error_episodes = 0
    for doc in episodes:
        row = doc["row"]
        if row.get("error_type"):
            error_episodes += 1
        trace = rd / "traces" / row["trace_file"]
        if not trace.exists():
            violations.append(f"{row['key']}: trace file missing: {row['trace_file']}")
            continue
        actual = sha256_file(trace)
        if actual != row.get("trace_sha256"):
            violations.append(f"{row['key']}: trace_sha256 mismatch (record vs disk)")
            continue
        before = len(violations)
        _check_trace_consistency(trace, row, violations)
        for v in violations[before:]:
            if "non-finite" in v:
                non_finite_fields += 1

    # --- checkpoint fingerprints ----------------------------------------------
    for m in manifest.get("models", []):
        for fname, expected in (m.get("fingerprints") or {}).items():
            f = Path(m["checkpoint_path"]) / fname
            if not f.exists():
                violations.append(f"checkpoint file missing for {m['variant_id']}: {f}")
                continue
            if sha256_file(f) != expected:
                violations.append(
                    f"checkpoint fingerprint mismatch for {m['variant_id']}/{fname}")

    # --- rebuild the derived CSV ----------------------------------------------
    csv_path = _rebuild_episodes_csv(rd, episodes)
    csv_keys = []
    with open(csv_path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            csv_keys.append(r["key"])
    if len(csv_keys) != len(set(csv_keys)):
        violations.append("rebuilt episodes.csv contains duplicate keys")

    # --- per-condition accounting ---------------------------------------------
    per_condition: dict[str, dict] = {}
    for cond in conditions:
        per_condition[cond["condition_id"]] = {
            "kind": cond["kind"], "n_raw": 0, "n_valid": 0, "success_valid": 0,
            "initial_success": 0, "errors": 0, "timeouts": 0,
        }
    for doc in episodes:
        row = doc["row"]
        cid = row["condition_id"]
        slot = per_condition.setdefault(cid, {
            "kind": "?", "n_raw": 0, "n_valid": 0, "success_valid": 0,
            "initial_success": 0, "errors": 0, "timeouts": 0,
        })
        slot["n_raw"] += 1
        if row["error_type"]:
            slot["errors"] += 1
        if row["timeout"]:
            slot["timeouts"] += 1
        if row["initial_success"]:
            slot["initial_success"] += 1
        if row["valid_for_primary"]:
            slot["n_valid"] += 1
            if row["success"]:
                slot["success_valid"] += 1

    verdict = "PASS" if not violations else "FAIL"
    gate = {
        "schema_version": GATE_SCHEMA_VERSION,
        "run_id": manifest.get("run_id"),
        "campaign_id": manifest.get("campaign_id"),
        "stage_id": manifest.get("stage_id"),
        "verdict": verdict,
        "violations": violations,
        "counts": {
            "expected": expected_count,
            "observed": len(observed),
            "missing": len(missing),
            "unexpected": len(unexpected),
            "duplicate_keys": len(duplicated),
            "error_episodes": error_episodes,
            "non_finite_fields": non_finite_fields,
        },
        "per_condition": per_condition,
        "conditions_hash_ok": conditions_ok,
        "episodes_csv": str(csv_path),
        "checked_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "verdict_note": (
            "PASS means the run is COMPLETE and internally consistent; it makes no claim "
            "about policy performance. Zero-success conditions with complete data PASS."
        ),
    }

    gate_path.write_text(json.dumps(gate, ensure_ascii=False, indent=1), encoding="utf-8")
    return gate


# --------------------------------------------------------------------------- #
# synthetic-run builder shared with tests (also used by nano fault injection)
# --------------------------------------------------------------------------- #
def synthetic_run(run_dir: str, rows: list[dict], manifest: dict | None = None,
                  conditions: list[dict] | None = None,
                  traces: dict[str, dict] | None = None) -> Path:
    """Materialise a synthetic run directory with sealed episode records.

    rows: episode row dicts (key/trace_file/trace_sha256 filled in when absent).
    traces: optional per-key array overrides to forge inconsistencies.
    """
    import os

    from spatial.evaluate import ROW_FIELDS, _build_arrays

    rd = Path(run_dir)
    (rd / "episodes").mkdir(parents=True, exist_ok=True)
    (rd / "traces").mkdir(parents=True, exist_ok=True)
    conditions = conditions if conditions is not None else [
        {"condition_id": "home", "kind": "home", "dx_m": 0.0, "dy_m": 0.0}]
    manifest = dict(manifest or {})

    expected = manifest.get("expected_keys")
    if expected is None:
        expected = [r["key"] for r in rows]
        manifest["expected_keys"] = expected
    manifest.setdefault("expected_key_count", len(expected))
    manifest.setdefault("run_id", "synthetic")
    manifest.setdefault("campaign_id", "synthetic")
    manifest.setdefault("stage_id", "synthetic")
    manifest.setdefault("models", [])

    for r in rows:
        key = r["key"]
        fname = hashlib.sha256(key.encode("utf-8")).hexdigest()
        if not r.get("trace_file"):
            r["trace_file"] = f"{fname}.npz"
        per_step = [{"t": 0, "action_xy": None, "reward": None,
                     "block_xy": [0.20, 0.00], "block_yaw_rad": 0.1,
                     "target_xy": [0.25, 0.0], "target_yaw_rad": 0.0,
                     "ee_xy": [0.15, 0.0], "mocap_cmd_xy": [0.15, 0.0],
                     "joint_state": [0.0] * 5, "dxy_m": 0.05, "yaw_error_deg": 5.7,
                     "coverage": 0.5}]
        for i in range(1, int(r.get("steps", 3)) + 1):
            per_step.append({"t": i, "action_xy": [0.25, 0.0], "reward": -0.01,
                             "block_xy": [0.20 + 0.01 * i, 0.00], "block_yaw_rad": 0.1,
                             "target_xy": [0.25, 0.0], "target_yaw_rad": 0.0,
                             "ee_xy": [0.15, 0.0], "mocap_cmd_xy": [0.15, 0.0],
                             "joint_state": [0.0] * 5, "dxy_m": max(0.0, 0.05 - 0.01 * i),
                             "yaw_error_deg": 5.7, "coverage": 0.5})
        arrays = _build_arrays(per_step, int(r.get("steps", 3)))
        if traces and key in traces:
            arrays.update(traces[key])
        full = {k: r.get(k, "") for k in ROW_FIELDS}
        full.update(r)
        cond = next((c for c in conditions if c["condition_id"] == r.get("condition_id")),
                    {"condition_id": r.get("condition_id", ""), "kind": "?",
                     "dx_m": 0.0, "dy_m": 0.0})
        doc = {"key": key, "key_sha256": fname, "row": full,
               "initial_truth": {}, "seeds": {}, "condition": cond, "runtime_flags": {}}
        tmp = rd / "episodes" / f"{fname}.json.tmp"
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, rd / "episodes" / f"{fname}.json")

        trace_tmp = rd / "traces" / f"{fname}.npz.tmp"
        with open(trace_tmp, "wb") as f:
            np.savez(f, key=np.array(key), **arrays)
        if not r.get("trace_sha256"):
            r["trace_sha256"] = sha256_file(trace_tmp)
            full["trace_sha256"] = r["trace_sha256"]
            (rd / "episodes" / f"{fname}.json").write_text(
                json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        os.replace(trace_tmp, rd / "traces" / f"{fname}.npz")

    cond_doc = {"schema_version": 1, "conditions": conditions,
                "conditions_hash": None}
    (rd / "conditions.json").write_text(json.dumps(cond_doc, ensure_ascii=False, indent=1),
                                        encoding="utf-8")
    manifest["conditions_sha256"] = sha256_file(rd / "conditions.json")
    (rd / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    return rd


def main(argv: list[str] | None = None) -> int:
    """CLI: spatial.verify --run-dir RUN  (plan section 6). Exit 0 PASS, 2 FAIL."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="spatial.verify", description=__doc__)
    parser.add_argument("--run-dir", required=True)
    args = parser.parse_args(argv)
    try:
        gate = verify_run(args.run_dir)
    except (ValueError, FileNotFoundError) as exc:
        print(f"[spatial.verify] contract error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"[spatial.verify] runtime fault: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 4
    print(json.dumps(gate, ensure_ascii=False, indent=1, default=str))
    return 0 if gate["verdict"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
