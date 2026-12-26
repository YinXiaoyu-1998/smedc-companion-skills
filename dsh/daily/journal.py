"""Per-scope checkpoints with explicit, one-way transitions.

A checkpoint is written *before* a click can dispatch a job.  If the process
dies after that write, the next invocation sees an action whose result is not
known and may only reconcile the existing export; it can never re-dispatch.
"""

from __future__ import annotations

import os
from pathlib import Path

from .util import DailyError, atomic_write_json, digest, read_json

TERMINAL = frozenset({"verified", "zero", "skipped_weekly_confirmed"})
# Buckets required by the acceptance summary.  Intermediate states never get
# promoted silently: they stay visible in "unknown" until reconciliation.
BUCKETS = ("verified", "zero", "skipped_weekly_confirmed", "blocked", "unknown", "not_started")
INTERMEDIATE_UNKNOWN = frozenset({"in_progress", "awaiting_download", "unknown"})
NOT_STARTED = frozenset({"not_started", "not_applicable"})


def item_filename(scope_id: str) -> str:
    return digest({"scopeId": scope_id})[:24] + ".json"


def item_path(run_dir, scope_id: str) -> Path:
    return Path(run_dir) / "items" / item_filename(scope_id)


def _write(run_dir, record):
    atomic_write_json(item_path(run_dir, record["scopeId"]), record)


def _append(record, action, now, **extra):
    record["history"].append({"at": now, "action": action, **extra})
    record["updatedAt"] = now


def _initial_state(item):
    state = item["planState"]
    if state == "ready":
        return "not_started"
    if state == "skipped_weekly_confirmed":
        return "skipped_weekly_confirmed"
    if state == "blocked":
        return "blocked"
    if state == "pending_weekly_action":
        return "blocked"
    if state == "not_applicable":
        return "not_applicable"
    if state == "complete":
        return "verified"
    return "blocked"


def init_items(run_dir, plan, now) -> dict:
    """Create a checkpoint for every scope in the frozen plan exactly once."""
    created = 0
    for item in plan["items"]:
        path = item_path(run_dir, item["scopeId"])
        if path.exists():
            existing = read_json(path)
            if existing.get("scopeHash") != item["scopeHash"]:
                raise DailyError("checkpoint_scope_changed")
            continue
        state = _initial_state(item)
        record = {
            "schemaVersion": 1,
            "scopeId": item["scopeId"],
            "dataset": item["dataset"],
            "scopeHash": item["scopeHash"],
            "scope": item["scope"],
            "adapterScope": item.get("adapterScope"),
            "adapterState": item.get("adapterState"),
            "planState": item["planState"],
            "state": state,
            "attempts": 0,
            "exportId": None,
            "startedAt": None,
            "updatedAt": now,
            "blocked": None,
            "evidence": None,
            "weeklyUpdate": item.get("weeklyUpdate"),
            "history": [{"at": now, "action": "init", "state": state}],
        }
        if state == "blocked":
            if item.get("blocked"):
                record["blocked"] = {"code": "weekly_status_unavailable",
                                    "reason": str(item["blocked"])[:240]}
            elif item["planState"] == "pending_weekly_action":
                record["blocked"] = {"code": "weekly_action_pending",
                                    "reason": "weeklyUpdate is pending: reconcile its original action only"}
            else:
                record["blocked"] = {"code": "plan_blocked", "reason": "frozen plan blocked this scope"}
        _write(run_dir, record)
        created += 1
    return {"created": created, "total": len(plan["items"])}


def load_item(run_dir, scope_id: str) -> dict:
    path = item_path(run_dir, scope_id)
    if not path.is_file():
        raise DailyError("item_not_found")
    record = read_json(path)
    if record.get("scopeId") != scope_id:
        raise DailyError("item_binding_mismatch")
    return record


def all_items(run_dir, plan):
    for item in plan["items"]:
        yield load_item(run_dir, item["scopeId"])


def begin(run_dir, scope_id: str, *, now: float, note: str | None = None) -> dict:
    record = load_item(run_dir, scope_id)
    state = record["state"]
    if state in TERMINAL:
        raise DailyError("item_already_terminal")
    if state in ("unknown", "awaiting_download"):
        raise DailyError("reconcile_before_any_new_click")
    if record["planState"] != "ready" or record["adapterState"] != "available":
        raise DailyError("scope_not_runnable")
    if state not in ("not_started", "blocked"):
        raise DailyError("invalid_transition")
    if record.get("exportId"):
        raise DailyError("existing_export_cannot_restart")
    record["state"] = "in_progress"
    record["attempts"] += 1
    record["startedAt"] = record.get("startedAt") or now
    record["blocked"] = None
    _append(record, "begin", now, note=(note or "")[:120])
    _write(run_dir, record)
    return record


