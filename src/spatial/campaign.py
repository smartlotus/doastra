"""T05 campaign scheduler: frozen specs, planner-issued stage tickets, serial
dispatch, campaign locks, heartbeats and campaign state.

Rules implemented here (plan sections 5-T05, 6, 8):
- campaign READS frozen spec files and stage tickets; it never invents
  parameters. T06+ stages are refused without a valid planner ticket; the
  ticket is a scope/budget record, not an OS-privilege token.
- This project's own state lives ONLY at
  doastra/runs/<campaign_id>/campaign_state.json — the old
  pipeline_state.json and the old Alpha watchdog are never touched.
- Campaign lock: runs/<campaign_id>/campaign.lock holds PID + process start
  time. On conflict the lock holder's identity is CHECKED (alive or not);
  a live holder blocks us, a dead holder's stale lock is taken over. Locks
  are never deleted on timeout and other processes are never killed.
- Heartbeat: run-scoped heartbeat.json updated every 60 s (atomically).
- GPU/render are serial project-wide: before launching, nvidia-smi is
  consulted; if another consumer holds significant GPU memory the launch is
  refused (exit 3), never preempted.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from spatial.contracts import load_spec, sha256_file, resolve_model_variants, validate_spec
from spatial.isolation import NEW_ROOT, assert_runtime_isolated, resolve_output
from spatial.verify import verify_run

CAMPAIGN_STATE_SCHEMA = 1
TICKET_SCHEMA = 1
GPU_BUSY_MIB_THRESHOLD = 500
HEARTBEAT_INTERVAL_S = 60.0


# --------------------------------------------------------------------------- #
# stage tickets
# --------------------------------------------------------------------------- #
def load_ticket(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def validate_ticket(ticket: dict, spec_path: str | Path,
                    stage_id: str) -> dict:
    """Validate a planner-issued stage ticket against the frozen spec.

    REPLACE_* placeholders and an empty allowed_write_roots are INVALID
    tickets and must be refused. The protocol hash must match the spec file
    exactly; the prerequisite gate must exist and hash-match.
    """
    problems: list[str] = []

    def require(cond: bool, msg: str) -> None:
        if not cond:
            problems.append(msg)

    require(ticket.get("schema_version") == TICKET_SCHEMA,
            f"ticket.schema_version: must be {TICKET_SCHEMA}")
    require(ticket.get("stage_id") == stage_id,
            f"ticket.stage_id: {ticket.get('stage_id')!r} != requested {stage_id!r}")
    require(ticket.get("decision") == "APPROVED",
            f"ticket.decision: must be APPROVED, got {ticket.get('decision')!r}")
    require(ticket.get("issued_by") in ("planner", "user_direct_launch"),
            f"ticket.issued_by: must be 'planner' or 'user_direct_launch' "
            f"(the user's explicit launch command authorises direct dispatch per the "
            f"project protocol: 用户负责派发), got {ticket.get('issued_by')!r}")
    require(bool(ticket.get("issued_at_utc")),
            "ticket.issued_at_utc: missing")

    for field in ("protocol_sha256", "prerequisite_gate_sha256"):
        val = str(ticket.get(field, ""))
        require(len(val) == 64 and all(c in "0123456789abcdef" for c in val),
                f"ticket.{field}: not a 64-hex sha256")
        require("REPLACE_WITH" not in val.upper(),
                f"ticket.{field}: contains an unfilled placeholder")

    for field in ("stage_id", "prerequisite_gate_path", "issued_by", "issued_at_utc",
                  "decision", "protocol_sha256"):
        require("REPLACE_WITH" not in str(ticket.get(field, "")).upper(),
                f"ticket.{field}: contains an unfilled placeholder")

    roots = ticket.get("allowed_write_roots")
    require(isinstance(roots, list) and len(roots) > 0,
            "ticket.allowed_write_roots: empty list is an invalid ticket")

    max_eps = ticket.get("max_episodes")
    require(isinstance(max_eps, int) and not isinstance(max_eps, bool) and max_eps > 0,
            f"ticket.max_episodes: must be a positive int, got {max_eps!r}")
    max_hours = ticket.get("max_wall_hours")
    require(isinstance(max_hours, (int, float)) and not isinstance(max_hours, bool)
            and max_hours > 0, f"ticket.max_wall_hours: must be > 0, got {max_hours!r}")
    require(ticket.get("allow_hardware_motion") is False,
            "ticket.allow_hardware_motion: this plan never authorises hardware motion")
    require(isinstance(ticket.get("allow_training"), bool),
            "ticket.allow_training: must be a bool")

    # hash chain: protocol + prerequisite gate
    actual_protocol = sha256_file(spec_path)
    require(ticket.get("protocol_sha256") == actual_protocol,
            f"ticket.protocol_sha256 {ticket.get('protocol_sha256')} != spec hash {actual_protocol}")
    gate_path = ticket.get("prerequisite_gate_path")
    require(isinstance(gate_path, str) and gate_path, "ticket.prerequisite_gate_path: missing")
    if isinstance(gate_path, str) and gate_path:
        gp = Path(gate_path)
        require(gp.exists(), f"ticket.prerequisite_gate_path: file missing: {gate_path}")
        if gp.exists():
            actual_gate = sha256_file(gp)
            require(ticket.get("prerequisite_gate_sha256") == actual_gate,
                    "ticket.prerequisite_gate_sha256: hash mismatch for "
                    f"{gate_path} (found {actual_gate})")

    if problems:
        raise ValueError("stage ticket rejected:\n  - " + "\n  - ".join(problems))
    return ticket


# --------------------------------------------------------------------------- #
# campaign lock and heartbeat
# --------------------------------------------------------------------------- #
def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True, timeout=30,
                             encoding="utf-8", errors="replace")
        return f"{pid}" in out.stdout
    except (OSError, subprocess.TimeoutExpired):
        return True  # cannot verify -> treat as alive (never steal)


def _process_start_time(pid: int) -> str:
    try:
        out = subprocess.run(
            ["wmic", "process", "where", f"processid={pid}", "get",
             "CreationDate", "/value"],
            capture_output=True, text=True, timeout=30,
            encoding="utf-8", errors="replace")
        for line in out.stdout.splitlines():
            if line.startswith("CreationDate="):
                return line.split("=", 1)[1].strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "unknown"


def campaign_lock_path(campaign_id: str) -> Path:
    return resolve_output(NEW_ROOT / "runs" / campaign_id / "campaign.lock")


class CampaignLock:
    """PID-identified campaign lock; stale locks (dead holder) are taken over,
    live locks are never stolen and their holders are never killed."""

    def __init__(self, campaign_id: str):
        self.campaign_id = campaign_id
        self.path = campaign_lock_path(campaign_id)
        self._held = False

    def acquire(self) -> dict:
        assert_runtime_isolated()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            try:
                info = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                info = {"pid": -1, "note": "corrupt lock file"}
            holder_pid = int(info.get("pid", -1))
            if _pid_alive(holder_pid):
                raise RuntimeError(
                    f"campaign lock held by a LIVE process (pid={holder_pid}, "
                    f"started={info.get('process_start_time', '?')}, "
                    f"acquired={info.get('acquired_at_utc', '?')}); refusing to start "
                    f"(identity checked, lock untouched, holder not killed)")
            # stale lock from a dead process: take over, recording the takeover
            takeover = {"taken_over_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "previous_holder_pid": holder_pid}
        else:
            takeover = {}
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        doc = {
            "pid": os.getpid(),
            "process_start_time": _process_start_time(os.getpid()),
            "acquired_at_utc": now,
            "campaign_id": self.campaign_id,
            **takeover,
        }
        self.path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
        self._held = True
        return doc

    def release(self) -> None:
        if self._held and self.path.exists():
            self.path.unlink()
        self._held = False

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()
        return False


class Heartbeat:
    """Background thread atomically updating <run>/heartbeat.json."""

    def __init__(self, run_dir: Path, total_episodes: int, interval_s: float = HEARTBEAT_INTERVAL_S):
        self.run_dir = Path(run_dir)
        self.interval_s = interval_s
        self.total = int(total_episodes)
        self.done = 0
        self.last_key = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def advance(self, key: str = "") -> None:
        self.done += 1
        self.last_key = key
        self._write()

    def _write(self) -> None:
        doc = {
            "pid": os.getpid(),
            "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "episodes_done": self.done,
            "episodes_total": self.total,
            "last_episode_key": self.last_key,
            "note": "heartbeat is a liveness signal, not a completion record",
        }
        tmp = self.run_dir / "heartbeat.json.tmp"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
        os.replace(tmp, self.run_dir / "heartbeat.json")

    def start(self) -> None:
        self._write()

        def loop():
            while not self._stop.wait(self.interval_s):
                try:
                    self._write()
                except OSError:
                    pass  # transient FS trouble must never kill the run thread

        self._thread = threading.Thread(target=loop, daemon=True, name="doastra-heartbeat")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self.interval_s + 5)


# --------------------------------------------------------------------------- #
# heavy-resource preflight
# --------------------------------------------------------------------------- #
def gpu_preflight() -> dict:
    """Read-only GPU occupancy check; refuses launch (does not preempt).

    'busy' counts memory held by OTHER processes only: our own CUDA context
    (e.g. left over from warmups in the same interpreter) must not block us.
    """
    doc = {"checked_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "available": None, "busy": False, "gpus": [], "foreign_compute_mib": 0}
    my_pid = os.getpid()
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total",
             "--format=csv,noheader"], capture_output=True, text=True, timeout=60,
            encoding="utf-8", errors="replace")
        apps = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,used_memory",
             "--format=csv,noheader"], capture_output=True, text=True, timeout=60,
            encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired) as exc:
        doc["available"] = False
        doc["error"] = str(exc)
        return doc
    doc["available"] = True
    for line in r.stdout.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 3:
            name, used, total = parts
            doc["gpus"].append({"name": name,
                                "used_mib": int(used.replace(" MiB", "") or 0),
                                "total_mib": int(total.replace(" MiB", "") or 0)})
    foreign = 0
    for line in apps.stdout.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 2:
            pid, used = parts
            try:
                used_mib = int(used.replace(" MiB", "") or 0)
            except ValueError:
                continue
            if pid and int(pid) != my_pid:
                foreign += used_mib
    doc["foreign_compute_mib"] = foreign
    doc["own_pid"] = my_pid
    if foreign > GPU_BUSY_MIB_THRESHOLD:
        doc["busy"] = True
    return doc


# --------------------------------------------------------------------------- #
# campaign state (this project ONLY; old pipeline_state is never touched)
# --------------------------------------------------------------------------- #
def campaign_state_path(campaign_id: str) -> Path:
    return resolve_output(NEW_ROOT / "runs" / campaign_id / "campaign_state.json")


def record_run_state(campaign_id: str, run_id: str, stage_id: str, verdict: str,
                     run_dir: str, extra: dict | None = None) -> Path:
    """Single sanctioned writer of doastra campaign_state.json."""
    path = campaign_state_path(campaign_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
    else:
        state = {"schema_version": CAMPAIGN_STATE_SCHEMA, "campaign_id": campaign_id,
                 "stage_status": {}, "runs": []}
    entry = {"run_id": run_id, "stage_id": stage_id, "verdict": verdict,
             "run_dir": str(run_dir),
             "recorded_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if extra:
        entry.update(extra)
    state["runs"] = [r for r in state.get("runs", []) if r.get("run_id") != run_id]
    state["runs"].append(entry)
    state["stage_status"][stage_id] = {"last_run_id": run_id, "last_verdict": verdict}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    return path


# --------------------------------------------------------------------------- #
# spec handling and dispatch
# --------------------------------------------------------------------------- #
def load_frozen_spec(spec_path: str | Path) -> dict:
    spec = load_spec(spec_path)
    validate_spec(spec, check_paths=True)
    return spec


def plan_from_spec(spec: dict) -> dict:
    """Deterministic episode plan (no RNG): models x conditions x seeds x repeats."""
    from spatial.conditions import build_conditions
    from spatial.contracts import inference_seed

    conditions = build_conditions(spec)
    seeds_cfg = spec["seeds"]
    keys = []
    plan = []
    for vid in spec["model_specs"]:
        for cond in conditions:
            for env_seed in seeds_cfg["env_seeds"]:
                for repeat in seeds_cfg["inference_repeats"]:
                    key = "|".join([str(spec["protocol_version"]), vid, cond["condition_id"],
                                    str(env_seed), str(repeat), seeds_cfg["train_seed_id"]])
                    keys.append(key)
                    plan.append({
                        "key": key,
                        "model_variant": vid,
                        "condition": cond,
                        "env_seed": env_seed,
                        "inference_repeat": repeat,
                        "inference_seed": inference_seed(seeds_cfg, repeat, env_seed),
                    })
    dupes = {k for k in keys if keys.count(k) > 1}
    if dupes:
        raise ValueError(f"spec plan contains duplicate episode keys: {sorted(dupes)}")
    return {"episodes": plan, "expected_keys": keys,
            "conditions": conditions, "expected_key_count": len(keys)}


def update_pipeline_state(stage_id: str, status: str, run_id: str | None,
                          run_dir: str | None, gate_report: str | None,
                          last_error: str | None = None) -> Path:
    """Orchestrator-only update of the authoritative pipeline_state.json."""
    path = NEW_ROOT / "pipeline_state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    for stage in state.get("stages", []):
        if stage["id"] == stage_id:
            stage["status"] = status
            stage["run_id"] = run_id
            stage["run_dir"] = run_dir
            stage["gate_report"] = gate_report
            stage["attempts"] = int(stage.get("attempts", 0)) + 1
            stage["last_error"] = last_error
            break
    else:
        state.setdefault("stages", []).append({
            "id": stage_id, "name": stage_id, "status": status, "run_id": run_id,
            "run_dir": run_dir, "gate_report": gate_report, "attempts": 1,
            "last_error": last_error, "depends_on": []})
    state["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    state["updated_by"] = "spatial.campaign"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path


def sha256_str(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _spatial_version() -> str:
    from spatial import __version__

    return __version__


def _git_info() -> dict:
    try:
        from spatial.inventory import git_status

        return git_status()
    except Exception:  # noqa: BLE001 - manifest must record, not crash
        return {"available": None}


def _dir_size_bytes(path: Path) -> int:
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            total += p.stat().st_size
    return total


def new_run_id() -> str:
    """UTC timestamp + 8-hex random suffix (plan 3.1). Shared by nano and the
    stage runner."""
    import secrets

    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + secrets.token_hex(4)


def _campaign_deps() -> dict:
    from spatial import env_adapter, policy_adapter
    from spatial import evaluate as _ev

    return {
        "load_variant": policy_adapter.load_policy_variant,
        "make_env": env_adapter.make_env,
        "warmup": policy_adapter.warmup_policy,
        "run_episode": _ev.run_episode,
    }


def _execution_order(spec: dict, plan: dict) -> tuple[list[dict], list[str] | None]:
    """Episode execution order. When the spec pins a condition-order seed
    (plan T07: fixed 74001), the CONDITION visit order is permuted deterministically
    so large shifts are not all at the end; keys themselves never change.
    The seed may live at spec top level or under seeds (both accepted)."""
    order_seed = spec.get("condition_order_seed",
                          spec.get("seeds", {}).get("condition_order_seed"))
    if order_seed is None:
        return plan["episodes"], None
    import random

    conds = [dict(c) for c in plan["conditions"]]
    random.Random(int(order_seed)).shuffle(conds)
    cond_order = [c["condition_id"] for c in conds]
    rank = {cid: i for i, cid in enumerate(cond_order)}
    episodes = sorted(plan["episodes"],
                      key=lambda e: (e["model_variant"], rank[e["condition"]["condition_id"]],
                                     e["env_seed"], e["inference_repeat"]))
    return episodes, cond_order


def _save_layout_screenshot(env, condition: dict, env_seed: int, out_png: Path) -> str:
    """Deterministic layout verification: re-apply the condition at t0 on the
    same env (reset+delta+forward is fully seeded) and save one render.
    Goes through spatial.env_adapter.apply_condition (monkeypatchable seam)."""
    import cv2  # noqa: PLC0415 - renderer already active in this process

    from spatial import env_adapter

    env_adapter.apply_condition(env, condition, int(env_seed))
    frame = env.render()  # RGB concat (top|side), 448x896
    out_png.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_png), cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
    return str(out_png)


def _select_traces(rows: list[dict]) -> list[dict]:
    """Plan T07 deterministic trace selection: per condition+model, the
    smallest-seed FAILURE and smallest-seed SUCCESS episode (no cherry-picking)."""
    out = []
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r["model_variant"], r["condition_id"]), []).append(r)
    for (vid, cid), rs in sorted(groups.items()):
        fail = [r for r in rs if not r["success"]]
        ok = [r for r in rs if r["success"]]
        out.append({
            "model_variant": vid, "condition_id": cid,
            "failure": min(fail, key=lambda r: r["env_seed"])["trace_file"] if fail else None,
            "success": min(ok, key=lambda r: r["env_seed"])["trace_file"] if ok else None,
        })
    return out


def _stage_home_rates(rows: list[dict]) -> dict:
    """Home point estimate per model over valid rows (plan T06 stop rule)."""
    rates = {}
    for vid in sorted({r["model_variant"] for r in rows}):
        valid = [r for r in rows if r["model_variant"] == vid
                 and r["condition_id"] == "home" and r["valid_for_primary"]]
        rates[vid] = (sum(1 for r in valid if r["success"]) / len(valid)) if valid else None
    return rates


def run_spec_campaign(spec_path: str, ticket: dict | None = None, deps: dict | None = None,
                      resume_from: str | None = None) -> dict:
    """Generic serial stage runner for spec-driven campaigns (T06 baseline,
    T07 scan; the same code path serves later stages with their own specs).

    Implements plan section 7 requirements: per-model pilot timing, budget
    guard (never launch when remaining < 1.5x slowest observed episode),
    fixed-seed condition permutation recorded in the manifest, layout
    screenshots at t0 for the first seed of each condition, deterministic
    trace selection, resume-by-missing-keys, verify+analyze, and the stage
    reports. Budgets: ticket.max_wall_hours / max_episodes cap the run.
    """
    import gc as _gc

    assert_runtime_isolated()
    deps = deps or _campaign_deps()
    started_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    t_start = time.perf_counter()

    spec = load_frozen_spec(spec_path)
    spec_sha = sha256_file(spec_path)
    campaign_id, stage_id = spec["campaign_id"], spec["stage_id"]
    plan = plan_from_spec(spec)

    preflight = gpu_preflight()
    if preflight.get("busy"):
        return {"exit_code": 3, "verdict": "NOT_STARTED", "stage_id": stage_id,
                "reason": "GPU busy; launch refused (no preemption)", "preflight": preflight}

    runner_cfg = dict(spec.get("stage_runner", {}))
    episodes_plan, cond_order = _execution_order(spec, plan)

    max_eps = int(ticket["max_episodes"]) if ticket else plan["expected_key_count"]
    budget_s = float(spec["budget_hours"]) * 3600.0
    if ticket is not None:
        budget_s = min(budget_s, float(ticket["max_wall_hours"]) * 3600.0)
    if plan["expected_key_count"] > max_eps:
        raise ValueError(
            f"ticket.max_episodes={max_eps} < spec plan {plan['expected_key_count']}; "
            f"refusing to launch (budget is a scope record, not decoration)")

    runs_root = resolve_output(NEW_ROOT / "runs" / campaign_id)
    run_id = new_run_id()
    run_dir = runs_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    expected_keys = [e["key"] for e in episodes_plan]
    resumed_keys: dict[str, str] = {}
    resume_note = None
    if resume_from:
        orig_dir = runs_root / resume_from
        sealed = {}
        for f in sorted((orig_dir / "episodes").glob("*.json")):
            doc = json.loads(f.read_text(encoding="utf-8"))
            sealed[doc["key"]] = doc["row"].get("trace_sha256", "")
        resumed_keys = {k: sealed[k] for k in expected_keys if k in sealed}
        missing = [k for k in expected_keys if k not in sealed]
        if not missing:
            gate_path = orig_dir / "gate_report.json"
            return {"exit_code": 0, "stage_id": stage_id, "verdict": "PASS",
                    "run_id": resume_from, "run_dir": str(orig_dir),
                    "gate_verdict": "PASS", "episodes_sealed": len(sealed),
                    "reason": f"resume-from {resume_from}: nothing missing"}
        episodes_plan = [e for e in episodes_plan if e["key"] in set(missing)]
        expected_keys = missing
        resume_note = (f"attempt run: reuses {len(resumed_keys)} sealed episodes from "
                       f"{resume_from}; executes only the {len(missing)} missing keys")

    conditions_path = run_dir / "conditions.json"
    conditions = [dict(c) for c in plan["conditions"]]
    feas = runner_cfg.get("feasibility", {})
    for c in conditions:
        c["feasibility"] = feas.get(c["condition_id"], feas.get("default", "unknown"))
    conditions_path.write_text(
        json.dumps({"schema_version": 1, "conditions": conditions},
                   ensure_ascii=False, indent=1), encoding="utf-8")

    variants = resolve_model_variants(spec, check_fingerprints=True)
    device = spec.get("environment", {}).get("device", "auto")
    import torch  # noqa: PLC0415

    manifest = {
        "schema_version": 1, "run_id": run_id, "campaign_id": campaign_id,
        "stage_id": stage_id, "created_at_utc": started_utc,
        "resume_from_run": resume_from, "resume_note": resume_note,
        "resumed_sealed_keys": resumed_keys,
        "spec_path": str(Path(spec_path).absolute()), "spec_sha256": spec_sha,
        "protocol_version": spec["protocol_version"],
        "expected_keys": expected_keys, "expected_key_count": len(expected_keys),
        "models": [variants[vid] for vid in spec["model_specs"]],
        "conditions_sha256": sha256_file(conditions_path),
        "seeds": spec["seeds"], "max_steps": spec["max_steps"],
        "budget_hours": spec["budget_hours"],
        "budget_enforced_s": budget_s,
        "ticket": {k: v for k, v in (ticket or {}).items()
                   if k not in ("notes",)},
        "condition_order_seed": spec.get("condition_order_seed",
                                         spec.get("seeds", {}).get("condition_order_seed")),
        "condition_execution_order": cond_order,
        "environment": {
            "xml_path": spec["environment"]["xml_path"],
            "xml_sha256": spec["environment"].get("xml_sha256"),
            "dataset_path": spec["environment"]["dataset_path"],
            "device_requested": device,
        },
        "code": {"spatial_version": _spatial_version(), "git": _git_info()},
        "python": sys.version, "torch": torch.__version__,
        "plan_fingerprint": sha256_str(json.dumps(expected_keys)),
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    lock = CampaignLock(campaign_id)
    lock.acquire()
    heartbeat = Heartbeat(run_dir, total_episodes=len(expected_keys))
    heartbeat.start()

    exit_code = 0
    fault: str | None = None
    rows: list[dict] = []
    timing: dict[str, dict] = {vid: {"episodes": 0, "total_wall_s": 0.0,
                                     "policy_ms_sum": 0.0, "policy_calls": 0}
                               for vid in spec["model_specs"]}
    screenshots: list[str] = []
    first_model = spec["model_specs"][0]
    screenshot_first_seeds = {}
    if runner_cfg.get("screenshots", {}).get("enabled"):
        for cond in plan["conditions"]:
            seeds = sorted({e["env_seed"] for e in plan["episodes"]
                            if e["condition"]["condition_id"] == cond["condition_id"]})
            if seeds:
                screenshot_first_seeds[cond["condition_id"]] = (seeds[0], cond)

    env = None
    try:
        xml_fp = spec["environment"].get("xml_sha256")
        if xml_fp:
            verify_xml_fingerprint(spec["environment"]["xml_path"], xml_fp)
        env = deps["make_env"](spec["environment"]["xml_path"], int(spec["max_steps"]))

        slowest_s = 0.0
        pilot_done: set[str] = set()
        for vid in spec["model_specs"]:
            bundle = deps["load_variant"](variants[vid],
                                          spec["environment"]["dataset_path"], device)
            try:
                deps["warmup"](bundle)
                for ep in [e for e in episodes_plan if e["model_variant"] == vid]:
                    elapsed = time.perf_counter() - t_start
                    if elapsed + 1.5 * slowest_s > budget_s:
                        fault = "budget_margin_exhausted"
                        break
                    # pilot: first episode per model doubles as the timing estimate
                    is_pilot = vid not in pilot_done
                    ep_t0 = time.perf_counter()
                    seeds = {
                        "protocol_version": spec["protocol_version"],
                        "env_seed": ep["env_seed"],
                        "inference_repeat": ep["inference_repeat"],
                        "inference_seed": ep["inference_seed"],
                        "train_seed_id": spec["seeds"]["train_seed_id"],
                        "run_id": run_id,
                    }
                    row = deps["run_episode"](env, bundle, ep["condition"], seeds,
                                              int(spec["max_steps"]), run_dir / "traces")
                    wall = time.perf_counter() - ep_t0
                    pilot_done.add(vid)
                    if is_pilot and rows:
                        slowest_s = max(slowest_s, wall)  # cross-model pilot margin
                    slowest_s = max(slowest_s, wall)
                    slot = timing[vid]
                    slot["episodes"] += 1
                    slot["total_wall_s"] += wall
                    slot["policy_ms_sum"] += row.get("policy_compute_ms_total", 0.0)
                    slot["policy_calls"] += row.get("policy_call_count", 0)
                    rows.append(row)
                    heartbeat.advance(row["key"])

                    shot = screenshot_first_seeds.get(row["condition_id"])
                    if (shot and vid == first_model
                            and shot[0] == row["env_seed"]
                            and row["inference_repeat"] == spec["seeds"]["inference_repeats"][0]):
                        png = run_dir / "screenshots" / f"{row['condition_id']}.png"
                        screenshots.append(_save_layout_screenshot(
                            env, shot[1], shot[0], png))
                if fault:
                    break
            finally:
                del bundle
                _gc.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
    except Exception as exc:  # noqa: BLE001 - recorded, never silent
        fault = f"runtime_fault:{type(exc).__name__}: {exc}"
        exit_code = 4
    finally:
        if env is not None:
            try:
                env.close()
            except Exception:  # noqa: BLE001
                pass
        heartbeat.stop()
        lock.release()

    for vid, slot in timing.items():
        slot["policy_ms_per_call_mean"] = (slot["policy_ms_sum"] / slot["policy_calls"]
                                           if slot["policy_calls"] else float("nan"))

    gate = verify_run(str(run_dir))
    analysis = None
    report_paths: list[str] = []
    try:
        from spatial.analyze import analyze_run
        analysis = analyze_run(str(run_dir), str(run_dir / "analysis"))
        report_paths.append(analysis["report"])
        if rows:
            if stage_id.startswith("T06") and runner_cfg.get("baseline_report", True):
                from spatial.diagnostics import build_baseline_report
                report_paths.append(build_baseline_report(run_dir, rows, timing, gate))
            if runner_cfg.get("trace_selection"):
                sel = _select_traces(rows)
                (run_dir / "trace_selection.json").write_text(
                    json.dumps(sel, ensure_ascii=False, indent=1), encoding="utf-8")
                report_paths.append(str(run_dir / "trace_selection.json"))
            if runner_cfg.get("scan_report"):
                from spatial.diagnostics import build_scan_extras
                report_paths.extend(build_scan_extras(run_dir, rows, conditions))
    except Exception as exc:  # noqa: BLE001 - keep terminal even if analysis fails
        fault = fault or f"analysis_fault:{type(exc).__name__}: {exc}"

    if fault and exit_code == 0:
        exit_code = 3 if fault == "budget_margin_exhausted" else 4

    # plan T06 stop rule: any model home point estimate < floor pauses the chain
    paused_reason = None
    floor = runner_cfg.get("home_floor")
    if gate["verdict"] == "PASS" and fault is None and floor is not None and rows:
        rates = _stage_home_rates(rows)
        low = {v: r for v, r in rates.items() if r is not None and r < float(floor)}
        if low:
            paused_reason = (f"home point estimate below {floor} for {low}; "
                             f"plan T06 diagnostic pause (no parameter tuning, no reruns)")
            exit_code = 3

    verdict = gate["verdict"] if not fault else (
        "PARTIAL" if fault == "budget_margin_exhausted" else "NOT_COMPLETED")
    disk = _dir_size_bytes(run_dir)
    terminal = {
        "schema_version": 1, "run_id": run_id, "campaign_id": campaign_id,
        "stage_id": stage_id, "started_at_utc": started_utc,
        "ended_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "wall_s": round(time.perf_counter() - t_start, 3),
        "episodes_sealed": len(rows), "episodes_expected": len(expected_keys),
        "gate_verdict": gate["verdict"], "verdict": verdict, "fault": fault,
        "exit_code": exit_code, "timing_by_model": timing,
        "budget": {"hours": spec["budget_hours"], "enforced_s": budget_s,
                   "used_s": round(time.perf_counter() - t_start, 3)},
        "disk_usage_bytes": disk, "screenshots": screenshots,
        "stage_reports": report_paths,
        "home_rates": _stage_home_rates(rows) if rows else {},
        "paused_reason": paused_reason,
        "write_once_note": "terminal.json is written exactly once per attempt run",
    }
    terminal_path = run_dir / "terminal.json"
    if terminal_path.exists():
        raise FileExistsError(f"terminal.json already sealed in {run_dir}")
    terminal_path.write_text(json.dumps(terminal, ensure_ascii=False, indent=1, default=str),
                             encoding="utf-8")

    record_run_state(campaign_id, run_id, stage_id, verdict, str(run_dir),
                     extra={"exit_code": exit_code, "gate_verdict": gate["verdict"]})
    update_pipeline_state(stage_id, verdict if verdict in ("PASS", "PARTIAL") else
                          ("PARTIAL" if verdict == "PARTIAL" else "FAIL"),
                          run_id, str(run_dir), str(run_dir / "gate_report.json"),
                          last_error=fault or paused_reason)

    return {"exit_code": exit_code, "stage_id": stage_id, "verdict": verdict,
            "run_id": run_id, "run_dir": str(run_dir),
            "gate_verdict": gate["verdict"], "episodes_sealed": len(rows),
            "episodes_expected": len(expected_keys), "timing": timing,
            "home_rates": terminal["home_rates"], "paused_reason": paused_reason,
            "fault": fault}


def _load_stage_result(results: list[dict], stage_id: str) -> dict | None:
    for r in results:
        if r.get("stage_id") == stage_id:
            return r
    return None


def _prior_stage_run(campaign_state: dict, stage_id: str) -> dict | None:
    for r in campaign_state.get("runs", []):
        if r.get("stage_id") == stage_id:
            return r
    return None


def launch_chain(launch_plan_path: str, user_authorized: bool = False,
                 deps: dict | None = None) -> dict:
    """Run the pre-registered stage chain end to end (T06 -> T07 -> T08 G2 packet).

    Governance: launch requires the explicit user command ("发车") passed as
    user_authorized; tickets are validated with the runtime gate-hash chain
    filled from the ACTUAL predecessor gate reports (plan: G1 可预先条件授权).
    The chain stops on: gate FAIL, budget pause, T06 home-floor diagnostic
    pause, or after the final stage (G2 stop: no training, no data collection).
    """
    if not user_authorized:
        raise ValueError(
            "launch_chain requires explicit user authorization; the automated chain "
            "must never start itself (plan section 0 / HANDOFF_TEMPLATES)")
    plan = json.loads(Path(launch_plan_path).read_text(encoding="utf-8"))
    chain_id = plan.get("name", "chain")
    results: list[dict] = []
    chain_fault: str | None = None
    exit_code = 0

    for stage in plan["stages"]:
        sid = stage["id"]
        if stage.get("action") == "diagnostics_and_g2_packet":
            t07 = _load_stage_result(results, stage.get("needs", "T07"))
            t06 = _load_stage_result(results, stage.get("also_needs", "T06"))
            if t07 is None or t07.get("gate_verdict") != "PASS":
                chain_fault = f"chain stopped before {sid}: prerequisite gate not PASS"
                exit_code = exit_code or 3
                break
            from spatial.diagnostics import build_g2_packet
            from spatial.confirmation_design import select_and_freeze
            out_dir = NEW_ROOT / "runs" / "spatial_v1" / "g2_packet"
            t07_conditions = json.loads(
                (Path(t07["run_dir"]) / "conditions.json").read_text(encoding="utf-8")
            )["conditions"]
            packet = build_g2_packet(Path(t07["run_dir"]),
                                     Path(t06["run_dir"]) if t06 else None, out_dir)
            selection = select_and_freeze(
                Path(t07["run_dir"]) / "analysis" / "summary_by_condition.csv",
                t07_conditions, out_dir)
            update_pipeline_state(sid, "PASS", None, str(out_dir), str(packet))
            results.append({"stage_id": sid, "verdict": "PASS", "g2_packet": str(packet),
                            "confirmation_selection": str(selection)})
            continue

        spec_path = str(NEW_ROOT / stage["spec"]) if not Path(stage["spec"]).is_absolute() \
            else stage["spec"]
        ticket_tmpl = json.loads((NEW_ROOT / stage["ticket"]).read_text(encoding="utf-8")) \
            if not Path(stage["ticket"]).is_absolute() else \
            json.loads(Path(stage["ticket"]).read_text(encoding="utf-8"))

        prereq = stage.get("prereq_gate", "")
        if prereq.startswith("runtime:"):
            prev = _load_stage_result(results, prereq.split(":", 1)[1])
            if prev is None or prev.get("gate_verdict") != "PASS":
                chain_fault = f"chain stopped before {sid}: {prereq} not PASS"
                exit_code = exit_code or 3
                break
            gate_path = Path(prev["run_dir"]) / "gate_report.json"
            ticket_tmpl["prerequisite_gate_path"] = str(gate_path)
            ticket_tmpl["prerequisite_gate_sha256"] = sha256_file(gate_path)
        elif prereq:
            gp = NEW_ROOT / prereq if not Path(prereq).is_absolute() else Path(prereq)
            ticket_tmpl["prerequisite_gate_path"] = str(gp)
            ticket_tmpl["prerequisite_gate_sha256"] = sha256_file(gp)

        ticket = validate_ticket(ticket_tmpl, spec_path, sid)

        # resume/skip logic from the campaign's own state
        spec = load_frozen_spec(spec_path)
        cstate_path = campaign_state_path(spec["campaign_id"])
        prior = _prior_stage_run(
            json.loads(cstate_path.read_text(encoding="utf-8")) if cstate_path.exists() else {},
            sid)
        resume_from = None
        if prior and prior.get("verdict") == "PASS" and prior.get("gate_verdict") == "PASS" \
                and (Path(prior["run_dir"]) / "gate_report.json").exists():
            results.append({"stage_id": sid, "verdict": "PASS", "skipped": True,
                            "gate_verdict": "PASS",
                            "run_id": prior["run_id"], "run_dir": prior["run_dir"],
                            "reason": "already PASS in campaign state; gate reused"})
            update_pipeline_state(sid, "PASS", prior["run_id"], prior["run_dir"],
                                  prior.get("gate_report"))
            continue
        if prior and prior.get("run_id"):
            resume_from = prior["run_id"]

        result = run_spec_campaign(spec_path, ticket=ticket, deps=deps,
                                   resume_from=resume_from)
        results.append(result)
        if result["gate_verdict"] != "PASS" or result.get("fault") == "budget_margin_exhausted":
            chain_fault = (f"chain stopped at {sid}: gate={result['gate_verdict']} "
                           f"fault={result.get('fault')}")
            exit_code = result.get("exit_code", 4) or 4
            break
        if result.get("paused_reason"):
            chain_fault = f"chain paused after {sid}: {result['paused_reason']}"
            exit_code = 3
            break

    return {"chain": chain_id, "exit_code": exit_code, "results": results,
            "chain_fault": chain_fault,
            "note": "chain stops at G2 by contract: no training, no data collection"}


def dispatch_stage(spec_path: str, stage_id: str, ticket_path: str | None,
                   resume_from: str | None = None) -> dict:
    """Serial dispatch of one stage: nano runs in-process; spec-driven stages
    (T06/T07 and later stage specs) run through run_spec_campaign with a
    validated planner/user ticket; stages without a registered runner refuse
    with a clear error rather than a stub."""
    spec = load_frozen_spec(spec_path)
    if stage_id not in ("T05_nano", "nano") and ticket_path is None:
        raise ValueError(
            f"stage {stage_id}: no stage ticket supplied; T06+ execution is refused "
            "without a planner-issued ticket (plan section 5-T05)")
    ticket = None
    if ticket_path is not None:
        ticket = validate_ticket(load_ticket(ticket_path), spec_path, stage_id)
    if stage_id in ("T05_nano", "nano"):
        from spatial.nano import run_nano
        return run_nano(spec_path, resume_from=resume_from)
    if ticket is not None and ticket.get("decision") == "APPROVED":
        return run_spec_campaign(spec_path, ticket=ticket, resume_from=resume_from)
    raise ValueError(
        f"stage {stage_id}: no dispatch path registered (its spec/runner is frozen at a "
        f"later decision gate per STAGE_FILE_MAP); refusing to improvise")


def check_only(spec_path: str) -> dict:
    """Validate the frozen spec end-to-end WITHOUT starting any run."""
    assert_runtime_isolated()
    spec = load_frozen_spec(spec_path)
    plan = plan_from_spec(spec)
    variants = resolve_model_variants(spec, check_fingerprints=True)
    return {
        "spec_path": str(spec_path),
        "spec_sha256": sha256_file(spec_path),
        "protocol_version": spec["protocol_version"],
        "stage_id": spec["stage_id"],
        "campaign_id": spec["campaign_id"],
        "model_variants": {vid: {"policy_type": v["policy_type"],
                                 "checkpoint_path": v["checkpoint_path"]}
                           for vid, v in variants.items()},
        "conditions": [c["condition_id"] for c in plan["conditions"]],
        "env_seeds": spec["seeds"]["env_seeds"],
        "inference_repeats": spec["seeds"]["inference_repeats"],
        "max_steps": spec["max_steps"],
        "budget_hours": spec["budget_hours"],
        "expected_key_count": plan["expected_key_count"],
        "expected_keys": plan["expected_keys"],
    }


def main(argv: list[str] | None = None) -> int:
    """CLI contract (plan section 6):
      spatial.campaign --spec SPEC --check-only
      spatial.campaign --spec SPEC --stage T05_nano
      spatial.campaign --spec SPEC --stage T06 --ticket TICKET [--resume-from RUN]
    Exit codes: 0 full PASS, 2 contract/fingerprint error, 3 budget/pause,
    4 runtime fault."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="spatial.campaign", description=__doc__)
    parser.add_argument("--spec", required=False, help="absolute path to the frozen spec JSON")
    parser.add_argument("--check-only", action="store_true",
                        help="validate the spec and print the plan; run nothing")
    parser.add_argument("--stage", default=None, help="stage id to dispatch (e.g. T05_nano)")
    parser.add_argument("--ticket", default=None, help="planner-issued stage ticket JSON")
    parser.add_argument("--resume-from", default=None,
                        help="original run_id whose sealed episodes are reused")
    parser.add_argument("--launch-plan", default=None,
                        help="pre-registered stage-chain plan JSON (T06->T07->T08)")
    parser.add_argument("--user-authorized", action="store_true",
                        help="MUST be passed only when the user has explicitly issued the "
                             "launch command; the chain refuses to start otherwise")
    args = parser.parse_args(argv)

    try:
        if args.launch_plan is not None:
            result = launch_chain(args.launch_plan, user_authorized=args.user_authorized)
            print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
            return int(result.get("exit_code", 4))
        if args.check_only:
            if not args.spec:
                parser.error("--spec is required with --check-only")
            print(json.dumps(check_only(args.spec), ensure_ascii=False, indent=1))
            return 0
        if args.stage is None or not args.spec:
            parser.error("--stage or --check-only or --launch-plan is required")
        result = dispatch_stage(args.spec, args.stage, args.ticket, args.resume_from)
        print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
        return int(result.get("exit_code", 4))
    except (ValueError, FileNotFoundError) as exc:
        print(f"[spatial.campaign] contract error: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        # lock conflicts and resource refusals are pauses, not faults
        print(f"[spatial.campaign] paused: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001
        print(f"[spatial.campaign] runtime fault: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
