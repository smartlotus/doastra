"""Deterministic generation of the fixed V1 condition set (plan section 4.1).

Pure stdlib, no RNG anywhere: the 26 conditions are constants, so building
them cannot perturb Python/NumPy global RNG state. Units are metres; angles
are not used here (orientation/camera fixed in V1).

Condition table (1 + 12 + 12 + 1 = 26):
- home:                delta (0, 0)
- target_shift:        only the target sign moves by delta
- joint_shift:         target sign AND block move by delta (arm start pose
                       unchanged; NOT a full-system translation — reports must
                       say so)
- historical anchor:   target_shift delta (-0.0517, 0) = the demo target probe
- delta set:           (+-.01,0) (-.01,0) (+.02,0) (-.02,0) (+.04,0) (-.04,0)
                       and the same six with (0, +-...)
"""

from __future__ import annotations

import hashlib
import json
import math

BUILTIN_SET_ID = "v1_26"
BUILTIN_SET_ID_V2 = "v2_38"  # plan amendment 2.1: v1_26 + 12 object_shift points

# Canonical order from plan 4.1: x-deltas first (positive then negative per
# magnitude), then y-deltas; the anchor is appended last.
V1_DELTAS_M: list[tuple[float, float]] = [
    (0.01, 0.0), (-0.01, 0.0),
    (0.02, 0.0), (-0.02, 0.0),
    (0.04, 0.0), (-0.04, 0.0),
    (0.0, 0.01), (0.0, -0.01),
    (0.0, 0.02), (0.0, -0.02),
    (0.0, 0.04), (0.0, -0.04),
]
V1_ANCHOR_DELTA_M: tuple[float, float] = (-0.0517, 0.0)


def _signed_code(value_m: float) -> str:
    """Sign + fixed-precision mm code: 0.02 -> 'p020', -0.02 -> 'm020',
    -0.0517 -> 'm0517'. Whole millimetres use 3 digits; sub-millimetre
    precision uses 4 digits with the tenth encoded, so distinct magnitudes
    can never collide into the same id."""
    sign = "p" if value_m > 0 else "m"
    mm = round(abs(value_m) * 1000.0, 1)
    if mm == int(mm):
        return sign + f"{int(mm):03d}"
    return sign + f"{mm:.1f}".replace(".", "").zfill(4)


def build_v1_conditions() -> list[dict]:
    """The fixed 26-condition V1 table, in canonical construction order."""
    rows: list[dict] = [
        {"condition_id": "home", "kind": "home", "dx_m": 0.0, "dy_m": 0.0}
    ]
    for dx, dy in V1_DELTAS_M:
        axis = "x" if dy == 0.0 else "y"
        value = dx if axis == "x" else dy
        rows.append({
            "condition_id": f"target_{axis}_{_signed_code(value)}",
            "kind": "target_shift",
            "dx_m": dx,
            "dy_m": dy,
        })
    for dx, dy in V1_DELTAS_M:
        axis = "x" if dy == 0.0 else "y"
        value = dx if axis == "x" else dy
        rows.append({
            "condition_id": f"joint_{axis}_{_signed_code(value)}",
            "kind": "joint_shift",
            "dx_m": dx,
            "dy_m": dy,
        })
    dx, dy = V1_ANCHOR_DELTA_M
    rows.append({
        "condition_id": f"target_x_{_signed_code(dx)}",
        "kind": "target_shift",
        "dx_m": dx,
        "dy_m": dy,
    })

    ids = [r["condition_id"] for r in rows]
    if len(set(ids)) != len(ids):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise ValueError(f"condition id collision from float formatting: {dupes}")
    return rows


