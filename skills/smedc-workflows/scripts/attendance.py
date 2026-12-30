"""Bind verified local batches and authoritative receipts to the original scheduled run."""
from datetime import date, timedelta
from hashlib import sha256
import re

from workflow import digest, encoded, load, regular


def compatible(version, minimum, *, same_major=True):
    if not re.fullmatch(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)", version or ""):
        return False
    return (not same_major or version.startswith("1.")) and tuple(map(int, version.split("."))) >= minimum


def scope_for(snapshot):
    config = snapshot["configuration"].get("lecai")
    window = snapshot.get("lecaiWindow")
    if not window or not config or not config["stores"] or snapshot.get("refreshId"):
        return None
    if not compatible(snapshot.get("workflowPackageVersion"), (1, 4, 0)):
        return None
    end = date.fromisoformat(snapshot["window"]["endDate"])
    if (snapshot["workflowType"] != "meituan-daily-ingestion"
            or snapshot["window"]["startDate"] != end.isoformat()
            or window != {"startDate": (end - timedelta(days=6)).isoformat(), "endDate": end.isoformat()}
            or snapshot.get("executionDate", (end + timedelta(days=1)).isoformat()) != (end + timedelta(days=1)).isoformat()):
        raise ValueError("Invalid frozen attendance range")
    return {**{k: config[k] for k in ("companyRef", "companyName", "accountRef", "stores") if k in config},
            "window": window}


def targets(scope):
    result = {}
    for offset in range(7):
        day = (date.fromisoformat(scope["window"]["startDate"]) + timedelta(days=offset)).isoformat()
        for store in scope["stores"]:
            if store["fromDay"] <= day <= (store.get("untilDay") or day):
                result[store["storeId"], day] = store["storeName"]
    return result


def validated_manifest(run, path):
    manifest = load(path)
    scope = scope_for(run["snapshot"])
    if (not scope or manifest["scope"] != scope or manifest["parserVersion"] not in (2, 3)
            or regular(path).name != digest(manifest) + ".manifest.json"):
        raise ValueError("Manifest does not match the original collection")
    expected = set(targets(scope))
    cells = {(d["storeId"], d["day"]) for d in manifest["days"]}
    actual = [(uid, b["day"]) for b in manifest["batches"] for uid in b["storeIds"]]
    ready = set()
    paths = {s["storeId"]: sorted(s["paths"]) for s in scope["stores"]}
    for entry in manifest["days"]:
        if entry["gap"]:
            continue
        nodes = entry["coverage"]
        if ([n["path"] for n in nodes] != paths[entry["storeId"]]
                or any(type(n[k]) is not int or n[k] < 0 for n in nodes for k in ("daily", "loan"))
                or any(n.get("closed", manifest["parserVersion"] == 2) is not True and not (
                    manifest["parserVersion"] == 3 and "closed" in n and n["closed"] is None and n["daily"] > 0
                ) for n in nodes)
                or any(n["zeroConfirmed"] is not (n["daily"] == 0) for n in nodes)
                or sum(n["daily"] + n["loan"] for n in nodes) != entry["count"]):
            raise ValueError("Manifest node coverage mismatch")
        ready.add((entry["storeId"], entry["day"]))
    if (len(cells) != len(manifest["days"]) or cells != expected
            or len(set(actual)) != len(actual) or set(actual) != ready):
        raise ValueError("Manifest coverage mismatch")
    return manifest


FILE_ERRORS = {"missing_header", "header_conflict", "invalid_header", "hours_mismatch", "count_mismatch"}


def retained_file_errors(manifest, directory):
    """Only defer deterministic failures with the exact private original still present."""
    reasons = set()
    for item in manifest["originals"]:
        if item.get("gap") not in FILE_ERRORS:
            continue
        try:
            path = regular(item["file"])
            if (path.parent != directory or not 0 < path.stat().st_size <= 64 * 1024**2
                    or sha256(path.read_bytes()).hexdigest() != item["sha256"]):
                return set()
        except (KeyError, OSError, ValueError):
            return set()
        reasons.add(item["gap"])
    return reasons


def recheck(value):
    """Check the retained inputs before rerunning collect.py verify in place."""
    run = value["run"]
    manifest = validated_manifest(run, value["attendanceManifest"])
    path = regular(value["verifyInput"])
    source = load(path)
    if (run.get("finishedAt") or run.get("leaseLost") or run.get("mode") != "scheduled"
            or not run.get("runId") or run.get("lecaiAvailable") is not True
            or any(action["identity"]["kind"] == "attendance" for action in value["attendanceActions"])
            or manifest["batches"] or not any(d["gap"] in FILE_ERRORS | {"incomplete_export"} for d in manifest["days"])
            or path.parent != regular(value["attendanceManifest"]).parent
            or source.get("workflow") is not True or source["scope"] != manifest["scope"]
            or source["observedAt"] != manifest["observedAt"]):
        raise ValueError("Reconcile the original scheduled attendance run and its files")
    hashes = []
    for report in source["reports"]:
        if not report.get("file"):
            if report["before"]["rowCount"] and not report.get("deferred"):
                raise ValueError("Missing retained export")
            continue
        book = regular(report["file"])
        if book.parent != path.parent or book.suffix.lower() != ".xlsx" or not 0 < book.stat().st_size <= 64 * 1024**2:
            raise ValueError("Expected a local original in the verification directory")
        hashes.append(sha256(book.read_bytes()).hexdigest())
    if not hashes or hashes != value["originalHashes"]:
        raise ValueError("Retained original hash mismatch")
    return {"verifyInput": str(path), "privateDir": str(path.parent), "trigger": False}


