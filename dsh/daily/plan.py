"""Turn a frozen daily snapshot into a local-only, dynamically expanded plan.

The shared ``skills/smedc-workflows/scripts/execution.py`` + ``menu.py`` are
imported at call time.  They decide the denominator (days, store x dataset,
weeklyUpdates); this module only projects their tasks onto the two local
stages and adds adapter hints.  No number of scopes is written as a constant.
"""

from __future__ import annotations

import importlib
from pathlib import Path
import sys

from .inputs import DAILY_DATASETS, MENU_DATASETS, plan_value
from .util import DailyError, digest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_SCRIPTS = ROOT / "skills" / "smedc-workflows" / "scripts"
LOCAL_STAGES = ("collect", "validate_original")
OTHER_STAGES = ("upload", "verify_published", "cleanup_confirmed_files")

_PLAN_DATASETS = DAILY_DATASETS | {"coupon_redemptions_partial"}
_ADAPTERS = _PLAN_DATASETS - {"dish_catalog", "cost_cards"}


def shared_modules():
    """Load the shared planner from this checkout, never another host's copy."""
    if not WORKFLOW_SCRIPTS.is_dir():
        raise DailyError("workflow_scripts_missing")
    entry = str(WORKFLOW_SCRIPTS)
    if entry not in sys.path:
        sys.path.insert(0, entry)
    execution = importlib.import_module("execution")
    menu = importlib.import_module("menu")
    for module in (execution, menu):
        origin = Path(getattr(module, "__file__", "")).resolve()
        if origin.parent != WORKFLOW_SCRIPTS.resolve():
            raise DailyError("workflow_scripts_origin_mismatch")
    return execution, menu


def _adapter_scope(frozen: dict, scope: dict, dataset: str) -> dict:
    """Adapter-facing deterministic scope, without mutating the shared scope."""
    if dataset in MENU_DATASETS | {"coupon_redemptions_partial"} and "sourceStoreNames" in scope:
        return {
            "dataset": dataset,
            "storeNames": scope.get("storeNames", []),
            "sourceStoreNames": list(scope.get("sourceStoreNames", [])),
            "accountRef": scope.get("accountRef"),
            "group": scope.get("group"),
            "window": scope.get("window"),
            **({"weekStart": scope["weekStart"]} if "weekStart" in scope else {}),
            **({"refreshId": scope["refreshId"]} if "refreshId" in scope else {}),
        }
    integration = frozen["snapshot"]["integration"]
    by_store = {}
    for mapping in integration.get("storeMappings", []):
        source = mapping.get("source", {})
        if source.get("product") == "meituan_erp" and mapping.get("storeName") in scope.get("storeNames", []):
            by_store.setdefault(mapping["storeName"], []).append(source)
    source_names = []
    account_refs = set()
    groups = set()
    account_index = {
        account.get("accountRef"): account for account in integration.get("sourceAccounts", [])
        if account.get("product") == "meituan_erp"
    }
    for store in scope.get("storeNames", []):
        matches = by_store.get(store, [])
        if len(matches) != 1:
            raise DailyError("store_mapping_not_unique")
        source = matches[0]
        source_names.append(source["sourceStoreName"])
        account_refs.add(source.get("accountRef"))
        account = account_index.get(source.get("accountRef"), {})
        groups.add(account.get("sourceGroupName") or account.get("sourceEnterpriseName") or "")
    return {
        "dataset": dataset,
        "storeNames": list(scope.get("storeNames", [])),
        "sourceStoreNames": source_names,
        "accountRef": next(iter(account_refs)) if len(account_refs) == 1 else None,
        "group": next(iter(groups)) if len(groups) == 1 else None,
        "window": scope.get("window"),
    }


def _state(item: dict, blocked: dict) -> str:
    collect_state = item["states"]["collect"]
    weekly = item.get("weeklyUpdate")
    if collect_state == "pending":
        return "ready"
    if collect_state == "blocked":
        return "blocked"
    if collect_state == "complete":
        return "complete"
    if collect_state == "not_applicable":
        if weekly and weekly.get("status") == "confirmed":
            return "skipped_weekly_confirmed"
        if weekly and weekly.get("status") == "pending":
            return "pending_weekly_action"
        return "not_applicable"
    return "blocked"


