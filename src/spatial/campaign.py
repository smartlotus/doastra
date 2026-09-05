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
import threading
import time
from pathlib import Path

from spatial.contracts import load_spec, sha256_file, resolve_model_variants, validate_spec
from spatial.isolation import NEW_ROOT, assert_runtime_isolated, resolve_output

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
    require(ticket.get("issued_by") == "planner",
            f"ticket.issued_by: must be 'planner', got {ticket.get('issued_by')!r}")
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
    """Read-only GPU occupancy check; refuses launch (does not preempt)."""
    doc = {"checked_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "available": None, "busy": False, "gpus": []}
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total",
             "--format=csv,noheader"], capture_output=True, text=True, timeout=60,
            encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired) as exc:
        doc["available"] = False
        doc["error"] = str(exc)
        return doc
    doc["available"] = True
    for line in out.stdout.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 3:
            name, used, total = parts
            used_mib = int(used.replace(" MiB", "") or 0)
            total_mib = int(total.replace(" MiB", "") or 0)
            doc["gpus"].append({"name": name, "used_mib": used_mib, "total_mib": total_mib})
            if used_mib > GPU_BUSY_MIB_THRESHOLD:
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


def dispatch_stage(spec_path: str, stage_id: str, ticket_path: str | None,
                   resume_from: str | None = None) -> dict:
    """Serial dispatch of one stage. T05_nano runs in-process; T06+ require a
    valid planner ticket and their own post-G1 dispatch implementation."""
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
    raise ValueError(
        f"stage {stage_id}: ticket accepted but the post-G1 dispatch implementation for "
        f"this stage is not part of the T00-T05 delivery; stop at G1 (plan section 5-T05)")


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
    parser.add_argument("--spec", required=True, help="absolute path to the frozen spec JSON")
    parser.add_argument("--check-only", action="store_true",
                        help="validate the spec and print the plan; run nothing")
    parser.add_argument("--stage", default=None, help="stage id to dispatch (e.g. T05_nano)")
    parser.add_argument("--ticket", default=None, help="planner-issued stage ticket JSON")
    parser.add_argument("--resume-from", default=None,
                        help="original run_id whose sealed episodes are reused")
    args = parser.parse_args(argv)

    try:
        if args.check_only:
            print(json.dumps(check_only(args.spec), ensure_ascii=False, indent=1))
            return 0
        if args.stage is None:
            parser.error("--stage or --check-only is required")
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
