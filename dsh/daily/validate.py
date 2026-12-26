"""Local validation bridge for the business dataset (06b).

Ten-source expansion (07/08) belongs in separate adapters; only business is
implemented here.  An adapter calls the existing phase-1 ``business.verify``
after cross-checking the independently supplied baseline against the frozen
scope.  The baseline is never derived from the file being checked.
"""

from __future__ import annotations

from pathlib import Path

from dsh.business import verify as verify_business_original

from .util import DailyError, file_sha256


def check_baseline(frozen: dict, item: dict, baseline: dict) -> list[str]:
    """Reject an expectation that does not describe this frozen scope."""
    codes = []
    if not isinstance(baseline, dict):
        return ["BASELINE_SHAPE"]
    if baseline.get("date") != frozen["window"]["startDate"]:
        codes.append("BASELINE_DATE_MISMATCH")
    adapter = item.get("adapterScope") or {}
    stores = adapter.get("sourceStoreNames") or []
    baseline_stores = baseline.get("stores")
    if not isinstance(baseline_stores, list) or sorted(baseline_stores) != sorted(stores):
        codes.append("BASELINE_STORE_MISMATCH")
    return codes


def verify_business(frozen: dict, item: dict, file_path, baseline: dict) -> dict:
    """Run the independent business verifier and add the frozen binding."""
    if item.get("dataset") != "business":
        raise DailyError("adapter_not_business")
    if not isinstance(item.get("adapterScope"), dict):
        raise DailyError("adapter_scope_missing")
    codes = check_baseline(frozen, item, baseline)
    if codes:
        return {"ok": False, "status": "rejected", "codes": sorted(codes),
                "rowCount": 0, "columnCount": 0, "storeCount": 0, "sha256": None}
    result = verify_business_original(file_path, baseline)
    # Bind the result to this exact frozen scope, not only to the caller.
    result["scopeHash"] = item["scopeHash"]
    result["dataset"] = "business"
    result["mode"] = "local_readonly_drill"
    result["uploaded"] = False
    return result


def verification_evidence(result: dict, file_path) -> dict:
    """A compact evidence object accepted by ``journal.record_verification``."""
    if result.get("ok") is not True:
        raise DailyError("verification_not_ok")
    path = Path(file_path)
    return {
        "ok": True,
        "status": result.get("status"),
        "sha256": result["sha256"],
        "bytes": path.stat().st_size,
        "rowCount": result.get("rowCount"),
        "columnCount": result.get("columnCount"),
        "storeCount": result.get("storeCount"),
        "codes": list(result.get("codes", [])),
        "scopeHash": result.get("scopeHash"),
        "mode": "local_readonly_drill",
        "uploaded": False,
    }


def evidence_sha_matches(path, expected_sha256: str) -> bool:
    try:
        return file_sha256(Path(path)) == expected_sha256
    except OSError:
        return False