def build(frozen: dict) -> dict:
    execution, _menu = shared_modules()
    try:
        shared = execution.plan(plan_value(frozen))
    except (ValueError, KeyError, TypeError) as error:
        raise DailyError("plan_rejected", str(error)[:160]) from error
    if shared.get("runId") != frozen["runId"]:
        raise DailyError("plan_binding_mismatch")

    grouped: dict[str, dict] = {}
    blocked_messages = shared.get("blocked", {})
    for task in shared.get("tasks", []):
        stage = task.get("stage")
        if stage not in LOCAL_STAGES:
            continue
        if not task["id"].endswith("/" + stage):
            raise DailyError("plan_task_shape_invalid")
        scope_id = task["id"][:-len(stage) - 1]
        entry = grouped.setdefault(scope_id, {
            "scopeId": scope_id,
            "dataset": task["scope"].get("dataset"),
            "scopeHash": task["scopeHash"],
            "scope": task["scope"],
            "states": {},
            "blocked": None,
            "weeklyUpdate": None,
            "taskIds": [],
        })
        entry["states"][stage] = task["state"]
        entry["taskIds"].append(task["id"])
        entry["blocked"] = entry["blocked"] or blocked_messages.get(task["id"])
        update = task.get("weeklyUpdate") if "weekStart" in task["scope"] else None
        if isinstance(update, dict):
            entry["weeklyUpdate"] = {
                "dataset": update.get("dataset"),
                "storeName": update.get("storeName"),
                "accountRef": update.get("accountRef"),
                "weekStart": update.get("weekStart"),
                "status": update.get("status"),
                "actionId": update.get("actionId"),
                "runId": update.get("runId"),
            }

    items = []
    for scope_id, entry in grouped.items():
        dataset = entry["dataset"]
        if dataset not in _PLAN_DATASETS:
            raise DailyError("plan_unknown_dataset")
        state = _state(entry, blocked_messages)
        if state == "ready" and dataset not in _ADAPTERS:
            adapter_state = "adapter_missing"
        else:
            adapter_state = "available" if dataset in _ADAPTERS else "none"
        adapter_scope = _adapter_scope(frozen, entry["scope"], dataset) if state == "ready" else None
        items.append({
            **entry,
            "adapterState": adapter_state,
            "adapterScope": adapter_scope,
            "planState": state,
            "local": state == "ready",
        })
    # Stable ordering: base datasets first, then by dataset/scope id.  This is
    # only presentation; every scope keeps the shared scope hash.
    items.sort(key=lambda item: (item["dataset"], item["scopeId"]))

    counts = {
        "scopes": len(items),
        "ready": sum(item["planState"] == "ready" for item in items),
        "readyWithAdapter": sum(item["planState"] == "ready" and item["adapterState"] == "available"
                                for item in items),
        "adapterMissing": sum(item["adapterState"] == "adapter_missing" for item in items),
        "weeklySkipped": sum(item["planState"] == "skipped_weekly_confirmed" for item in items),
        "weeklyPending": sum(item["planState"] == "pending_weekly_action" for item in items),
        "blocked": sum(item["planState"] == "blocked" for item in items),
        "notApplicable": sum(item["planState"] == "not_applicable" for item in items),
        "complete": sum(item["planState"] == "complete" for item in items),
    }

    upload = [task for task in shared.get("tasks", []) if task.get("stage") == "upload"]
    return {
        "schemaVersion": 1,
        "mode": "readonly_local_drill",
        "workflowId": frozen["workflowId"],
        "runId": frozen["runId"],
        "frozenDigest": frozen["frozenDigest"],
        "executionDate": frozen["executionDate"],
        "window": frozen["window"],
        "versions": {
            "configurationVersion": frozen["configurationVersion"],
            "integrationVersion": frozen["integrationVersion"],
            "workflowPackageVersion": frozen["snapshot"]["workflowPackageVersion"],
        },
        "timezone": "Asia/Shanghai",
        "counts": counts,
        "items": items,
        "localStages": list(LOCAL_STAGES),
        "outOfScopeStages": list(OTHER_STAGES),
        "centralTasks": {
            "total": len(shared.get("tasks", [])),
            "upload": len(upload),
            "uploadPending": sum(task.get("state") == "pending" for task in upload),
        },
        "notice": "local_readonly_no_upload: every central stage is out of scope",
        "planDigest": digest({
            "frozenDigest": frozen["frozenDigest"],
            "counts": counts,
            "items": [[item["scopeId"], item["scopeHash"], item["planState"],
                       item["adapterState"], item["states"]] for item in items],
        }),
    }


def summary_only(plan_document: dict) -> dict:
    return {key: plan_document[key] for key in
            ("schemaVersion", "mode", "workflowId", "runId", "frozenDigest",
             "executionDate", "window", "versions", "counts", "planDigest",
             "outOfScopeStages", "notice")}
