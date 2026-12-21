"""Derive remaining work from a frozen run and durable, scoped evidence.

This is a local work queue, not a scheduler, authorization decision or provider receipt.
"""
from __future__ import annotations

import hashlib
import re
from workflow import digest, manifest, regular


REPLY_STAGES = {"draft", "notify_new_drafts", "handoff_review_drafts", "publish_authorized"}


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
    if progress and (progress.get("runId") != run_id or progress.get("bindingHash") != binding):
        raise ValueError("Progress belongs to another frozen run")
    tasks = []
    central_blocks = {}

    def add(task_id, stage, scope, dependencies=(), applicable=True):
        tasks.append({"id": task_id, "stage": stage, "scope": scope,
                      "scopeHash": digest(scope), "dependsOn": list(dependencies),
                      "applicable": applicable})

    base = {"storeNames": config["storeNames"], "window": snapshot["window"]}
    stages = manifest()["workflows"][kind]["stages"]
    if kind == "meituan-daily-ingestion":
        from menu import daily_scopes, weekly_index, weekly_state

        updates = weekly_index(value)
        for key, scope in daily_scopes(snapshot):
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
                if stage == "notify_new_drafts":
                    applicable = applicable and config.get("draftNotification", {}).get("enabled", False)
                elif stage == "handoff_review_drafts":
                    # Both channels refer to the same frozen drafts. A blocked
                    # mailbox cannot suppress delivery to configured conversations.
                    delivery = config.get("wecomNotification", {})
                    chosen = {s for rule in delivery.get("rules", []) for s in rule["storeNames"]}
                    scope["storeNames"] = [s for s in scope["storeNames"] if s in chosen]
                    applicable = delivery.get("enabled", False) and bool(scope["storeNames"])
                    dependencies = ["workbook"]
                elif stage == "publish_authorized":
                    # Mail failure must not block publication or synchronization.
                    dependencies = ["workbook"]
            elif stage == "archive_complete_run":
                dependencies = ["sync_and_readback", "notify_new_drafts", "handoff_review_drafts"]
            add(stage, stage, scope, dependencies, applicable)
            previous = [stage]
    else:
        previous = []
        for stage in stages:
            applicable = True
            if stage == "deliver_optional":
                applicable = config.get("delivery", {}).get("enabled", False) or config.get(
                    "wecomDelivery", {}
                ).get("enabled", False)
            if stage == "retain_final_report":
                # Keep the verified file locally even when an enabled channel is unresolved.
                previous = ["verify_final"]
            add(stage, stage, base, previous, applicable)
            previous = [stage]

    completed = progress.get("completed", {})
    blocked = {**progress.get("blocked", {}), **central_blocks}
    known = {t["id"] for t in tasks}
    if (set(completed) | set(blocked)) - known or set(completed) & set(progress.get("blocked", {})):
        raise ValueError("Unknown or contradictory work item")
    states = {}
    for item in tasks:
        key = item["id"]
        if not item["applicable"]:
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
    return {
        "schemaVersion": 1, "runId": run_id, "bindingHash": binding,
        "tasks": tasks, "next": runnable[0] if runnable else None,
        "remaining": sum(s not in terminal for s in states.values()),
        "blocked": blocked, "readyToSummarize": all(s in terminal for s in states.values()),
    }