def identity(scope, batch, names=None):
    date_text = batch["day"]
    if names is None:
        names = targets(scope)
    return {"kind": "attendance", "companyRef": scope["companyRef"], "sourceHash": batch["sourceHash"],
            "storeNames": sorted(names[uid, date_text] for uid in batch["storeIds"]),
            "window": {"startDate": date_text, "endDate": date_text}}


def action_id(run_id, info):
    return "attendance_" + digest([run_id, info])[:48]


def retry_candidate(action):
    # Only the service can grant a new dispatch. An intent without a receipt
    # may be reclaimed for the original bytes, never a replacement export.
    receipt = action.get("receipt")
    if action["state"] == "intent":
        return receipt is None
    return (action["state"] == "failed" and isinstance(receipt, dict)
            and receipt.get("state") == "failed"
            and receipt.get("evidence") in {"request_rejected", "manual_resolution", "provider_readback", "service_status"})


def intent(value):
    run = value["run"]
    path = regular(value["manifestPath"])
    manifest = validated_manifest(run, path)
    key = value["sourceHash"]
    candidates = [b for b in manifest["batches"] if b["sourceHash"] == key]
    if len(candidates) != 1 or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("A single verified attendance batch required")
    batch = candidates[0]
    from lecai import verify_scope
    verify_scope(value, manifest["scope"], {(uid, batch["day"]) for uid in batch["storeIds"]})
    file = regular(path.parent / (key + ".json"))
    raw = file.read_bytes()
    if len(raw) > 16 * 1024 ** 2 or sha256(raw).hexdigest() != key:
        raise ValueError("Attendance batch changed or exceeds the launcher limit")
    payload = load(file)
    names = targets(manifest["scope"])
    info = identity(manifest["scope"], batch, names)
    for prior in value.get("attendanceActions", []):
        seen = prior["identity"]
        if seen["kind"] == "attendance":
            confirmed_cells(run["runId"], manifest["scope"], prior, names)
            if seen["window"] == info["window"] and set(seen["storeNames"]) & set(info["storeNames"]):
                if seen != info or not retry_candidate(prior) or run.get("leaseLost"):
                    raise ValueError("Reconcile the original store-day action before submitting")
    expected = {d["storeId"]: d for d in manifest["days"] if d["day"] == batch["day"]
                and d["storeId"] in batch["storeIds"]}
    if (encoded(payload) != raw or payload["companyRef"] != info["companyRef"]
            or payload["observedAt"] != manifest["observedAt"] or len(payload["days"]) != len(expected)
            or {d["storeId"] for d in payload["days"] if d["day"] == batch["day"]} != expected.keys()):
        raise ValueError("Attendance file scope mismatch")
    for day in payload["days"]:
        entry = expected[day["storeId"]]
        coverage = [{"path": n["path"], "rows": n["daily"] + n["loan"],
                     **({"zeroConfirmed": True} if n["zeroConfirmed"] else {})} for n in entry["coverage"]]
        if manifest["parserVersion"] == 3 and any(not row.get("loan") and not row.get("attendancePath")
                                                 for row in day["rows"]):
            raise ValueError("An ordinary daily row requires the verified attendance department")
        if day["coverage"] != coverage or len(day["rows"]) != entry["count"]:
            raise ValueError("Attendance node evidence differs from verified manifest")
    return {"intent": {"identity": info, "actionId": action_id(run["runId"], info)},
            "args": {"file": {"encoding": "path", "path": str(file)}}}


def confirmed_cells(run_id, scope, action, names=None):
    info = action["identity"]
    if (action["runId"] != run_id or info["kind"] != "attendance"
            or action["actionId"] != action_id(run_id, info)):
        raise ValueError("Cross-run attendance action")
    if action["state"] != "confirmed":
        return []
    receipt = action["receipt"]
    result = receipt["attendance"]
    cells = [(d["storeId"], d["day"]) for d in result["days"]]
    if (receipt["state"] != "confirmed" or not result["receiptId"] or not cells
            or result["action"] != "import_external_attendance" or len(set(cells)) != len(cells)
            or any(day != cells[0][1] for _, day in cells)
            or info != identity(scope, {"day": cells[0][1], "storeIds": [uid for uid, _ in cells],
                                       "sourceHash": info["sourceHash"]}, names)):
        raise ValueError("Missing or inconsistent attendance receipt")
    return cells


