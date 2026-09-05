"""Metrics: full 0-180 deg yaw error, pose predicate, Wilson intervals, and
exact paired statistics (plan sections 1/4.3).

The historical helper returns a FOLDED dyaw = min(180-e, e); every new
record uses the complete error. The old boolean `ok` used the full error, so
the new predicate must agree with it exactly (cross-checked in tests and at
runtime by env_adapter).
"""

from __future__ import annotations

import math

import numpy as np

Z_95 = 1.959963984540054  # two-sided 95% normal quantile

SIGN_SITE = "T_sign_anchor"
BLOCK_SITE = "T_block_anchor"


def full_yaw_error_deg(yaw_a_rad: float, yaw_b_rad: float) -> float:
    """Shortest-rotation absolute yaw error in [0, 180] degrees.

    Uses atan2(sin(d), cos(d)) so 180 deg never folds to 0 deg.
    """
    d = float(yaw_a_rad) - float(yaw_b_rad)
    wrapped = math.atan2(math.sin(d), math.cos(d))
    return abs(math.degrees(wrapped))


def fold_yaw_error_deg(err_full_deg: float) -> float:
    """The historical helper's folded value min(180-e, e) — kept ONLY for
    cross-checking old columns; never use it as the recorded error."""
    e = float(err_full_deg)
    return min(180.0 - e, e)


def body_yaw_rad(data, body_id: int) -> float:
    """Physical yaw from a body's rotation matrix: atan2(R10, R00)."""
    xmat = np.asarray(data.xmat[body_id]).reshape(3, 3)
    return float(np.arctan2(xmat[1, 0], xmat[0, 0]))


def pose_match(model, data, pos_tol_m: float = 0.015, yaw_tol_deg: float = 5.0,
               sign_site: str = SIGN_SITE, block_site: str = BLOCK_SITE) -> dict:
    """New predicate: full 0-180 deg yaw error, block-vs-sign anchors.

    Returns ok / dxy_m / yaw_err_deg / yaw_err_folded_deg (the folded value is
    recorded for cross-checking the historical column only). Same success
    boolean semantics as helper.check_xy_pose_match, which is called by the
    caller for the cross-check.
    """
    import mujoco  # noqa: PLC0415 - deliberate late import (isolation-checked upstream)

    sign_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, sign_site)
    block_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, block_site)
    if sign_id < 0 or block_id < 0:
        raise ValueError(f"anchor site missing in model: {sign_site}/{block_site}")
    pa = np.asarray(data.site_xpos[sign_id])[:2]
    pb = np.asarray(data.site_xpos[block_id])[:2]
    dxy = float(np.linalg.norm(pa - pb))

    sign_body = int(model.site_bodyid[sign_id])
    block_body = int(model.site_bodyid[block_id])
    yaw_err = full_yaw_error_deg(body_yaw_rad(data, sign_body), body_yaw_rad(data, block_body))
    ok = (dxy <= pos_tol_m) and (yaw_err <= yaw_tol_deg)
    return {
        "ok": bool(ok),
        "dxy_m": dxy,
        "yaw_err_deg": yaw_err,
        "yaw_err_folded_deg": fold_yaw_error_deg(yaw_err),
    }


def wilson_interval(successes: int, n: int, z: float = Z_95) -> tuple | None:
    """Wilson score interval for a binomial proportion; None when n == 0
    (an empty condition is 'unknown', never 0% or 100%)."""
    if n == 0:
        return None
    if successes < 0 or successes > n:
        raise ValueError(f"successes {successes} out of range for n={n}")
    p = successes / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def exact_mcnemar_p(b: int, c: int) -> float:
    """Two-sided exact McNemar p via the small-tail binomial doubling.

    b, c are the discordant counts; ties are ignored. For symmetric pmf mass
    this equals the 'sum of pmf <= p_obs' convention used by scipy binomtest.
    """
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    cdf_le = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2.0 * cdf_le)


def classify_reliable(successes: int, n: int, tau: float) -> str:
    """Point-wise reliability label from the Wilson interval (plan 4.3):
    lower bound >= tau -> evidence_reliable; upper bound < tau ->
    evidence_below_threshold; otherwise uncertain; n == 0 -> unknown.
    This is a per-point interval, never a simultaneous map guarantee."""
    if n == 0:
        return "unknown"
    lo, hi = wilson_interval(successes, n)
    if lo >= tau:
        return "evidence_reliable"
    if hi < tau:
        return "evidence_below_threshold"
    return "uncertain"


def bootstrap_cluster_rate_ci(cluster_ids, successes, n_resamples: int, seed: int,
                              z: float = Z_95, rng_state=None) -> dict:
    """Seed-clustered bootstrap CI for a success rate.

    Resamples CLUSTERS (env seeds) with replacement; inference repeats inside
    a cluster are never treated as independent draws. Deterministic given
    (seed, data). Returns mean, ci_low, ci_high and the resample count.
    """
    clusters: dict = {}
    for cid, s in zip(cluster_ids, successes):
        clusters.setdefault(cid, []).append(int(s))
    keys = sorted(clusters)
    if not keys:
        return {"n_clusters": 0, "mean": None, "ci_low": None, "ci_high": None,
                "n_resamples": int(n_resamples), "seed": int(seed)}
    rng = np.random.default_rng(seed)
    means = np.empty(int(n_resamples), dtype=float)
    k_arr = np.array([sum(clusters[k]) for k in keys], dtype=float)
    n_arr = np.array([len(clusters[k]) for k in keys], dtype=float)
    idx = np.arange(len(keys))
    for i in range(int(n_resamples)):
        draw = rng.choice(idx, size=len(idx), replace=True)
        means[i] = k_arr[draw].sum() / n_arr[draw].sum()
    point = float(k_arr.sum() / n_arr.sum())
    lo, hi = np.quantile(means, [0.025, 0.975])
    return {
        "n_clusters": len(keys),
        "mean": point,
        "ci_low": float(lo),
        "ci_high": float(hi),
        "n_resamples": int(n_resamples),
        "seed": int(seed),
    }
