"""Isolation guards for doastra: write-path resolution, resource validation,
and runtime preflight checks.

Stdlib only. This module must stay importable before torch/mujoco/lerobot.

Contract (ISOLATION_AND_LAYOUT.md):
- NEW_ROOT = C:\\Users\\28389\\Desktop\\doastra is the only writable tree.
- SOURCE_ROOT = C:\\Users\\28389\\Desktop\\lerobot\\so101-workspace is read-only.
- resolve_output() rejects: absolute paths outside NEW_ROOT, ``..`` traversal
  out of NEW_ROOT, and escapes through existing junctions/symlinks.
- assert_runtime_isolated() must pass BEFORE importing torch/mujoco or old
  source modules.

Environment variables are not a full OS sandbox: this module enforces the
project's own write discipline, it does not claim machine-wide zero writes.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# NEW_ROOT is derived from this file's location (src/spatial/isolation.py ->
# src/spatial -> src -> NEW_ROOT) so the package stays self-consistent if the
# tree moves.
NEW_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = Path(r"C:\Users\28389\Desktop\lerobot\so101-workspace")
RESOURCES_CONFIG = NEW_ROOT / "configs" / "resources.json"

# Cache/temp environment variables that must stay inside NEW_ROOT while a
# task runs (see ISOLATION_AND_LAYOUT.md T00 table).
REQUIRED_IN_ROOT_ENV_VARS = (
    "HF_HOME",
    "HF_HUB_CACHE",
    "HF_DATASETS_CACHE",
    "TORCH_HOME",
    "TORCH_EXTENSIONS_DIR",
    "MPLCONFIGDIR",
    "XDG_CACHE_HOME",
    "TMP",
    "TEMP",
    "TMPDIR",
    "CUDA_CACHE_PATH",
    "NUMBA_CACHE_DIR",
)

_ALLOWED_RESOURCE_ROLES = {"read_only"}


class IsolationError(RuntimeError):
    """Raised when a path or runtime configuration violates the isolation contract."""


def _normcase(path: Path | str) -> str:
    return os.path.normcase(str(path))


def _is_within(child: Path, parent: Path) -> bool:
    """True if ``child`` equals or lies inside ``parent`` (case-insensitive on
    Windows, separator-normalised)."""
    c = _normcase(child)
    p = _normcase(parent)
    p = p.rstrip("\\/")
    if c == p:
        return True
    return c.startswith(p + "\\") or c.startswith(p + "/")


def resolve_output(path: str | os.PathLike, new_root: Path | str | None = None) -> Path:
    """Resolve a candidate output path and enforce that it stays inside new_root.

    Two containment checks are applied:
      1. lexical: ``os.path.abspath`` normalises ``..`` without following links,
         so ``NEW_ROOT/../lerobot/x`` and external absolute paths are rejected;
      2. physical: ``Path.resolve()`` resolves existing junctions/symlinks in
         the parent chain, so a link from inside NEW_ROOT pointing outside is
         rejected as well.

    Returns the resolved absolute Path. Raises IsolationError on any violation.
    """
    root = Path(new_root) if new_root is not None else NEW_ROOT
    root = Path(os.path.abspath(str(root)))
    resolved_root = root.resolve()

    p = Path(path)
    if not p.is_absolute():
        p = Path(os.path.abspath(str(p)))
    else:
        p = Path(os.path.abspath(str(p)))

    if not _is_within(p, root):
        raise IsolationError(
            f"output path escapes new_root (lexical check): {p} is not inside {root}"
        )
    try:
        resolved = p.resolve()
    except OSError as exc:  # pragma: no cover - unresolvable path on odd filesystems
        raise IsolationError(f"cannot resolve output path {p}: {exc}") from exc
    if not _is_within(resolved, resolved_root):
        raise IsolationError(
            f"output path escapes new_root after resolving links/junctions: "
            f"{p} -> {resolved} is not inside {resolved_root}"
        )
    return resolved


def load_resources(resources_path: Path | str | None = None) -> dict:
    """Load configs/resources.json (no validation; see validate_resources)."""
    path = Path(resources_path) if resources_path is not None else RESOURCES_CONFIG
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def validate_resources(config: dict) -> dict:
    """Validate the read-only resource manifest.

    Checks:
    - new_root/source_root in the config match this module's constants;
    - every declared resource path is absolute, exists, and carries the
      read_only role;
    - missing -> FileNotFoundError naming the resource key and path.

    Returns the config unchanged (validated in place).
    """
    problems: list[str] = []

    cfg_new_root = config.get("new_root")
    cfg_source_root = config.get("source_root")
    if cfg_new_root is None or _normcase(Path(os.path.abspath(cfg_new_root))) != _normcase(NEW_ROOT):
        problems.append(
            f"config new_root {cfg_new_root!r} does not match module NEW_ROOT {NEW_ROOT}"
        )
    if cfg_source_root is None or \
            _normcase(Path(cfg_source_root)) != _normcase(SOURCE_ROOT):
        problems.append(
            f"config source_root {cfg_source_root!r} does not match module SOURCE_ROOT {SOURCE_ROOT}"
        )

    resources = config.get("resources")
    if not isinstance(resources, dict) or not resources:
        problems.append("config.resources must be a non-empty object")

    missing: list[str] = []
    if isinstance(resources, dict):
        for key, spec in resources.items():
            if not isinstance(spec, dict):
                problems.append(f"resource {key!r} must be an object")
                continue
            role = spec.get("role")
            if role not in _ALLOWED_RESOURCE_ROLES:
                problems.append(
                    f"resource {key!r} has role {role!r}; allowed roles: {sorted(_ALLOWED_RESOURCE_ROLES)}"
                )
            raw = spec.get("path")
            if not raw:
                problems.append(f"resource {key!r} has no path")
                continue
            ppath = Path(raw)
            if not ppath.is_absolute():
                problems.append(f"resource {key!r} path is not absolute: {raw}")
                continue
            if not ppath.exists():
                missing.append(f"{key}: {raw}")
    if missing:
        raise FileNotFoundError(
            "declared read-only resources missing (no auto-substitution allowed): "
            + "; ".join(missing)
        )
    if problems:
        raise ValueError("resource config invalid: " + "; ".join(problems))
    return config


def runtime_isolation_violations(new_root: Path | str | None = None) -> list[str]:
    """Return the list of runtime isolation violations (empty list = isolated)."""
    root = Path(new_root) if new_root is not None else NEW_ROOT
    root_abs = Path(os.path.abspath(str(root)))
    root_norm = _normcase(root_abs)
    violations: list[str] = []

    cwd = Path.cwd()
    if _normcase(cwd) != root_norm:
        violations.append(f"cwd is {cwd}, expected {root_abs}")

    if os.environ.get("PYTHONDONTWRITEBYTECODE") != "1":
        violations.append("PYTHONDONTWRITEBYTECODE != '1'")
    if not sys.flags.dont_write_bytecode:
        violations.append("interpreter not started with -B / dont_write_bytecode flag unset")
    if os.environ.get("PYTHONNOUSERSITE") != "1":
        violations.append("PYTHONNOUSERSITE != '1'")

    pythonpath = os.environ.get("PYTHONPATH", "")
    entries = [e for e in pythonpath.split(os.pathsep) if e.strip()]
    if not entries:
        violations.append("PYTHONPATH is empty; expected NEW_ROOT/src")
    else:
        src_expected = _normcase(root_abs / "src")
        if src_expected not in [_normcase(Path(os.path.abspath(e))) for e in entries]:
            violations.append(f"PYTHONPATH does not include {root_abs / 'src'}: {pythonpath}")
        for e in entries:
            if not _is_within(Path(os.path.abspath(e)), root_abs):
                violations.append(f"PYTHONPATH entry outside new_root: {e}")

    for var in REQUIRED_IN_ROOT_ENV_VARS:
        val = os.environ.get(var)
        if not val:
            violations.append(f"{var} is not set")
            continue
        val_abs = Path(os.path.abspath(val))
        if not _is_within(val_abs, root_abs):
            violations.append(f"{var}={val} is outside new_root")

    for var in ("HF_HUB_OFFLINE", "HF_DATASETS_OFFLINE"):
        if os.environ.get(var) != "1":
            violations.append(f"{var} != '1' (offline mode required for local-only resources)")

    return violations


def assert_runtime_isolated(new_root: Path | str | None = None) -> None:
    """Raise IsolationError unless the current process is isolation-compliant.

    Call this BEFORE importing torch/mujoco or inserting old source paths.
    """
    violations = runtime_isolation_violations(new_root)
    if violations:
        raise IsolationError(
            "runtime isolation check failed:\n  - " + "\n  - ".join(violations)
        )