def add_tasks(value, add, blocked):
    run = value["run"]
    scope = scope_for(run["snapshot"])
    if not scope or not (expected := targets(scope)):
        return
    run_id = run.get("runId", run.get("id"))
    manifest = validated_manifest(run, value["attendanceManifest"]) if value.get("attendanceManifest") else None
    original_ids = {action_id(run_id, identity(scope, batch, expected))
                    for batch in manifest["batches"]} if manifest else set()
    verified, reserved, resume = {}, set(), {}
    for action in value.get("attendanceActions", []):
        info = action["identity"]
        if info["kind"] != "attendance":
            continue
        confirmed = confirmed_cells(run_id, scope, action, expected)
        if confirmed:
            for row in action["receipt"]["attendance"]["days"]:
                verified[row["storeId"], row["day"]] = {
                    "actionId": action["actionId"], "version": row["version"], "rows": row["rows"],
                    "status": "unchanged" if not row["changed"] else "created" if row["version"] == 1 else "updated",
                }
        else:
            for (uid, day), name in expected.items():
                if name in info["storeNames"] and day == info["window"]["startDate"]:
                    if (retry_candidate(action) and action["actionId"] in original_ids
                            and not run.get("leaseLost")):
                        resume[uid, day] = action["actionId"]
                        continue
                    reserved.add((uid, day))
                    blocked[f"attendance/{day}/{uid}"] = "Reconcile original attendance action"
    outstanding = set(expected) - verified.keys()
    remaining = outstanding - reserved
    # Re-exporting an identical query cannot resolve an ambiguous source row.
    # Do not close the lease for missing files, transport errors or unknown writes.
    closure = {"not_closed", "linked_store_not_closed"}
    review = {"attendance_path_missing", "attendance_path_conflict", "ambiguous_loan",
              "duplicate_or_unresolved_loan", "linked_store_pending", "missing_daily"}
    file_errors = retained_file_errors(manifest, regular(value["attendanceManifest"]).parent) if manifest else set()
    deferred = {(d["storeId"], d["day"]): d["gap"] for d in manifest["days"]
                if d["gap"] in closure | review | file_errors} if manifest else {}
    prepared = {(uid, b["day"]) for b in manifest["batches"] for uid in b["storeIds"]} if manifest else set()
    to_collect = remaining - prepared - deferred.keys()
    collect = add("attendance/collect", "collect_attendance", scope, applicable=bool(to_collect))
    collect["pendingStoreDays"] = [{"storeId": uid, "day": day} for uid, day in sorted(to_collect)]
    add("attendance/validate", "validate_attendance", scope, ["attendance/collect"], bool(to_collect))
    if remaining - deferred.keys():
        from lecai import verify_scope
        try:
            verify_scope(value, scope, remaining - deferred.keys())
            # Include all visible namesakes, not just selected stores.
            aliases = {}
            for store in value["lecaiDiscovery"]["stores"]:
                for path in [store["path"], *store["departments"]]:
                    aliases.setdefault(path.rsplit("/", 1)[-1], []).append(path)
            collect["attendanceDepartmentPaths"] = aliases
        except (KeyError, TypeError, ValueError):
            reason = "Refresh the assigned Lecai session and verify selected store paths and codes"
            if to_collect and "attendance/collect" not in value.get("progress", {}).get("completed", {}):
                blocked["attendance/collect"] = reason
            for uid, day in remaining - deferred.keys():
                blocked[f"attendance/{day}/{uid}"] = reason
    if manifest:
        for entry in manifest["days"]:
            if entry["gap"] and (entry["storeId"], entry["day"]) in remaining:
                blocked["attendance/" + entry["day"] + "/" + entry["storeId"]] = entry["gap"]
        for batch in manifest["batches"]:
            cells = {(uid, batch["day"]) for uid in batch["storeIds"]}
            if cells - remaining:
                for uid, day in cells & remaining:
                    blocked[f"attendance/{day}/{uid}"] = "Batch overlaps an earlier store-day action"
    tasks = []
    for (uid, day), name in expected.items():
        key = f"attendance/{day}/{uid}"
        tasks.append(key)
        task = add(key, "import_attendance", {"storeName": name, "storeId": uid, "day": day,
                                             "companyRef": scope["companyRef"]},
                   ["attendance/validate"] if (uid, day) in to_collect else [], (uid, day) in outstanding)
        if (uid, day) in deferred and (uid, day) in remaining:
            reason = deferred[uid, day]
            if reason in FILE_ERRORS:
                task["fileGap"] = reason
            else:
                task["awaitingClosure" if reason in closure else "awaitingReview"] = True
        if (uid, day) in resume and (uid, day) in remaining:
            task["resumeActionId"] = resume[uid, day]
        if (uid, day) in verified:
            task["confirmedReceipt"] = verified[uid, day]
    add("attendance/cleanup", "cleanup_attendance", scope, tasks)
    if outstanding:
        blocked["attendance/cleanup"] = "Await every linked store-day receipt"
