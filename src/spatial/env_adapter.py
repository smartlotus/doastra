"""T02 controlled-environment adapter.

Loads the read-only PushT env from the old tree via a temporary sys.path
insertion (never runs any old `main`), applies V1 conditions deterministically
on top of a single env.reset, and records ground-truth state for logging and
metrics only — truth is never fed to the (vision-only) policy.

Condition mechanics (plan 4.1 + amendment 2.1):
- target_shift: translate the T_sign body_pos by delta AFTER reset.
- joint_shift:  translate T_sign body_pos AND the block qpos xy by delta.
- object_shift: translate ONLY the block qpos xy by delta (target, robot and
  cameras unchanged). Note the caveat from amendment 2.1: object offsets may
  change reachability/occlusion/contact paths — not a single visual factor.
- The condition is applied to the SAME post-reset base state; no extra RNG
  draw is consumed, so equal seeds keep identical base initialisations.
- mj_forward + a fresh get_observation() after conditioning: the caller never
  sees the pre-condition image.
- Every reset restores home (PushT.reset rewrites the sign pose and
  re-randomises the block), so conditions cannot accumulate across episodes.

End-effector identity: the scene welds `target_mocap` to the arm body
`Fixed_Jaw` (equality `joint_weld`, so_arm100_leader.xml), so the true EE is
the Fixed_Jaw body xpos; the mocap position is the COMMAND and is recorded
separately, clearly labelled, never as the true EE.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

from spatial import metrics
from spatial.contracts import sha256_file
from spatial.isolation import SOURCE_ROOT, IsolationError, assert_runtime_isolated

OLD_ENV_SRC = SOURCE_ROOT / "work" / "pushT-so100" / "src"

BLOCK_BODY = "T_block"
SIGN_BODY = "T_sign"
BLOCK_SITE = "T_block_anchor"
SIGN_SITE = "T_sign_anchor"
EE_BODY = "Fixed_Jaw"  # welded to target_mocap; the true end-effector body
MOCAP_BODY = "target_mocap"

_OLD_MODULES: dict | None = None


def load_old_env_modules(refresh: bool = False) -> dict:
    """Read-only import of env_gym_ee + helper from the old tree.

    Records the resolved __file__ and its SHA256 for the manifest. Refuses to
    load from anywhere but the declared old source dir. Bytecode writing is
    already disabled by the launcher (-B + PYTHONDONTWRITEBYTECODE=1).
    """
    global _OLD_MODULES
    if _OLD_MODULES is not None and not refresh:
        return _OLD_MODULES
    assert_runtime_isolated()
    old_src = OLD_ENV_SRC.resolve()
    if str(old_src) not in sys.path:
        sys.path.insert(0, str(old_src))
    try:
        import env_gym_ee as env_module  # noqa: PLC0415 - deliberate late import
        import helper as helper_module  # noqa: PLC0415
    finally:
        try:
            sys.path.remove(str(old_src))
        except ValueError:
            pass
    loaded = {}
    for name, mod in (("env_gym_ee", env_module), ("helper", helper_module)):
        f = Path(mod.__file__).resolve()
        if f.parent != old_src:
            raise IsolationError(
                f"old module {name} resolved outside the declared old source dir: {f}")
        loaded[name] = {"module": mod, "file": str(f), "sha256": sha256_file(f)}
    _OLD_MODULES = loaded
    return _OLD_MODULES


def make_env(xml_path: str, max_steps: int, width: int = 224, height: int = 224):
    """Build the read-only PushT env (target pinning stays disabled: the
    adapter applies conditions itself)."""
    env_cls = load_old_env_modules()["env_gym_ee"]["module"].PushT
    return env_cls(xml_path=xml_path, max_steps=max_steps, render_mode="rgb_array",
                   width=width, height=height, target_xy=None)


def identify_bodies(model) -> dict:
    """Resolve every body/site id the adapter touches; hard-fail on absence."""
    import mujoco  # noqa: PLC0415 - after isolation checks

    def body_id(name: str) -> int:
        bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, name)
        if bid < 0:
            raise ValueError(f"body {name!r} not found in model")
        return bid

    def site_id(name: str) -> int:
        sid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, name)
        if sid < 0:
            raise ValueError(f"site {name!r} not found in model")
        return sid

    sign_id = body_id(SIGN_BODY)
    weld_pairs = set()
    for i in range(model.neq):
        if model.eq_type[i] == mujoco.mjtEq.mjEQ_WELD:
            weld_pairs.add((int(model.eq_obj1id[i]), int(model.eq_obj2id[i])))
    ee_id = body_id(EE_BODY)
    mocap_id = body_id(MOCAP_BODY)
    if not any({ee_id, mocap_id} <= set(pair) for pair in weld_pairs):
        raise ValueError(
            f"expected a weld between {MOCAP_BODY} and {EE_BODY}; "
            f"end-effector identity cannot be confirmed, refusing to guess")
    return {
        "block_body": BLOCK_BODY,
        "sign_body": SIGN_BODY,
        "block_site": BLOCK_SITE,
        "sign_site": SIGN_SITE,
        "ee_body": EE_BODY,
        "mocap_body": MOCAP_BODY,
        "ids": {
            "block_body_id": body_id(BLOCK_BODY),
            "sign_body_id": sign_id,
            "ee_body_id": ee_id,
            "mocap_body_id": mocap_id,
            "sign_site_id": site_id(SIGN_SITE),
            "block_site_id": site_id(BLOCK_SITE),
        },
        "sign_home_xy": [float(v) for v in model.body_pos[sign_id][:2]],
        "ee_selection_evidence": (
            "equality weld joint_weld binds target_mocap to Fixed_Jaw "
            "(so_arm100_leader.xml); Fixed_Jaw xpos is the true end-effector, "
            "mocap_pos is the command"),
    }


def get_truth(model, data, ids: dict, act_joint_qpos_adrs: list[int] | None = None) -> dict:
    """Ground-truth state for logging/metrics ONLY (never a policy input).

    act_joint_qpos_adrs selects the controlled joint qpos addresses in
    observation order (env.act_ids from PushT = the 5 dataset state joints,
    Jaw excluded); None falls back to every joint-transmission actuator.
    """
    b = ids["ids"]
    block_qpos = np.asarray(data.qpos)
    block_adr = int(model.jnt_qposadr[model.body_jntadr[b["block_body_id"]]])
    if act_joint_qpos_adrs is None:
        act_joint_qpos_adrs = _actuator_joint_qpos_adrs(model)
    return {
        "block_xy": [float(block_qpos[block_adr]), float(block_qpos[block_adr + 1])],
        "block_yaw_rad": metrics.body_yaw_rad(data, b["block_body_id"]),
        "target_xy": [float(v) for v in model.body_pos[b["sign_body_id"]][:2]],
        "target_yaw_rad": metrics.body_yaw_rad(data, b["sign_body_id"]),
        "ee_xy": [float(v) for v in data.xpos[b["ee_body_id"]][:2]],
        "mocap_cmd_xy": [float(v) for v in data.mocap_pos[model.body_mocapid[b["mocap_body_id"]]][:2]],
        "joint_state": [float(data.qpos[i]) for i in act_joint_qpos_adrs],
    }


def _actuator_joint_qpos_adrs(model) -> list[int]:
    """qpos addresses of all joint-transmission actuators (fallback only)."""
    adrs = []
    for i in range(model.nu):
        jid = int(model.actuator_trnid[i, 0])
        adrs.append(int(model.jnt_qposadr[jid]))
    return adrs


def apply_condition(env, condition: dict, env_seed: int,
                    pos_tol_m: float = 0.015, yaw_tol_deg: float = 5.0) -> tuple[dict, dict]:
    """Reset once, apply the condition on the same base state, re-render.

    Returns (obs, initial_truth). obs is the post-condition rendering; the
    pre-condition image is never returned. initial_truth carries the ground
    truth, the initial predicate result (full 0-180 deg error), and the old
    helper cross-check.
    """
    assert condition["kind"] in ("home", "target_shift", "joint_shift", "object_shift"), \
        f"unknown condition kind: {condition['kind']!r}"

    obs0, _ = env.reset(seed=int(env_seed))  # the ONLY reset call
    ids = identify_bodies(env.model)
    b = ids["ids"]
    dx, dy = float(condition["dx_m"]), float(condition["dy_m"])

    if condition["kind"] in ("target_shift", "joint_shift"):
        env.model.body_pos[b["sign_body_id"]][:2] += [dx, dy]
    if condition["kind"] in ("joint_shift", "object_shift"):
        block_adr = int(env.model.jnt_qposadr[env.model.body_jntadr[b["block_body_id"]]])
        env.data.qpos[block_adr:block_adr + 2] += [dx, dy]

    import mujoco  # noqa: PLC0415 - after isolation checks
    mujoco.mj_forward(env.model, env.data)

    obs = env.get_observation()  # fresh render of the conditioned scene

    act_adrs = [int(env.model.jnt_qposadr[jid]) for jid in env.act_ids]
    truth = get_truth(env.model, env.data, ids, act_adrs)
    pred = metrics.pose_match(env.model, env.data, pos_tol_m, yaw_tol_deg,
                              sign_site=ids["sign_site"], block_site=ids["block_site"])
    old_ok, old_dxy, old_dyaw_folded = load_old_env_modules()["helper"]["module"].check_xy_pose_match(
        env.model, env.data, ids["sign_site"], ids["block_site"],
        pos_tol=pos_tol_m, yaw_tol_deg=yaw_tol_deg)
    crosscheck = {
        "old_ok_matches_new": bool(old_ok) == pred["ok"],
        "old_dxy_m": float(old_dxy),
        "dxy_matches_new": abs(float(old_dxy) - pred["dxy_m"]) < 1e-12,
        "old_dyaw_folded_deg": float(old_dyaw_folded),
        "new_yaw_err_deg": pred["yaw_err_deg"],
        "note": "old dyaw is folded min(180-e,e); the recorded error is the full 0-180 value",
    }
    if not (crosscheck["old_ok_matches_new"] and crosscheck["dxy_matches_new"]):
        raise RuntimeError(
            f"predicate cross-check failed: new={pred} old=(ok={old_ok}, dxy={old_dxy})")

    truth.update({
        "condition_id": condition["condition_id"],
        "condition_kind": condition["kind"],
        "delta_m": [dx, dy],
        "env_seed": int(env_seed),
        "initial_success": pred["ok"],
        "initial_dxy_m": pred["dxy_m"],
        "initial_yaw_err_deg": pred["yaw_err_deg"],
        "initial_yaw_err_folded_deg": pred["yaw_err_folded_deg"],
        "old_helper_crosscheck": crosscheck,
        "bodies": {k: v for k, v in ids.items() if k != "ids"},
        "joint_state_names": list(getattr(env, "act_names", ())),
    })
    return obs, truth


def set_block_pose(env, xy, yaw_rad: float) -> None:
    """TEST/verification helper: place the block at an exact pose (physical yaw
    in radians) and re-render. Not used by evaluation episodes."""
    import mujoco  # noqa: PLC0415

    ids = identify_bodies(env.model)
    adr = int(env.model.jnt_qposadr[env.model.body_jntadr[ids["ids"]["block_body_id"]]])
    env.data.qpos[adr:adr + 2] = [float(xy[0]), float(xy[1])]
    half = float(yaw_rad) / 2.0
    env.data.qpos[adr + 3:adr + 7] = [np.cos(half), 0.0, 0.0, np.sin(half)]
    mujoco.mj_forward(env.model, env.data)
