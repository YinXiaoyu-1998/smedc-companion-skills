"""Freeze the read-only daily-ingestion input exactly once.

The input is a *local* document assembled from read-only workflow configuration
and status queries.  This module never calls a service.  It only accepts the
daily-ingestion workflow, requires the version fields that make the local
exercise reproducible, and binds the frozen values with a digest so that a
later process cannot quietly mix today's configuration into yesterday's plan.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

from .util import DailyError, digest

SHANGHAI = ZoneInfo("Asia/Shanghai")
DAILY_TYPE = "meituan-daily-ingestion"
DAILY_DATASETS = frozenset({
    "business", "dishes", "in_store_orders", "takeaway_orders", "combo_sales",
    "delivery_ledger", "item_sales", "coupon_redemptions", "store_dish_catalog",
    "store_cost_cards", "dish_catalog", "cost_cards",
})
MENU_DATASETS = frozenset({
    "item_sales", "coupon_redemptions", "store_dish_catalog", "store_cost_cards",
    "dish_catalog", "cost_cards",
})

# Only the daily-ingestion configuration shape is admitted.  Review drafts,
# email recipients and weekly-report delivery fields are deliberately not
# accepted here (and would indicate a different workflow anyway).
_CONFIG_KEYS = frozenset({
    "schemaVersion", "type", "storeNames", "notificationPolicy", "datasets",
    "orderScope", "cleanupPolicy", "menuVersion", "hqAccountRef",
    "wecomNotification", "refreshId", "refreshWeekly",
})
_WEEKLY_FORBIDDEN = frozenset({
    "channels", "publication", "brandFacts", "tone", "draftNotification",
    "delivery", "wecomDelivery", "groups", "executionPolicy",
    "ignoredReviewIdentities",
})
_STATUS_KEYS = frozenset({"workflowId", "observedAt", "weeklyUpdates"})


def _date(value: str, code: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise DailyError(code) from error
    if parsed.isoformat() != value:
        raise DailyError(code)
    return parsed


def _version(value, code: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise DailyError(code)
    text = str(value).strip()
    if not text.isdecimal() or int(text) <= 0:
        raise DailyError(code)
    return text


def _timestamp(value: str, code: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError, AttributeError) as error:
        raise DailyError(code) from error
    if parsed.tzinfo is None:
        raise DailyError(code)
    return parsed


def _string_list(value, code: str, *, allow_empty: bool = False) -> list[str]:
    if (not isinstance(value, list) or (not value and not allow_empty)
            or not all(isinstance(item, str) and item and item == item.strip() for item in value)
            or len(set(value)) != len(value)):
        raise DailyError(code)
    return list(value)


def _validate_weekly(value, execution: date, week_start: date | None) -> list[dict]:
    if not isinstance(value, list):
        raise DailyError("weekly_updates_invalid")
    statuses = {"due", "failed", "pending", "confirmed"}
    for row in value:
        if not isinstance(row, dict):
            raise DailyError("weekly_updates_invalid")
        if row.get("dataset") not in MENU_DATASETS:
            raise DailyError("weekly_updates_invalid")
        if row.get("status") not in statuses:
            raise DailyError("weekly_updates_invalid")
        _date(row.get("weekStart"), "weekly_updates_invalid")
        if week_start is not None and row.get("weekStart") != week_start.isoformat():
            raise DailyError("weekly_updates_week_mismatch")
        if not isinstance(row.get("accountRef"), str) or not row["accountRef"]:
            raise DailyError("weekly_updates_invalid")
        if row.get("status") in {"confirmed", "failed", "pending"} and not row.get("actionId"):
            raise DailyError("weekly_updates_action_missing")
        if "storeName" in row and (not isinstance(row["storeName"], str) or not row["storeName"]):
            raise DailyError("weekly_updates_invalid")
    return value


def validate(payload: dict) -> dict:
    """Validate a draft readback and return a complete, digest-bound input."""
    if not isinstance(payload, dict) or payload.get("schemaVersion") != 1:
        raise DailyError("input_schema_invalid")
    if payload.get("workflowType") != DAILY_TYPE:
        raise DailyError("wrong_workflow_type")

    for field in ("workflowId", "runId"):
        if not isinstance(payload.get(field), str) or not payload[field].strip():
            raise DailyError("input_" + field + "_missing")
    enterprise = payload.get("enterprise")
    if (not isinstance(enterprise, dict)
            or not all(isinstance(enterprise.get(k), str) and enterprise[k].strip()
                       for k in ("key", "name"))):
        raise DailyError("enterprise_identity_missing")

    configuration = payload.get("configuration")
    if not isinstance(configuration, dict) or configuration.get("type") != DAILY_TYPE:
        raise DailyError("wrong_workflow_type")
    if set(configuration) - _CONFIG_KEYS or _WEEKLY_FORBIDDEN & set(configuration):
        raise DailyError("non_daily_configuration_field")
    datasets = _string_list(configuration.get("datasets"), "datasets_invalid")
    if set(datasets) - DAILY_DATASETS:
        raise DailyError("unknown_dataset")
    stores = _string_list(configuration.get("storeNames"), "stores_invalid")
    if not stores:
        raise DailyError("stores_invalid")

    window = payload.get("window")
    if not isinstance(window, dict) or set(window) != {"startDate", "endDate"}:
        raise DailyError("window_invalid")
    start = _date(window["startDate"], "window_invalid")
    end = _date(window["endDate"], "window_invalid")
    execution = _date(payload.get("executionDate"), "execution_date_invalid")
    if start != end or end != execution - timedelta(days=1):
        raise DailyError("window_invalid")
    if payload.get("timezone") != "Asia/Shanghai":
        raise DailyError("timezone_invalid")
    if end - start > timedelta(days=0):
        # Daily ingestion freezes one previous business day; historical
        # multi-day batches belong to the standalone download skills.
        raise DailyError("window_invalid")
    week_start_value = payload.get("weekStart")
    week_start = (_date(week_start_value, "week_start_invalid")
                  if week_start_value is not None else None)
    if week_start is not None and week_start.weekday() != 0:
        raise DailyError("week_start_invalid")
    if week_start is not None and not (week_start <= execution < week_start + timedelta(days=7)):
        raise DailyError("week_start_invalid")
    if MENU_DATASETS & set(datasets):
        if week_start is None:
            raise DailyError("week_start_required")
        if configuration.get("menuVersion") != 1:
            raise DailyError("menu_version_required")
        package = payload.get("workflowPackageVersion")
        if not isinstance(package, str) or not re.fullmatch(r"\d+\.\d+\.\d+", package):
            raise DailyError("workflow_package_version_invalid")
        if package not in {"1.1.0", "1.2.0", "1.3.0"}:
            raise DailyError("menu_package_incompatible")
        for dataset in ("dish_catalog", "cost_cards"):
            if dataset in datasets and not configuration.get("hqAccountRef"):
                raise DailyError("hq_account_ref_required")
    else:
        package = payload.get("workflowPackageVersion")
        if not isinstance(package, str) or not re.fullmatch(r"\d+\.\d+\.\d+", package):
            raise DailyError("workflow_package_version_invalid")

    integration = payload.get("integration")
    if not isinstance(integration, dict):
        raise DailyError("integration_invalid")
    accounts = integration.get("sourceAccounts")
    mappings = integration.get("storeMappings")
    if not isinstance(accounts, list) or not isinstance(mappings, list):
        raise DailyError("integration_invalid")
    erp_accounts = {item.get("accountRef") for item in accounts
                    if isinstance(item, dict) and item.get("product") == "meituan_erp"}
    for account in accounts:
        if not isinstance(account, dict) or not isinstance(account.get("accountRef"), str) or not account["accountRef"]:
            raise DailyError("integration_invalid")
    if not erp_accounts:
        raise DailyError("erp_account_missing")
    if len(erp_accounts) != sum(a.get("product") == "meituan_erp" for a in accounts):
        raise DailyError("erp_account_ambiguous")
    names, ids = set(), set()
    by_store: dict[str, list[dict]] = {}
    for mapping in mappings:
        if not isinstance(mapping, dict) or not isinstance(mapping.get("storeName"), str):
            raise DailyError("integration_invalid")
        source = mapping.get("source")
        if not isinstance(source, dict):
            raise DailyError("integration_invalid")
        if source.get("product") == "meituan_erp":
            if source.get("accountRef") not in erp_accounts:
                raise DailyError("mapping_account_unknown")
            # ERP mappings have a required source name and an optional ID.
            for field in ("sourceStoreName", "sourceStoreId"):
                if field == "sourceStoreId" and field not in source:
                    continue
                if not isinstance(source.get(field), str) or not source[field].strip():
                    raise DailyError("mapping_incomplete")
            for field, seen in (("sourceStoreName", names), ("sourceStoreId", ids)):
                if field in source:
                    key = (source["accountRef"], source[field].strip())
                    if key in seen:
                        raise DailyError("store_mapping_not_unique")
                    seen.add(key)
            by_store.setdefault(mapping["storeName"], []).append(source)
    for store in stores:
        if len(by_store.get(store, [])) != 1:
            # An ambiguous or missing source store is a blocked preflight, not
            # a reason to guess or widen scope.
            raise DailyError("store_mapping_not_unique")

    if len({by_store[name][0]["accountRef"] for name in stores}) != 1:
        raise DailyError("multiple_erp_accounts_require_separate_scopes")
    if "in_store_orders" in datasets and configuration.get("orderScope") != "settled_only":
        raise DailyError("settled_only_required")
    if payload.get("refreshId"):
        raise DailyError("weekly_refresh_not_allowed")
    status = payload.get("status")
    if not isinstance(status, dict) or set(status) - _STATUS_KEYS:
        raise DailyError("status_invalid")
    if status.get("workflowId") != payload["workflowId"]:
        raise DailyError("status_workflow_mismatch")
    observed_at = _timestamp(status.get("observedAt"), "status_observed_at_invalid")
    if observed_at.astimezone(SHANGHAI).date() != execution:
        # weekly due/failed rows are only valid on the frozen Shanghai day.
        raise DailyError("weekly_updates_stale")
    updates = _validate_weekly(status.get("weeklyUpdates", []), execution, week_start)
    configuration_version = _version(payload.get("configurationVersion"), "configuration_version_missing")
    integration_version = _version(payload.get("integrationVersion"), "integration_version_missing")

    snapshot = {
        "workflowType": DAILY_TYPE,
        "workflowPackageVersion": payload["workflowPackageVersion"],
        "configurationVersion": configuration_version,
        "integrationVersion": integration_version,
        "configuration": configuration,
        "window": {"startDate": window["startDate"], "endDate": window["endDate"]},
        "executionDate": payload["executionDate"],
        "timezone": "Asia/Shanghai",
        "integration": integration,
    }
    if week_start is not None:
        snapshot["weekStart"] = week_start.isoformat()
    frozen = {
        "schemaVersion": 1,
        "mode": "readonly_local_drill",
        "enterprise": {"key": enterprise["key"], "name": enterprise["name"]},
        "workflowId": payload["workflowId"],
        "runId": payload["runId"],
        "configurationVersion": configuration_version,
        "integrationVersion": integration_version,
        "executionDate": payload["executionDate"],
        "window": snapshot["window"],
        "snapshot": snapshot,
        "status": {
            "workflowId": status["workflowId"],
            "observedAt": status["observedAt"],
            "weeklyUpdates": updates,
        },
        "sourceSha256": digest(payload),
    }
    frozen["frozenDigest"] = binding_digest(frozen)
    return frozen


def binding_digest(frozen: dict) -> str:
    """Digest exactly the values a local plan may not silently change."""
    return digest({
        "enterprise": frozen["enterprise"],
        "workflowId": frozen["workflowId"],
        "runId": frozen["runId"],
        "snapshot": frozen["snapshot"],
        "status": frozen["status"],
    })


def check_frozen(frozen: dict) -> dict:
    """Re-validate a persisted frozen document (never trust the file alone)."""
    if not isinstance(frozen, dict) or frozen.get("schemaVersion") != 1:
        raise DailyError("frozen_invalid")
    if frozen.get("mode") != "readonly_local_drill":
        raise DailyError("mode_invalid")
    if frozen.get("frozenDigest") != binding_digest(frozen):
        raise DailyError("frozen_digest_mismatch")
    # Re-run the substantive validation from the bound snapshot.
    payload = {
        "schemaVersion": 1,
        "workflowType": frozen["snapshot"].get("workflowType"),
        "enterprise": frozen.get("enterprise"),
        "workflowId": frozen.get("workflowId"),
        "runId": frozen.get("runId"),
        "configurationVersion": frozen.get("configurationVersion"),
        "integrationVersion": frozen.get("integrationVersion"),
        "workflowPackageVersion": frozen["snapshot"].get("workflowPackageVersion"),
        "executionDate": frozen.get("executionDate"),
        "window": frozen.get("window"),
        "timezone": frozen["snapshot"].get("timezone"),
        "weekStart": frozen["snapshot"].get("weekStart"),
        "configuration": frozen["snapshot"].get("configuration"),
        "integration": frozen["snapshot"].get("integration"),
        "status": frozen.get("status"),
    }
    revalidated = validate(payload)
    if revalidated["frozenDigest"] != frozen["frozenDigest"]:
        raise DailyError("frozen_digest_mismatch")
    return frozen


def plan_value(frozen: dict) -> dict:
    """The argument shape expected by the shared ``execution.plan``."""
    return {
        "run": {
            "workflowId": frozen["workflowId"],
            "runId": frozen["runId"],
            "snapshot": frozen["snapshot"],
        },
        "status": frozen["status"],
        "progress": {},
    }
