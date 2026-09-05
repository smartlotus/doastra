"""Configuration contracts: spec / model-variant validation and fingerprints.

Every invalid configuration raises ValueError (or FileNotFoundError for
missing paths) with the offending field name in the message. Units are
metres / radians throughout; coordinates must be finite; model variants are
restricted to act_a0 / act_a2 / diffusion.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from spatial.conditions import BUILTIN_SET_ID, BUILTIN_SET_ID_V2, build_v1_conditions, build_v2_conditions
from spatial.isolation import NEW_ROOT, resolve_output

ALLOWED_MODEL_VARIANTS = ("act_a0", "act_a2", "act_step1_no_te", "diffusion")
ALLOWED_POLICY_TYPES = ("act", "diffusion")
ALLOWED_CONDITION_KINDS = ("home", "target_shift", "joint_shift", "object_shift")

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_DEFAULT_VARIANTS_PATH = NEW_ROOT / "configs" / "model_variants.json"


def sha256_file(path: Path | str, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def load_spec(path: Path | str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_model_variants(path: Path | str | None = None) -> dict:
    p = Path(path) if path is not None else _DEFAULT_VARIANTS_PATH
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def spec_fingerprint(obj) -> str:
    """Stable SHA256 over canonical JSON of any JSON-serialisable object."""
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                           default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_model_variants(variants: dict, check_paths: bool = True) -> dict:
    """Validate the model variant manifest (identity fields + fingerprints).

    act_a0 and act_a2 share the same weights; A2 is an inference-only
    configuration switch (n_action_steps=1, temporal_ensemble_coeff=0.01).
    """
    if not isinstance(variants, dict) or "variants" not in variants:
        raise ValueError("model variants manifest must contain a 'variants' object")
    table = variants["variants"]
    if not isinstance(table, dict) or not table:
        raise ValueError("variants: must be a non-empty object")

    for vid, spec in table.items():
        if vid not in ALLOWED_MODEL_VARIANTS:
            raise ValueError(
                f"variants.{vid}: model variant not allowed; "
                f"allowed: {list(ALLOWED_MODEL_VARIANTS)}")
        if not isinstance(spec, dict):
            raise ValueError(f"variants.{vid}: must be an object")
        ptype = spec.get("policy_type")
        if ptype not in ALLOWED_POLICY_TYPES:
            raise ValueError(
                f"variants.{vid}.policy_type: {ptype!r} not allowed; "
                f"allowed: {list(ALLOWED_POLICY_TYPES)}")
        ckpt = spec.get("checkpoint_path")
        if not isinstance(ckpt, str) or not Path(ckpt).is_absolute():
            raise ValueError(f"variants.{vid}.checkpoint_path: must be an absolute path, got {ckpt!r}")
        if check_paths and not Path(ckpt).is_dir():
            raise FileNotFoundError(f"variants.{vid}.checkpoint_path: checkpoint missing: {ckpt}")
        inference = spec.get("inference", {})
        if not isinstance(inference, dict):
            raise ValueError(f"variants.{vid}.inference: must be an object")
        nas = inference.get("n_action_steps")
        if nas is not None and (not isinstance(nas, int) or isinstance(nas, bool) or nas < 1):
            raise ValueError(f"variants.{vid}.inference.n_action_steps: must be int >= 1 or null")
        te = inference.get("temporal_ensemble_coeff")
        if te is not None and (not isinstance(te, (int, float)) or isinstance(te, bool)
                               or not math.isfinite(te) or te <= 0):
            raise ValueError(
                f"variants.{vid}.inference.temporal_ensemble_coeff: must be finite > 0 or null")
        # Identity fields: A0 is the queue-6 control, A2 the temporal-ensemble mode.
        if vid == "act_a0":
            if inference.get("temporal_ensemble_coeff") is not None:
                raise ValueError(
                    "variants.act_a0.inference.temporal_ensemble_coeff: must be null (A0 is the "
                    "n_action_steps=6 queue control)")
        if vid == "act_a2":
            if te is None or te <= 0:
                raise ValueError(
                    "variants.act_a2.inference.temporal_ensemble_coeff: A2 requires a positive "
                    "temporal ensemble coefficient (0.01 in protocol V1)")
            if nas != 1:
                raise ValueError(
                    "variants.act_a2.inference.n_action_steps: A2 predicts every step (must be 1)")
        if vid == "act_step1_no_te":
            # amendment 2.1: step1 control. NOT the historical A1 (queue of 3):
            # A0->step1 isolates the execution-strategy change, step1->A2 the TE contribution.
            if te is not None:
                raise ValueError(
                    "variants.act_step1_no_te.inference.temporal_ensemble_coeff: must be null")
            if nas != 1:
                raise ValueError(
                    "variants.act_step1_no_te.inference.n_action_steps: must be 1")
        train_seed_id = spec.get("train_seed_id")
        if not isinstance(train_seed_id, str) or not train_seed_id:
            raise ValueError(
                f"variants.{vid}.train_seed_id: must be a non-empty string "
                "(author checkpoints use 'author_unknown'; guessing is forbidden)")
        fps = spec.get("fingerprints", {})
        if not isinstance(fps, dict) or not fps:
            raise ValueError(f"variants.{vid}.fingerprints: must be a non-empty object")
        for fname, fp in fps.items():
            if not isinstance(fp, str) or not _SHA256_RE.match(fp):
                raise ValueError(
                    f"variants.{vid}.fingerprints.{fname}: must be a 64-hex lowercase sha256")
    return variants


def resolve_model_variants(spec: dict, variants_path: Path | str | None = None,
                           check_fingerprints: bool = False) -> dict:
    """Resolve spec['model_specs'] (variant ids) to validated variant dicts.

    check_fingerprints=True re-hashes the checkpoint files and fails on
    mismatch (used by policy_adapter before any run; T03 contract).
    """
    validate_spec(spec, check_paths=False)
    ids = spec["model_specs"]
    manifest = load_model_variants(
        variants_path if variants_path is not None else spec.get("model_variants_path"))
    validate_model_variants(manifest, check_paths=True)
    table = manifest["variants"]
    resolved = {vid: {**table[vid], "variant_id": vid} for vid in ids}
    if check_fingerprints:
        for vid, v in resolved.items():
            for fname, expected in v["fingerprints"].items():
                actual = sha256_file(Path(v["checkpoint_path"]) / fname)
                if actual != expected:
                    raise ValueError(
                        f"variants.{vid}.fingerprints.{fname}: sha256 mismatch "
                        f"(expected {expected}, found {actual}); refusing to run")
    return resolved


def _check_finite_number(container: dict, field: str, where: str,
                         positive: bool = False) -> None:
    v = container.get(field)
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        raise ValueError(f"{where}.{field}: must be a finite number, got {v!r}")
    if positive and v <= 0:
        raise ValueError(f"{where}.{field}: must be > 0, got {v!r}")


def validate_spec(spec: dict, check_paths: bool = True) -> None:
    """Validate a run spec. Raises ValueError (field name in message) or
    FileNotFoundError for missing declared paths. check_paths=False skips
    filesystem existence checks (unit tests with synthetic checkpoints)."""
    if not isinstance(spec, dict):
        raise ValueError("spec: must be a JSON object")

    if spec.get("schema_version") != 1:
        raise ValueError(f"schema_version: must be 1, got {spec.get('schema_version')!r}")
    pv = spec.get("protocol_version")
    if not isinstance(pv, int) or isinstance(pv, bool) or pv < 1:
        raise ValueError(f"protocol_version: must be a positive int, got {pv!r}")
    stage_id = spec.get("stage_id")
    if not isinstance(stage_id, str) or not stage_id.strip():
        raise ValueError(f"stage_id: must be a non-empty string, got {stage_id!r}")
    campaign_id = spec.get("campaign_id")
    if not isinstance(campaign_id, str) or not campaign_id.strip() or \
            any(c in campaign_id for c in "\\/:*?\"<>|"):
        raise ValueError(f"campaign_id: must be a filename-safe non-empty string, got {campaign_id!r}")

    # --- model_specs -------------------------------------------------------
    model_specs = spec.get("model_specs")
    if not isinstance(model_specs, list) or not model_specs:
        raise ValueError(f"model_specs: must be a non-empty list of variant ids, got {model_specs!r}")
    for vid in model_specs:
        if vid not in ALLOWED_MODEL_VARIANTS:
            raise ValueError(
                f"model_specs: variant {vid!r} not allowed; allowed: {list(ALLOWED_MODEL_VARIANTS)}")
    if len(set(model_specs)) != len(model_specs):
        raise ValueError(f"model_specs: duplicate variant ids in {model_specs}")

    # --- condition_specs ---------------------------------------------------
    cs = spec.get("condition_specs")
    if isinstance(cs, dict):
        builtin = cs.get("builtin")
        if builtin == BUILTIN_SET_ID:
            known = {r["condition_id"] for r in build_v1_conditions()}
        elif builtin == BUILTIN_SET_ID_V2:
            known = {r["condition_id"] for r in build_v2_conditions()}
        else:
            raise ValueError(
                f"condition_specs.builtin: unknown builtin set {builtin!r}; "
                f"only {BUILTIN_SET_ID!r} and {BUILTIN_SET_ID_V2!r} are defined")
        select = cs.get("select")
        if select is not None:
            if not isinstance(select, list) or not select or not all(isinstance(s, str) for s in select):
                raise ValueError(f"condition_specs.select: must be a list of condition ids")
            unknown = [s for s in select if s not in known]
            if unknown:
                raise ValueError(f"condition_specs.select: unknown condition ids {unknown}")
            if len(set(select)) != len(select):
                raise ValueError(f"condition_specs.select: duplicate ids in {select}")
    elif isinstance(cs, list):
        if not cs:
            raise ValueError("condition_specs: explicit list must not be empty")
        seen = set()
        for row in cs:
            if not isinstance(row, dict):
                raise ValueError(f"condition_specs: each row must be an object, got {row!r}")
            cid = row.get("condition_id")
            if not isinstance(cid, str) or not cid:
                raise ValueError(f"condition_specs.condition_id: invalid {cid!r}")
            if cid in seen:
                raise ValueError(f"condition_specs: duplicate condition_id {cid!r}")
            seen.add(cid)
            if row.get("kind") not in ALLOWED_CONDITION_KINDS:
                raise ValueError(
                    f"condition_specs[{cid}].kind: {row.get('kind')!r} not allowed; "
                    f"allowed: {list(ALLOWED_CONDITION_KINDS)}")
            for f in ("dx_m", "dy_m"):
                v = row.get(f)
                if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
                    raise ValueError(f"condition_specs[{cid}].{f}: must be finite (metres), got {v!r}")
            is_home = row["dx_m"] == 0.0 and row["dy_m"] == 0.0
            if is_home != (row["kind"] == "home"):
                raise ValueError(
                    f"condition_specs[{cid}]: delta must be (0,0) iff kind == 'home'")
    else:
        raise ValueError(
            f"condition_specs: must be an object with builtin={BUILTIN_SET_ID!r} or a list of "
            f"rows, got {type(cs).__name__}")

    # --- seeds -------------------------------------------------------------
    seeds = spec.get("seeds")
    if not isinstance(seeds, dict):
        raise ValueError(f"seeds: must be an object, got {seeds!r}")
    env_seeds = seeds.get("env_seeds")
    if not isinstance(env_seeds, list) or not env_seeds or \
            not all(isinstance(s, int) and not isinstance(s, bool) for s in env_seeds):
        raise ValueError(f"seeds.env_seeds: must be a non-empty list of ints, got {env_seeds!r}")
    if len(set(env_seeds)) != len(env_seeds):
        dupes = sorted({s for s in env_seeds if env_seeds.count(s) > 1})
        raise ValueError(f"seeds.env_seeds: duplicate seeds not allowed: {dupes}")
    repeats = seeds.get("inference_repeats")
    if not isinstance(repeats, list) or not repeats or \
            not all(isinstance(r, int) and not isinstance(r, bool) and r >= 1 for r in repeats):
        raise ValueError(
            f"seeds.inference_repeats: must be a non-empty list of ints >= 1, got {repeats!r}")
    if len(set(repeats)) != len(repeats):
        raise ValueError(f"seeds.inference_repeats: duplicate repeat indices in {repeats}")
    train_seed_id = seeds.get("train_seed_id")
    if not isinstance(train_seed_id, str) or not train_seed_id:
        raise ValueError(
            "seeds.train_seed_id: must be a non-empty string (author checkpoints use "
            "'author_unknown')")
    _check_finite_number(seeds, "inference_seed_base", "seeds")
    stride = seeds.get("inference_seed_stride")
    if not isinstance(stride, int) or isinstance(stride, bool) or stride <= 0:
        raise ValueError(f"seeds.inference_seed_stride: must be a positive int, got {stride!r}")

    # --- budgets / outputs --------------------------------------------------
    max_steps = spec.get("max_steps")
    if not isinstance(max_steps, int) or isinstance(max_steps, bool) or max_steps < 1:
        raise ValueError(f"max_steps: must be a positive int, got {max_steps!r}")
    budget_hours = spec.get("budget_hours")
    if not isinstance(budget_hours, (int, float)) or isinstance(budget_hours, bool) \
            or not math.isfinite(budget_hours) or budget_hours <= 0:
        raise ValueError(f"budget_hours: must be a finite number > 0, got {budget_hours!r}")
    output_root = spec.get("output_root")
    if not isinstance(output_root, str) or not output_root:
        raise ValueError(f"output_root: must be a non-empty path string, got {output_root!r}")
    try:
        resolve_output(output_root)
    except Exception as exc:
        raise ValueError(f"output_root: {exc}") from exc
    if check_paths and not Path(output_root).parent.exists():
        raise FileNotFoundError(f"output_root: parent directory missing: {output_root}")

    # --- predicates / metrics (validated when present) ----------------------
    for section in ("success_predicate", "initial_predicate"):
        pred = spec.get(section)
        if pred is None:
            continue
        if not isinstance(pred, dict):
            raise ValueError(f"{section}: must be an object")
        _check_finite_number(pred, "pos_tol_m", section, positive=True)
        _check_finite_number(pred, "yaw_tol_deg", section, positive=True)
    metrics = spec.get("metrics")
    if metrics is not None:
        if not isinstance(metrics, dict):
            raise ValueError("metrics: must be an object")
        _check_finite_number(metrics, "tau", "metrics", positive=True)
        if metrics.get("bootstrap_seed") is not None and \
                not isinstance(metrics["bootstrap_seed"], int):
            raise ValueError("metrics.bootstrap_seed: must be an int")
        resamples = metrics.get("bootstrap_resamples")
        if resamples is not None and (not isinstance(resamples, int) or resamples < 1):
            raise ValueError(f"metrics.bootstrap_resamples: must be a positive int, got {resamples!r}")

    # --- environment ---------------------------------------------------------
    env = spec.get("environment")
    if env is None:
        return
    if not isinstance(env, dict):
        raise ValueError("environment: must be an object")
    for field in ("xml_path", "dataset_path"):
        p = env.get(field)
        if not isinstance(p, str) or not p:
            raise ValueError(f"environment.{field}: must be a non-empty path string, got {p!r}")
        if check_paths and not Path(p).exists():
            raise FileNotFoundError(f"environment.{field}: path missing: {p}")
    xml_fp = env.get("xml_sha256")
    if xml_fp is not None:
        if not isinstance(xml_fp, str) or not _SHA256_RE.match(xml_fp):
            raise ValueError(
                f"environment.xml_sha256: must be a 64-hex lowercase sha256, got {xml_fp!r}")
        if check_paths and sha256_file(env["xml_path"]) != xml_fp:
            raise ValueError(
                f"environment.xml_sha256: mismatch for {env['xml_path']}; refusing to run")


def inference_seed(seeds_cfg: dict, repeat: int, env_seed: int) -> int:
    """Protocol V1 inference seed: base + stride*repeat + env_seed.

    All models use the same numbering so repeat-to-repeat comparison is fair.
    """
    return int(seeds_cfg["inference_seed_base"]) + int(seeds_cfg["inference_seed_stride"]) * int(repeat) + int(env_seed)