def build_v2_conditions() -> list[dict]:
    """Plan amendment 2.1: the fixed 38-condition V2 table = the untouched V1
    26 conditions + 12 object_shift points (ONLY the block's initial xy moves;
    target/robot/camera unchanged). Object offsets may change reachability,
    occlusion and contact paths — reports must not claim a single visual
    factor was isolated."""
    rows = build_v1_conditions()
    for dx, dy in V1_DELTAS_M:
        axis = "x" if dy == 0.0 else "y"
        value = dx if axis == "x" else dy
        rows.append({
            "condition_id": f"object_{axis}_{_signed_code(value)}",
            "kind": "object_shift",
            "dx_m": dx,
            "dy_m": dy,
        })
    ids = [r["condition_id"] for r in rows]
    if len(set(ids)) != len(ids):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise ValueError(f"condition id collision in v2 set: {dupes}")
    return rows


def conditions_hash(rows: list[dict]) -> str:
    """Stable SHA256 over the canonical JSON of the condition rows."""
    canonical = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _light_check_row(row: dict) -> None:
    """Minimal structural check inside conditions.py (no import of contracts,
    keeping the dependency direction contracts -> conditions one-way)."""
    for field in ("condition_id", "kind", "dx_m", "dy_m"):
        if field not in row:
            raise ValueError(f"condition row missing field {field}: {row!r}")
    if not isinstance(row["condition_id"], str) or not row["condition_id"]:
        raise ValueError(f"condition_id must be a non-empty string: {row!r}")
    if row["kind"] not in ("home", "target_shift", "joint_shift", "object_shift"):
        raise ValueError(f"condition kind not allowed: {row['kind']!r}")
    for field in ("dx_m", "dy_m"):
        v = row[field]
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            raise ValueError(f"{field} must be a finite number (metres): {row!r}")
    is_home = row["dx_m"] == 0.0 and row["dy_m"] == 0.0
    if is_home != (row["kind"] == "home"):
        raise ValueError(
            f"condition {row['condition_id']!r}: kind {row['kind']!r} must have "
            "delta (0,0) iff kind == 'home'")


def build_conditions(spec: dict) -> list[dict]:
    """Expand spec['condition_specs'] into the condition row list.

    Accepts {"builtin": "v1_26"|"v2_38", "select": [ids...]} (select optional,
    order-preserving subset; v1_26 semantics never change) or an explicit list
    of condition rows. Ids stay unique; NaN/inf deltas and collisions are hard
    errors.
    """
    cs = spec.get("condition_specs")
    if isinstance(cs, dict):
        builtin = cs.get("builtin")
        if builtin == BUILTIN_SET_ID:
            rows = build_v1_conditions()
        elif builtin == BUILTIN_SET_ID_V2:
            rows = build_v2_conditions()
        else:
            raise ValueError(
                f"condition_specs.builtin: unknown builtin set {builtin!r}; "
                f"only {BUILTIN_SET_ID!r} and {BUILTIN_SET_ID_V2!r} are defined")
        select = cs.get("select")
        if select is None:
            return rows
        if not isinstance(select, list) or not select or \
                not all(isinstance(s, str) for s in select):
            raise ValueError(f"condition_specs.select must be a list of condition ids: {select!r}")
        by_id = {r["condition_id"]: r for r in rows}
        missing = [s for s in select if s not in by_id]
        if missing:
            raise ValueError(f"condition_specs.select: unknown condition ids {missing}")
        if len(set(select)) != len(select):
            raise ValueError(f"condition_specs.select: duplicate ids in {select}")
        return [by_id[s] for s in select]
    if isinstance(cs, list):
        rows = []
        seen: set[str] = set()
        for row in cs:
            _light_check_row(row)
            if row["condition_id"] in seen:
                raise ValueError(
                    f"condition_specs: duplicate condition_id {row['condition_id']!r}")
            seen.add(row["condition_id"])
            rows.append({
                "condition_id": row["condition_id"],
                "kind": row["kind"],
                "dx_m": float(row["dx_m"]),
                "dy_m": float(row["dy_m"]),
            })
        return rows
    raise ValueError(
        f"condition_specs must be a dict with builtin={BUILTIN_SET_ID!r} or a list of "
        f"condition rows; got {type(cs).__name__}")
