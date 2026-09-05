"""T01 condition generation tests (plan section 4.1)."""

from __future__ import annotations

import math
import random

import numpy as np
import pytest

from spatial.conditions import (
    BUILTIN_SET_ID,
    V1_ANCHOR_DELTA_M,
    V1_DELTAS_M,
    build_conditions,
    build_v1_conditions,
    conditions_hash,
)

EXPECTED_IDS = {
    "home",
    # target_shift x
    "target_x_p010", "target_x_m010", "target_x_p020", "target_x_m020",
    "target_x_p040", "target_x_m040",
    # target_shift y
    "target_y_p010", "target_y_m010", "target_y_p020", "target_y_m020",
    "target_y_p040", "target_y_m040",
    # joint_shift x
    "joint_x_p010", "joint_x_m010", "joint_x_p020", "joint_x_m020",
    "joint_x_p040", "joint_x_m040",
    # joint_shift y
    "joint_y_p010", "joint_y_m010", "joint_y_p020", "joint_y_m020",
    "joint_y_p040", "joint_y_m040",
    # historical anchor
    "target_x_m0517",
}


def test_condition_count_and_home():
    rows = build_conditions({"condition_specs": {"builtin": BUILTIN_SET_ID}})
    assert len(rows) == 26
    assert len({r["condition_id"] for r in rows}) == 26
    assert sum(r["kind"] == "home" for r in rows) == 1


def test_condition_ids_match_plan_41_exactly():
    rows = build_v1_conditions()
    assert {r["condition_id"] for r in rows} == EXPECTED_IDS
    by_id = {r["condition_id"]: r for r in rows}
    assert by_id["home"]["dx_m"] == 0.0 and by_id["home"]["dy_m"] == 0.0
    assert by_id["target_x_m020"]["dx_m"] == -0.02
    assert by_id["joint_y_p040"]["dy_m"] == 0.04
    assert by_id["target_x_m0517"]["dx_m"] == pytest.approx(-0.0517)
    assert by_id["target_x_m0517"]["kind"] == "target_shift"
    # deltas: target_shift moves only target; joint_shift keeps (dx, dy) pairs
    assert len([r for r in rows if r["kind"] == "target_shift"]) == 13  # 12 + anchor
    assert len([r for r in rows if r["kind"] == "joint_shift"]) == 12


def test_generation_does_not_touch_global_rng():
    py_state = random.getstate()
    np_state = np.random.get_state()
    build_v1_conditions()
    build_conditions({"condition_specs": {"builtin": BUILTIN_SET_ID}})
    assert random.getstate() == py_state
    assert np.random.get_state()[2] == np_state[2]  # same generator
    # full tuple equality (pos / keys / pos / has_gauss / cached)
    after = np.random.get_state()
    assert after[0] == np_state[0] and after[1].tolist() == np_state[1].tolist()
    assert after[2] == np_state[2] and after[3] == np_state[3] and after[4] == np_state[4]


def test_same_spec_same_rows_same_hash():
    spec = {"condition_specs": {"builtin": BUILTIN_SET_ID}}
    r1 = build_conditions(spec)
    r2 = build_conditions(spec)
    assert r1 == r2
    assert conditions_hash(r1) == conditions_hash(r2)
    assert conditions_hash(r1) != conditions_hash(
        build_conditions({"condition_specs": {"builtin": BUILTIN_SET_ID, "select": ["home"]}}))


def test_select_is_order_preserving_subset():
    spec = {"condition_specs": {"builtin": BUILTIN_SET_ID,
                                "select": ["target_x_m0517", "home", "joint_y_p040"]}}
    rows = build_conditions(spec)
    assert [r["condition_id"] for r in rows] == ["target_x_m0517", "home", "joint_y_p040"]


def test_select_unknown_id_rejected():
    spec = {"condition_specs": {"builtin": BUILTIN_SET_ID, "select": ["nope"]}}
    with pytest.raises(ValueError) as ei:
        build_conditions(spec)
    assert "nope" in str(ei.value)


def test_nan_and_inf_delta_rejected():
    for bad in (float("nan"), float("inf")):
        spec = {"condition_specs": [{"condition_id": "bad", "kind": "target_shift",
                                     "dx_m": bad, "dy_m": 0.0}]}
        with pytest.raises(ValueError) as ei:
            build_conditions(spec)
        assert "dx_m" in str(ei.value)


def test_duplicate_id_rejected():
    spec = {"condition_specs": [
        {"condition_id": "a", "kind": "home", "dx_m": 0.0, "dy_m": 0.0},
        {"condition_id": "a", "kind": "target_shift", "dx_m": 0.01, "dy_m": 0.0},
    ]}
    with pytest.raises(ValueError) as ei:
        build_conditions(spec)
    assert "duplicate condition_id" in str(ei.value)


def test_home_delta_consistency_rejected():
    spec = {"condition_specs": [
        {"condition_id": "bad_home", "kind": "home", "dx_m": 0.01, "dy_m": 0.0},
    ]}
    with pytest.raises(ValueError):
        build_conditions(spec)
    spec2 = {"condition_specs": [
        {"condition_id": "bad_shift", "kind": "target_shift", "dx_m": 0.0, "dy_m": 0.0},
    ]}
    with pytest.raises(ValueError):
        build_conditions(spec2)


def test_signed_code_cannot_collide():
    from spatial.conditions import _signed_code
    values = [0.01, -0.01, 0.02, 0.051, 0.0517, 0.0515, 0.1, 0.115, 0.0115, -0.0115]
    codes = [_signed_code(v) for v in values]
    assert len(set(codes)) == len(codes)
    assert _signed_code(0.02) == "p020"
    assert _signed_code(-0.0517) == "m0517"
    assert _signed_code(0.115) == "p115"      # whole mm -> 3 digits
    assert _signed_code(0.0115) == "p0115"    # sub-mm tenth -> 4 digits
