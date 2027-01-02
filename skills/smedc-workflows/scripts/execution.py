"""Derive remaining work from a frozen run and durable, scoped evidence.

This is a local work queue, not a scheduler, authorization decision or provider receipt.
"""
from __future__ import annotations

import hashlib
import re
from workflow import digest, manifest, regular


REPLY_STAGES = {"draft", "handoff_review_drafts", "publish_authorized"}


def historical_mail_binding(snapshot, run_id, binding):
    # A restored run exposes the effective mail switch. Accept an old checkpoint
    # only if this exact run and every other frozen field still hash identically.
    field = {"weekly-business-report": "delivery",
             "meituan-review-operations": "draftNotification"}.get(snapshot["workflowType"])
    config = snapshot["configuration"]
    if not field or config.get(field, {}).get("enabled") is not False:
        return False
    original = {**config, field: {**config[field], "enabled": True}}
    return binding == digest({"runId": run_id, "snapshot": {**snapshot, "configuration": original}})


def plan(value):
    run = value["run"]
    snapshot = run["snapshot"]
    kind = snapshot["workflowType"]
    config = snapshot["configuration"]
    if config["type"] != kind or not config["storeNames"]:
        raise ValueError("Frozen configuration/type required")
    run_id = run.get("runId", run.get("id"))
    if not run_id:
        raise ValueError("Central run ID required")
    binding = digest({"runId": run_id, "snapshot": snapshot})
    progress = value.get("progress", {})
    if progress and (progress.get("runId") != run_id or (
        progress.get("bindingHash") != binding
        and not historical_mail_binding(snapshot, run_id, progress.get("bindingHash"))
    )):
        raise ValueError("Progress belongs to another frozen run")
    tasks = []
    central_blocks = {}

    def add(task_id, stage, scope, dependencies=(), applicable=True):
        tasks.append({"id": task_id, "stage": stage, "scope": scope,
                      "scopeHash": digest(scope), "dependsOn": list(dependencies),
                      "applicable": applicable})
        return tasks[-1]

    base = {"storeNames": config["storeNames"], "window": snapshot["window"]}
    stages = manifest()["workflows"][kind]["stages"]
    if kind == "meituan-daily-ingestion":
        from menu import daily_scopes, weekly_index, weekly_state

        if run.get("yieldDaily"):
            raise ValueError("Reconcile and defer this stalled daily run before planning work")
        retry = run.get("attendanceRetry")
        if "attendanceRetrySourceRunId" in snapshot and (
                not retry or retry.get("sourceRunId") != snapshot["attendanceRetrySourceRunId"]):
            raise ValueError("Recover the original attendance-only session before planning work")
        if retry is not None:
            from attendance import scope_for
            if (not scope_for(snapshot) or not retry.get("sourceRunId") or retry["sourceRunId"] == run_id
                    or run.get("mode") != "scheduled" or not retry.get("observations")
                    or any(o["status"] not in ("confirmed", "observed_zero") for o in retry["observations"])
                    or retry.get("observationsHash") != digest(retry["observations"])):
                raise ValueError("Invalid attendance-only recovery evidence")
        updates = weekly_index(value)
        for key, scope in (() if retry is not None else daily_scopes(snapshot)):
            state, update = weekly_state(value, scope, updates) if "weekStart" in scope else ("due", None)
            previous = []
            for stage in stages:
                task_id = key + "/" + stage
                # A takeover checks the original job before considering any new export.
                applicable = state != "confirmed" and (
                    state != "pending" or stage in {"verify_published", "cleanup_confirmed_files"})
                if state == "confirmed" and update.get("runId") == run_id:
                    applicable = stage == "cleanup_confirmed_files"
                add(task_id, stage, scope, previous, applicable)
                if "weekStart" in scope:
                    tasks[-1]["weeklyUpdate"] = update
                if state not in {"due", "failed", "pending", "confirmed"}:
                    central_blocks[task_id] = "Reconcile weekly status: " + state
                previous = [task_id]
        from attendance import add_tasks
        add_tasks(value, add, central_blocks)
    elif kind == "meituan-review-operations":
        from review_policy import task

        source_task = task({"snapshot": snapshot, "enterpriseName": "workflow"})
        collections = []
        for mapping in source_task["sourceIdentityMappings"]:
            scope = {"window": snapshot["window"], **mapping}
            task_id = "collect/" + digest(scope)[:24]
            add(task_id, "collect", scope)
            collections.append(task_id)
        previous = collections
        for stage in stages[1:]:
            dependencies = previous
            applicable = True
            scope = base
            if stage in REPLY_STAGES:
                scope = {**base, "storeNames": source_task["replyWhitelist"]}
                applicable = bool(scope["storeNames"])
                if stage == "handoff_review_drafts":
                    delivery = config.get("wecomNotification", {})
                    chosen = {s for rule in delivery.get("rules", []) for s in rule["storeNames"]}
                    scope["storeNames"] = [s for s in scope["storeNames"] if s in chosen]
                    applicable = delivery.get("enabled", False) and bool(scope["storeNames"])
                    dependencies = ["workbook"]
                elif stage == "publish_authorized":
                    # Only the verified workbook gates publication, independently of WeCom.
                    dependencies = ["workbook"]
            elif stage == "archive_complete_run":
                dependencies = ["sync_and_readback", "handoff_review_drafts"]
            add(stage, stage, scope, dependencies, applicable)
            previous = [stage]
    else:
        previous = []
        for stage in stages:
            applicable = True
            if stage == "deliver_optional":
                applicable = config.get("wecomDelivery", {}).get("enabled", False)
            if stage == "retain_final_report":
                # Keep the verified file locally even when an enabled channel is unresolved.
                previous = ["verify_final"]
            add(stage, stage, base, previous, applicable)
            previous = [stage]

    # Keep the frozen snapshot, binding and old evidence intact. An obsolete
    # checkpoint is neither executable work nor a receipt for a WeCom handoff.
    completed = dict(progress.get("completed", {}))
    blocked = {**progress.get("blocked", {}), **central_blocks}
    if kind == "meituan-review-operations":
        completed.pop("notify_new_drafts", None)
        blocked.pop("notify_new_drafts", None)
    elif kind == "weekly-business-report" and not config.get("wecomDelivery", {}).get("enabled"):
        blocked.pop("deliver_optional", None)
    known = {t["id"] for t in tasks}
    if (set(completed) | set(blocked)) - known or set(completed) & set(progress.get("blocked", {})):
        raise ValueError("Unknown or contradictory work item")
    states = {}
    for item in tasks:
        key = item["id"]
        if item["stage"] == "import_attendance" and item["applicable"] and key in completed:
            raise ValueError("Refresh the central attendance receipt before completing this store-day")
        if "confirmedReceipt" in item:
            states[key] = "complete"
            blocked.pop(key, None)
        elif not item["applicable"]:
            states[key] = "not_applicable"
        elif key in central_blocks:
            states[key] = "blocked"
        elif key in completed:
            if "weeklyUpdate" in item and item["stage"] in {"verify_published", "cleanup_confirmed_files"} and (
                item["weeklyUpdate"]["status"] != "confirmed"
            ):
                raise ValueError("Weekly completion requires a central confirmation")
            record = completed[key]
            scope_matches = record.get("scopeHash") == item["scopeHash"]
            if key in REPLY_STAGES and re.fullmatch(
                r"1\.0\.(?:[0-9]|1[0-8])", snapshot.get("workflowPackageVersion", "")
            ):
                # Earlier planners recorded all collection stores on this work item.
                scope_matches |= record.get("scopeHash") == digest(base)
            if not scope_matches or not record.get("evidence"):
                raise ValueError("Completed work requires matching scope and durable evidence")
            for evidence in record["evidence"]:
                path = regular(evidence["path"])
                if hashlib.sha256(path.read_bytes()).hexdigest() != evidence["sha256"]:
                    raise ValueError("Work evidence changed; reconcile the original outcome")
            states[key] = "complete"
        elif key in blocked:
            if not isinstance(blocked[key], str) or not blocked[key].strip():
                raise ValueError("Blocked work requires an actionable reason")
            states[key] = "blocked"
        else:
            states[key] = "pending"
    terminal = {"complete", "not_applicable"}
    by_id = {t["id"]: t for t in tasks}

    def satisfied(key):
        return states[key] in terminal and all(satisfied(d) for d in by_id[key]["dependsOn"])

    for item in tasks:
        if states[item["id"]] == "complete" and any(not satisfied(d) for d in item["dependsOn"]):
            raise ValueError("Completed work has unfinished dependencies")
        item["state"] = states[item["id"]]
    runnable = [t for t in tasks if t["state"] == "pending" and all(satisfied(d) for d in t["dependsOn"])]
    result = {
        "schemaVersion": 1, "runId": run_id, "bindingHash": binding,
        "email": {"state": "not_applicable", "reason": "WORKFLOW_EMAIL_DISABLED"},
        "tasks": tasks, "next": runnable[0] if runnable else None,
        "remaining": sum(s not in terminal for s in states.values()),
        "blocked": blocked, "readyToSummarize": all(s in terminal for s in states.values()),
    }
    review = {t["id"] for t in tasks if t.get("awaitingReview")}
    files = {t["id"] for t in tasks if t.get("fileGap")}
    waiting = files | review | {t["id"] for t in tasks if t.get("awaitingClosure")}
    if (waiting and not run.get("leaseLost") and not (run.get("summary") or {}).get("unresolved")
            and {key for key, state in states.items() if state not in terminal} == waiting | {"attendance/cleanup"}
            and not any(a["state"] in ("intent", "unknown", "failed") for a in value.get("attendanceActions", []))):
        # No action was claimed for these gaps. Preserve original business
        # observations separately and do not expose employee or store details.
        if files and waiting == files:
            message = "[attendance:file] 乐才导出文件校验未通过，保留原件和原结果，请核对本机清单。"
        elif review or files:
            message = "[attendance:review] 日结人员、考勤部门、文件或覆盖待核，请核对本机清单。"
        else:
            message = "[attendance:not_closed] 日结收档尚未确认，保留原结果，随下一次定时任务复查。"
        result["readyForPartial"] = True
        result["partialSummary"] = {
            "phase": "finished", "status": "partial", "cleanup": "retained",
            "unresolved": [{"code": "WORKFLOW_SOURCE_UNAVAILABLE",
                            "nextStep": message}],
        }
    return result