def register_export(run_dir, scope_id: str, *, export_id: str, now: float) -> dict:
    """Write-ahead: call before any click that could create a new export."""
    if not isinstance(export_id, str) or not export_id.strip():
        raise DailyError("export_id_required")
    record = load_item(run_dir, scope_id)
    if record.get("exportId"):
        raise DailyError("dispatch_already_recorded")
    if record["state"] not in ("in_progress",):
        raise DailyError("begin_required_before_dispatch")
    record["state"] = "awaiting_download"
    record["exportId"] = export_id
    _append(record, "export_registered", now, exportId=export_id)
    _write(run_dir, record)
    return record


def unknown(run_dir, scope_id: str, *, now: float, reason: str) -> dict:
    record = load_item(run_dir, scope_id)
    if record["state"] in TERMINAL or record["state"] == "blocked":
        raise DailyError("invalid_transition")
    record["state"] = "unknown"
    _append(record, "unknown", now, reason=str(reason)[:240])
    _write(run_dir, record)
    return record


def block(run_dir, scope_id: str, *, now: float, code: str, reason: str) -> dict:
    record = load_item(run_dir, scope_id)
    if record["state"] in TERMINAL:
        raise DailyError("item_already_terminal")
    if not code or not str(reason).strip():
        raise DailyError("block_reason_required")
    record["state"] = "blocked"
    record["blocked"] = {"code": code, "reason": str(reason)[:240]}
    _append(record, "blocked", now, code=code)
    _write(run_dir, record)
    return record


def _evidence_ok(evidence, expected_state):
    if not isinstance(evidence, dict):
        return False
    if not all(isinstance(evidence.get(k), str) and evidence[k] for k in ("sha256",)):
        return False
    if len(evidence["sha256"]) != 64 or any(c not in "0123456789abcdef" for c in evidence["sha256"]):
        return False
    if type(evidence.get("bytes")) is not int or evidence["bytes"] <= 0:
        return False
    if expected_state == "zero":
        return evidence.get("zero") is True and evidence.get("rowCount") == 0
    return evidence.get("ok") is True


def record_verification(run_dir, scope_id: str, *, now: float, evidence: dict) -> dict:
    """Only verified work (not a bare click) can move a checkpoint to verified."""
    record = load_item(run_dir, scope_id)
    if record["state"] not in ("in_progress", "awaiting_download", "unknown"):
        raise DailyError("invalid_transition")
    if not _evidence_ok(evidence, "verified"):
        raise DailyError("verification_evidence_invalid")
    record["state"] = "verified"
    record["evidence"] = evidence
    record["blocked"] = None
    _append(record, "verified", now, sha256=evidence["sha256"])
    _write(run_dir, record)
    return record


def record_zero(run_dir, scope_id: str, *, now: float, evidence: dict) -> dict:
    record = load_item(run_dir, scope_id)
    if record["state"] not in ("in_progress", "awaiting_download", "unknown"):
        raise DailyError("invalid_transition")
    if record["exportId"] or not _evidence_ok(evidence, "zero"):
        raise DailyError("zero_evidence_invalid")
    record["state"] = "zero"
    record["evidence"] = evidence
    record["blocked"] = None
    _append(record, "zero", now, evidenceHash=evidence.get("evidenceHash"))
    _write(run_dir, record)
    return record


def note(run_dir, scope_id: str, *, now: float, kind: str, **facts) -> dict:
    """Attach an observation (readback codes, page hash) without changing state."""
    record = load_item(run_dir, scope_id)
    safe = {key: value for key, value in facts.items() if isinstance(
        value, (str, int, float, bool, type(None)))}
    _append(record, "note:" + str(kind)[:40], now, **safe)
    _write(run_dir, record)
    return record


def summarize(run_dir, plan) -> dict:
    records = list(all_items(run_dir, plan))
    if len(records) != len(plan["items"]):
        raise DailyError("summary_denominator_changed")
    buckets = {name: [] for name in BUCKETS}
    unresolved_states = {}
    for record in records:
        state = record["state"]
        if state in buckets:
            buckets[state].append(record["scopeId"])
        elif state in INTERMEDIATE_UNKNOWN:
            buckets["unknown"].append(record["scopeId"])
            unresolved_states[state] = unresolved_states.get(state, 0) + 1
        elif state in NOT_STARTED:
            buckets["not_started"].append(record["scopeId"])
        else:
            raise DailyError("unknown_checkpoint_state")
    total = sum(len(v) for v in buckets.values())
    return {
        "total": len(plan["items"]),
        "balanced": total == len(plan["items"]),
        "counts": {name: len(values) for name, values in buckets.items()},
        "scopeIds": buckets,
        "intermediate": unresolved_states,
    }
