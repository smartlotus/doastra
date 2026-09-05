"""T02 environment adapter tests (real MuJoCo env, short renders only).

Covers the required acceptance cases:
- home vs the raw old env at the same seed: block qpos / target pose / camera
  images identical (pixel-exact within the same process);
- target_shift does not touch the object; joint_shift keeps the
  object-target relative displacement; A->B->A does not accumulate;
- 2x2 predicate criterion (target home/probe x block home/probe);
- yaw 0/5/6/179/180 deg boundary behaviour and the folding artifact;
- exactly one env.reset per apply_condition; obs is the POST-condition image;
- true EE (Fixed_Jaw) is distinct from the mocap command after motion.

GL note: two live MuJoCo renderers in one process can poison renders on this
Windows/WGL box (observed: silent all-black frames). Every test therefore
obtains its env through the serial factory below — at most one live renderer
exists at any moment, matching the project-wide GPU/render serial rule.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from spatial import env_adapter as EA
from spatial import metrics
from spatial.isolation import load_resources

XML_PATH = str(Path(load_resources()["resources"]["env_xml"]["path"]))


@pytest.fixture(scope="module")
def env_factory():
    holder = {"env": None}

    def get(max_steps: int = 50):
        if holder["env"] is not None:
            holder["env"].close()
            holder["env"] = None
        holder["env"] = EA.make_env(XML_PATH, max_steps=max_steps)
        return holder["env"]

    yield get
    if holder["env"] is not None:
        holder["env"].close()
        holder["env"] = None


def _home_condition():
    return {"condition_id": "home", "kind": "home", "dx_m": 0.0, "dy_m": 0.0}


def _cond(kind, dx, dy):
    axis = "x" if dy == 0.0 else "y"
    sign = "p" if (dx if axis == "x" else dy) > 0 else "m"
    return {"condition_id": f"{kind.split('_')[0]}_{axis}_{sign}t",
            "kind": kind, "dx_m": dx, "dy_m": dy}


def test_home_matches_raw_env_same_seed(env_factory):
    raw_cls = EA.load_old_env_modules()["env_gym_ee"]["module"].PushT
    raw = env_factory()
    raw_cls_inst = None
    # use the factory env itself as the "raw" reference first: reset without
    # the adapter, record the base state, then re-create the env for the adapter
    raw_obs, _ = raw.reset(seed=31000)
    raw_block = raw.data.qpos[raw.t_qpos_adr:raw.t_qpos_adr + 7].copy()
    raw_sign = raw.model.body_pos[raw.sign_body][:2].copy()

    env = env_factory()  # closes the raw env: serial renderer invariant
    obs, truth = EA.apply_condition(env, _home_condition(), 31000)

    assert np.allclose(truth["block_xy"], raw_block[:2], atol=1e-9)
    assert truth["target_xy"] == pytest.approx(list(raw_sign), abs=1e-9)
    assert np.array_equal(obs["cam_top"], raw_obs["cam_top"]), "camera images must be pixel-identical"
    assert np.array_equal(obs["cam_side"], raw_obs["cam_side"])
    assert raw_cls is not None  # old module loaded


def test_reset_called_exactly_once(env_factory):
    env = env_factory()
    calls = {"n": 0}
    original = env.reset

    def counting_reset(*a, **kw):
        calls["n"] += 1
        return original(*a, **kw)

    env.reset = counting_reset
    try:
        EA.apply_condition(env, _cond("target_shift", 0.01, 0.0), 31000)
    finally:
        env.reset = original
    assert calls["n"] == 1


def test_target_shift_moves_only_target(env_factory):
    env = env_factory()
    _, home_truth = EA.apply_condition(env, _home_condition(), 31000)
    _, shift_truth = EA.apply_condition(env, _cond("target_shift", 0.04, 0.0), 31000)
    assert shift_truth["block_xy"] == pytest.approx(home_truth["block_xy"], abs=1e-9)
    assert shift_truth["target_xy"][0] == pytest.approx(home_truth["target_xy"][0] + 0.04, abs=1e-9)
    assert shift_truth["target_xy"][1] == pytest.approx(home_truth["target_xy"][1], abs=1e-9)
    assert shift_truth["block_yaw_rad"] == pytest.approx(home_truth["block_yaw_rad"], abs=1e-9)


def test_joint_shift_preserves_relative_displacement(env_factory):
    env = env_factory()
    _, home_truth = EA.apply_condition(env, _home_condition(), 31000)
    _, joint_truth = EA.apply_condition(env, _cond("joint_shift", 0.02, 0.0), 31000)
    home_rel = np.array(home_truth["target_xy"]) - np.array(home_truth["block_xy"])
    joint_rel = np.array(joint_truth["target_xy"]) - np.array(joint_truth["block_xy"])
    assert joint_rel == pytest.approx(home_rel, abs=1e-9)
    assert joint_truth["block_xy"][0] == pytest.approx(home_truth["block_xy"][0] + 0.02, abs=1e-9)
    assert joint_truth["target_xy"][0] == pytest.approx(home_truth["target_xy"][0] + 0.02, abs=1e-9)


def test_ab_a_no_accumulation(env_factory):
    env = env_factory()
    obs1, truth1 = EA.apply_condition(env, _home_condition(), 31000)
    obs2, truth2 = EA.apply_condition(env, _cond("target_shift", 0.01, 0.0), 31000)
    obs3, truth3 = EA.apply_condition(env, _home_condition(), 31000)
    assert truth3["block_xy"] == pytest.approx(truth1["block_xy"], abs=1e-9)
    assert truth3["target_xy"] == pytest.approx(truth1["target_xy"], abs=1e-9)
    assert np.array_equal(obs3["cam_top"], obs1["cam_top"])
    assert np.array_equal(obs3["cam_side"], obs1["cam_side"])
    # the shifted step really moved the target (non-vacuous round trip)
    assert not np.array_equal(obs2["cam_top"], obs1["cam_top"])
    assert truth2["target_xy"][0] == pytest.approx(truth1["target_xy"][0] + 0.01, abs=1e-9)


def test_obs_is_post_condition_render(env_factory):
    env = env_factory()
    obs_home, _ = EA.apply_condition(env, _home_condition(), 31000)
    assert obs_home["cam_top"].sum() > 0, "renderer returned a black frame"
    obs_shift, _ = EA.apply_condition(env, _cond("target_shift", 0.04, 0.0), 31000)
    assert obs_shift["cam_top"].sum() > 0, "renderer returned a black frame"
    assert not np.array_equal(obs_home["cam_top"], obs_shift["cam_top"]), \
        "returned obs must be the post-condition image"


def test_initial_predicate_cross_checks_old_helper(env_factory):
    env = env_factory()
    for cond in (_home_condition(), _cond("target_shift", 0.02, 0.0),
                 _cond("joint_shift", -0.02, 0.0)):
        _, truth = EA.apply_condition(env, cond, 31001)
        cc = truth["old_helper_crosscheck"]
        assert cc["old_ok_matches_new"] is True
        assert cc["dxy_matches_new"] is True
        assert cc["old_dyaw_folded_deg"] <= truth["initial_yaw_err_deg"] + 1e-9


def test_predicate_2x2_criterion(env_factory):
    """target home/probe x block home/probe: same-position succeeds, cross-position fails."""
    env = env_factory()
    sign_id = EA.identify_bodies(env.model)["ids"]["sign_body_id"]
    target_home = np.array(env.sign_home_xy)
    probe_vec = np.array([0.04, 0.0])  # > 15 mm tolerance, x-axis only

    def evaluate(target_xy, block_xy):
        env.model.body_pos[sign_id][:2] = target_xy
        EA.set_block_pose(env, block_xy, 0.0)
        return metrics.pose_match(env.model, env.data, 0.015, 5.0)

    ok_tt = evaluate(target_home, target_home)
    ok_pp = evaluate(target_home + probe_vec, target_home + probe_vec)
    bad_tp = evaluate(target_home + probe_vec, target_home)
    bad_pt = evaluate(target_home, target_home + probe_vec)
    assert ok_tt["ok"] and ok_tt["dxy_m"] == pytest.approx(0.0, abs=1e-9)
    assert ok_pp["ok"] and ok_pp["dxy_m"] == pytest.approx(0.0, abs=1e-9)
    assert not bad_tp["ok"] and bad_tp["dxy_m"] == pytest.approx(0.04, abs=1e-9)
    assert not bad_pt["ok"] and bad_pt["dxy_m"] == pytest.approx(0.04, abs=1e-9)
    env.model.body_pos[sign_id][:2] = target_home  # restore home pose


@pytest.mark.parametrize("yaw_deg,expected_ok", [(0, True), (5, True), (6, False),
                                                 (179, False), (180, False)])
def test_yaw_boundary_values(env_factory, yaw_deg, expected_ok):
    env = env_factory()
    sign_id = EA.identify_bodies(env.model)["ids"]["sign_body_id"]
    env.model.body_pos[sign_id][:2] = env.sign_home_xy
    EA.set_block_pose(env, env.sign_home_xy, math.radians(yaw_deg))
    pred = metrics.pose_match(env.model, env.data, 0.015, 5.0)
    assert pred["ok"] is expected_ok
    assert pred["yaw_err_deg"] == pytest.approx(float(yaw_deg), abs=1e-6)


def test_full_error_recorded_not_folded(env_factory):
    """At 179 deg the old helper would return dyaw=1; the recorded error must be 179."""
    env = env_factory()
    sign_id = EA.identify_bodies(env.model)["ids"]["sign_body_id"]
    env.model.body_pos[sign_id][:2] = env.sign_home_xy
    EA.set_block_pose(env, env.sign_home_xy, math.radians(179))
    pred = metrics.pose_match(env.model, env.data, 0.015, 5.0)
    assert pred["yaw_err_deg"] == pytest.approx(179.0)
    assert pred["yaw_err_folded_deg"] == pytest.approx(1.0)


def test_ee_truth_is_fixed_jaw_not_mocap_command(env_factory):
    """After a mocap jump the true EE (welded Fixed_Jaw) lags the command."""
    import mujoco

    env = env_factory()
    ids = EA.identify_bodies(env.model)
    EA.apply_condition(env, _home_condition(), 31000)
    mocap_id = env.mocap_id
    env.data.mocap_pos[mocap_id][:2] = [0.40, 0.30]
    for _ in range(int((1 / 10) / env.model.opt.timestep)):
        env.data.ctrl[env.act_ids] = env.data.qpos[env.act_ids]
        mujoco.mj_step(env.model, env.data)
    mujoco.mj_forward(env.model, env.data)
    truth = EA.get_truth(env.model, env.data, ids,
                         [int(env.model.jnt_qposadr[j]) for j in env.act_ids])
    ee = np.array(truth["ee_xy"])
    cmd = np.array(truth["mocap_cmd_xy"])
    assert not np.allclose(ee, cmd, atol=1e-9), \
        "true EE must be read from the Fixed_Jaw body, not the mocap command"


def test_identify_bodies_finds_expected_structure(env_factory):
    env = env_factory()
    ids = EA.identify_bodies(env.model)
    assert ids["ee_body"] == "Fixed_Jaw"
    assert ids["sign_home_xy"] == pytest.approx([0.25, 0.0], abs=1e-9)
    assert "joint_weld" in ids["ee_selection_evidence"]
