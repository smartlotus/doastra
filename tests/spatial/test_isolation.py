"""T00 isolation tests: write-path rejection, junction escape, launcher contract.

Required cases from ISOLATION_AND_LAYOUT.md:
- old checkpoint output path rejected; ../lerobot rejected; external absolute
  path rejected; junction escape rejected (junction created INSIDE doastra,
  never in the old tree); imports do not write old .pyc (bytecode flag +
  launcher env asserted here; the full before/after hash comparison lives in
  the T00 inventory and is re-checked at T05).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from spatial.isolation import (
    NEW_ROOT,
    SOURCE_ROOT,
    IsolationError,
    assert_runtime_isolated,
    load_resources,
    resolve_output,
    runtime_isolation_violations,
    validate_resources,
)

_UNDER_LAUNCHER = os.environ.get("PYTHONDONTWRITEBYTECODE") == "1"
_requires_launcher = pytest.mark.skipif(
    not _UNDER_LAUNCHER, reason="must run via scripts/launch.ps1 (isolation contract)")


# --------------------------------------------------------------------------- #
# resolve_output
# --------------------------------------------------------------------------- #
def test_output_inside_new_root_allowed():
    out = resolve_output(NEW_ROOT / "runs" / "some_run" / "episodes.csv")
    assert str(out).lower().startswith(str(NEW_ROOT).lower())
    assert out.is_absolute()


def test_rejects_old_checkpoint_output_path():
    old_ckpt = SOURCE_ROOT / "work" / "outputs" / "01-new-stage" / "training" / "act" / \
        "checkpoints_2026-08-27_23-14" / "final_model"
    with pytest.raises(IsolationError) as ei:
        resolve_output(old_ckpt / "poison.json")
    assert "escapes new_root" in str(ei.value)


def test_rejects_dotdot_escape_to_lerobot():
    with pytest.raises(IsolationError):
        resolve_output(NEW_ROOT / ".." / "lerobot" / "poison.txt")


def test_rejects_external_absolute_paths():
    for bad in (r"C:\Windows\System32\poison.txt", r"D:\outside\poison.txt"):
        with pytest.raises(IsolationError):
            resolve_output(bad)


def test_junction_escape_rejected():
    """Junction created inside doastra pointing at NEW_ROOT.parent (exists,
    never written to); resolve_output must refuse to write through it."""
    if sys.platform != "win32":
        pytest.skip("junction test is Windows-specific")
    link = NEW_ROOT / ".runtime" / "tmp" / f"junction_test_{os.getpid()}"
    target = NEW_ROOT.parent  # outside NEW_ROOT, guaranteed to exist
    if link.exists():
        os.rmdir(link)
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        pytest.skip(f"junction creation unavailable on this host: {r.stderr.strip()}")
    try:
        with pytest.raises(IsolationError) as ei:
            resolve_output(link / "escape.txt")
        assert "junctions" in str(ei.value) or "resolving" in str(ei.value)
    finally:
        os.rmdir(link)  # removes the link only; target untouched
    assert not link.exists()


def test_relative_path_resolves_against_cwd_inside_root():
    out = resolve_output("runs/rel_test/file.json")
    assert str(out).lower().startswith(str(NEW_ROOT).lower())


# --------------------------------------------------------------------------- #
# runtime isolation
# --------------------------------------------------------------------------- #
@_requires_launcher
def test_runtime_isolated_passes_under_launcher():
    assert_runtime_isolated()  # must not raise
    assert sys.flags.dont_write_bytecode == 1


@_requires_launcher
def test_runtime_violations_are_detected(monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    v = runtime_isolation_violations()
    assert any("HF_HUB_OFFLINE" in x for x in v)

    monkeypatch.setenv("HF_HOME", str(SOURCE_ROOT / "cache"))
    v = runtime_isolation_violations()
    assert any("HF_HOME" in x for x in v)

    monkeypatch.setenv("PYTHONNOUSERSITE", "0")
    v = runtime_isolation_violations()
    assert any("PYTHONNOUSERSITE" in x for x in v)


@_requires_launcher
def test_pythonpath_points_only_into_new_root():
    entries = [e for e in os.environ.get("PYTHONPATH", "").split(os.pathsep) if e]
    assert entries, "launcher must set PYTHONPATH"
    for e in entries:
        assert str(NEW_ROOT).lower() in str(Path(e).resolve()).lower(), \
            f"PYTHONPATH entry outside new_root: {e}"


# --------------------------------------------------------------------------- #
# resources contract
# --------------------------------------------------------------------------- #
def test_validate_resources_accepts_real_config():
    cfg = validate_resources(load_resources())
    assert cfg["resources"], "expected declared resources"
    for spec in cfg["resources"].values():
        assert spec["role"] == "read_only"
        assert Path(spec["path"]).exists()


def test_validate_resources_missing_path_fails_with_key_and_path():
    cfg = load_resources()
    cfg["resources"]["act_checkpoint"]["path"] = \
        r"C:\Users\28389\Desktop\lerobot\so101-workspace\work\models\definitely_missing"
    with pytest.raises(FileNotFoundError) as ei:
        validate_resources(cfg)
    assert "act_checkpoint" in str(ei.value)
    assert "definitely_missing" in str(ei.value)


def test_validate_resources_rejects_non_readonly_role():
    cfg = load_resources()
    cfg["resources"]["act_checkpoint"]["role"] = "read_write"
    with pytest.raises(ValueError):
        validate_resources(cfg)


def test_validate_resources_rejects_wrong_source_root():
    cfg = load_resources()
    cfg["source_root"] = r"C:\Users\28389\Desktop\somewhere_else"
    with pytest.raises(ValueError):
        validate_resources(cfg)


# --------------------------------------------------------------------------- #
# launcher contract (integration: spawn the real launcher)
# --------------------------------------------------------------------------- #
def _run_launcher(*args: str) -> subprocess.CompletedProcess:
    ps = shutil.which("powershell")
    if ps is None:
        pytest.skip("powershell not found")
    return subprocess.run(
        [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         str(NEW_ROOT / "scripts" / "launch.ps1"), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, cwd=str(NEW_ROOT))


def test_launcher_rejects_disallowed_module():
    r = _run_launcher("-Module", "os", "-ModuleArgs", "system")
    assert r.returncode == 2, f"expected contract exit 2, got {r.returncode}: {r.stdout}"
    assert "not whitelisted" in r.stdout


def test_launcher_allows_spatial_module_help():
    r = _run_launcher("-Module", "spatial.inventory", "-ModuleArgs", "--help")
    assert r.returncode == 0, f"expected exit 0, got {r.returncode}: {r.stdout} {r.stderr}"
    assert "output-root" in (r.stdout + r.stderr)


def test_launcher_allows_pytest_version():
    r = _run_launcher("-Module", "pytest", "-ModuleArgs", "--version")
    assert r.returncode == 0, f"expected exit 0, got {r.returncode}: {r.stdout} {r.stderr}"


def test_launcher_rejects_missing_python_path(monkeypatch, tmp_path):
    """A resources.json with a nonexistent interpreter must fail with exit 2
    (no auto-substitution). Uses a temporary copy of the config via a fake
    NEW_ROOT-style layout is overkill; instead point the launcher at a bogus
    config by monkeypatching is impossible (separate process) — so copy the
    tree's config trick: run launcher from a temp dir with its own configs."""
    fake_root = tmp_path / "doastra_fake"
    (fake_root / "configs").mkdir(parents=True)
    (fake_root / "scripts").mkdir()
    cfg = (NEW_ROOT / "configs" / "resources.json").read_text(encoding="utf-8")
    cfg = cfg.replace(
        "C:\\\\Users\\\\28389\\\\Desktop\\\\lerobot\\\\so101-workspace\\\\envs\\\\so101\\\\python.exe",
        "C:\\\\Users\\\\28389\\\\Desktop\\\\doastra\\\\.runtime\\\\tmp\\\\no_such_python.exe")
    (fake_root / "configs" / "resources.json").write_text(cfg, encoding="utf-8")
    shutil.copy2(NEW_ROOT / "scripts" / "launch.ps1", fake_root / "scripts" / "launch.ps1")
    ps = shutil.which("powershell")
    if ps is None:
        pytest.skip("powershell not found")
    r = subprocess.run(
        [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
         str(fake_root / "scripts" / "launch.ps1"), "-Module", "pytest",
         "-ModuleArgs", "--version"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, cwd=str(fake_root))
    assert r.returncode == 2
    assert "python_interpreter does not exist" in r.stdout
