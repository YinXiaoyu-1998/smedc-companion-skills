"""Reconcile an observation with one scope and its registered local captures."""
from pathlib import Path
import time

from . import cleanup, journal, zero
from .util import DailyError, atomic_write_json, canonical_bytes, digest, physical, read_json


def _captured(run, scope_id, file):
    path = physical(file)
    if path.is_dir():
        if path != run / "verified" / "delivery_ledger" or scope_id != "delivery_ledger":
            raise DailyError("wrong_capture_directory")
        paths = sorted(path.iterdir())
        if not paths:
            raise DailyError("no_ledger_files")
    else:
        paths = [path]
    return [cleanup.require_capture(run, scope_id, p) for p in paths]


def verify_scope(run, frozen, plan, scope_id, file, observation):
    from . import primary, menu_sources
    from dsh.primary import observation as primary_query

    item = next((i for i in plan["items"] if i["scopeId"] == scope_id), None)
    if not item or not item["local"] or item["adapterState"] != "available":
        raise DailyError("scope_not_runnable")
    record = journal.load_item(run, scope_id)
    if record["scopeHash"] != item["scopeHash"] or not isinstance(observation, dict):
        raise DailyError("scope_mismatch")
    if file is None:
        if record["state"] != "in_progress" or record["exportId"]:
            raise DailyError("zero_requires_undispatched_query")
        captures = []
    else:
        if (record["state"] not in ("unknown", "awaiting_download") or not record["exportId"]
                or observation.get("exportId") != record["exportId"]):
            raise DailyError("export_binding_mismatch")
        captures = _captured(run, scope_id, file)
    if item["dataset"] == "business" and file is not None:
        prior = next((h for h in reversed(record["history"]) if h["action"] == "note:query_checked"), None)
        if not prior or not prior["ready"]:
            raise DailyError("business_readback_required")
        query = read_json(run / "evidence" / (prior["proof"] + ".json"))
        if digest(query) != prior["proof"] or query["baseline"] != observation.get("baseline"):
            raise DailyError("business_baseline_changed")
    if item["dataset"] in primary.PRIMARY_DATASETS:
        if file is None:
            codes, _ = primary_query.check(frozen, item, observation, zero=True)
            result = {"ok": not codes, "status": "observed_zero", "codes": codes}
        else:
            result = primary.verify(frozen, item, file, observation)
    else:
        result = menu_sources.verify(frozen, item, file, observation)
    now = time.time()
    proof = {"observation": observation, "scopeHash": item["scopeHash"],
             "frozenDigest": frozen["frozenDigest"], "exportId": record["exportId"],
             "captured": [row["id"] for row in captures], "result": result}
    proof_hash = digest(proof)
    atomic_write_json(run / "evidence" / (proof_hash + ".json"), proof)
    if not result.get("ok") or result.get("status") != ("verified" if file else "observed_zero"):
        journal.block(run, scope_id, now=now, code="observation_rejected",
                      reason=",".join(result.get("codes", []))[:200] or "status_mismatch")
        return {"ok": False, "state": "blocked", "codes": result.get("codes", []),
                "proof": proof_hash}
    if file is None:
        evidence = zero.build(frozen, item, observed_at=observation["observedAt"],
                              query_hash=digest(observation))
        if zero.check(frozen, item, evidence):
            raise DailyError("zero_evidence_invalid")
        evidence.update(sha256=proof_hash, bytes=len(canonical_bytes(proof)) + 1)
        saved = journal.record_zero(run, scope_id, now=now, evidence=evidence)
    else:
        if (_captured(run, scope_id, file) != captures or not result.get("sha256")
                or result.get("scopeHash") != item["scopeHash"]
                or (len(captures) == 1 and captures[0]["sha256"] != result["sha256"])):
            raise DailyError("verified_capture_mismatch")
        evidence = {"ok": True, "proof": proof_hash, "sha256": result["sha256"],
                    "bytes": sum(c["bytes"] for c in captures),
                    "captureIds": [c["id"] for c in captures], "rowCount": result["rowCount"]}
        saved = journal.record_verification(run, scope_id, now=now, evidence=evidence)
    return {"ok": True, "state": saved["state"], "scopeId": scope_id,
            "rowCount": evidence["rowCount"], "proof": proof_hash}
