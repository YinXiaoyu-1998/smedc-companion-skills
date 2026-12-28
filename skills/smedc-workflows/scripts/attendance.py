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
    if (not scope or manifest["scope"] != scope or manifest["parserVersion"] != 1
            or regular(path).name != digest(manifest) + ".manifest.json"):
        raise ValueError("Manifest does not match the original collection")
    expected = set(targets(scope))
    cells = {(d["storeId"], d["day"]) for d in manifest["days"]}
    actual = [(uid, b["day"]) for b in manifest["batches"] for uid in b["storeIds"]]
    ready = {(d["storeId"], d["day"]) for d in manifest["days"] if not d["gap"] and d["count"] > 0}
    if (len(cells) != len(manifest["days"]) or cells != expected
            or len(set(actual)) != len(actual) or set(actual) != ready):
        raise ValueError("Manifest coverage mismatch")
    return manifest


def identity(scope, batch):
    date_text = batch["day"]
    names = targets(scope)
    return {"kind": "attendance", "companyRef": scope["companyRef"], "sourceHash": batch["sourceHash"],
            "storeNames": sorted(names[uid, date_text] for uid in batch["storeIds"]),
            "window": {"startDate": date_text, "endDate": date_text}}


def action_id(run_id, info):
    return "attendance_" + digest([run_id, info])[:48]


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
    if len(raw) > 768 * 1024 or sha256(raw).hexdigest() != key:
        raise ValueError("Attendance batch changed or exceeds the launcher limit")
    payload = load(file)
    info = identity(manifest["scope"], batch)
    for prior in value.get("attendanceActions", []):
        seen = prior["identity"]
        if seen["kind"] == "attendance":
            confirmed_cells(run["runId"], manifest["scope"], prior)
            if seen["window"] == info["window"] and set(seen["storeNames"]) & set(info["storeNames"]):
                raise ValueError("Reconcile the original store-day action before submitting")
    expected = {d["storeId"]: d["count"] for d in manifest["days"] if d["day"] == batch["day"]
                and d["storeId"] in batch["storeIds"]}
    if (encoded(payload) != raw or payload["companyRef"] != info["companyRef"]
            or payload["observedAt"] != manifest["observedAt"] or len(payload["days"]) != len(expected)
            or {d["storeId"]: len(d["rows"]) for d in payload["days"] if d["day"] == batch["day"]} != expected):
        raise ValueError("Attendance file scope mismatch")
    return {"intent": {"identity": info, "actionId": action_id(run["runId"], info)},
            "args": {"file": {"encoding": "path", "path": str(file)}}}


def confirmed_cells(run_id, scope, action):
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
                                       "sourceHash": info["sourceHash"]})):
        raise ValueError("Missing or inconsistent attendance receipt")
    return cells


def add_tasks(value, add, blocked):
    run = value["run"]
    scope = scope_for(run["snapshot"])
    if not scope or not (expected := targets(scope)):
        return
    run_id = run.get("runId", run.get("id"))
    verified, reserved = {}, set()
    for action in value.get("attendanceActions", []):
        info = action["identity"]
        if info["kind"] != "attendance":
            continue
        confirmed = confirmed_cells(run_id, scope, action)
        if confirmed:
            for row in action["receipt"]["attendance"]["days"]:
                verified[row["storeId"], row["day"]] = {
                    "actionId": action["actionId"], "version": row["version"], "rows": row["rows"],
                    "status": "unchanged" if not row["changed"] else "created" if row["version"] == 1 else "updated",
                }
        else:
            for (uid, day), name in expected.items():
                if name in info["storeNames"] and day == info["window"]["startDate"]:
                    reserved.add((uid, day))
                    blocked[f"attendance/{day}/{uid}"] = "Reconcile original attendance action"
    outstanding = set(expected) - verified.keys()
    remaining = outstanding - reserved
    collect = add("attendance/collect", "collect_attendance", scope, applicable=bool(remaining))
    collect["pendingStoreDays"] = [{"storeId": uid, "day": day} for uid, day in sorted(remaining)]
    add("attendance/validate", "validate_attendance", scope, ["attendance/collect"], bool(remaining))
    if remaining:
        from lecai import verify_scope
        try:
            verify_scope(value, scope, remaining)
        except (KeyError, TypeError, ValueError):
            reason = "Refresh the assigned Lecai session and verify selected store paths and codes"
            if "attendance/collect" not in value.get("progress", {}).get("completed", {}):
                blocked["attendance/collect"] = reason
            for uid, day in remaining:
                blocked[f"attendance/{day}/{uid}"] = reason
    if value.get("attendanceManifest"):
        manifest = validated_manifest(run, value["attendanceManifest"])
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
                   ["attendance/validate"] if (uid, day) in remaining else [], (uid, day) in outstanding)
        if (uid, day) in verified:
            task["confirmedReceipt"] = verified[uid, day]
    add("attendance/cleanup", "cleanup_attendance", scope, tasks)
    if outstanding:
        blocked["attendance/cleanup"] = "Await every linked store-day receipt"
