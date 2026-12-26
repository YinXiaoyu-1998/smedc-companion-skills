"""Read the page-query evidence that must accompany a primary original.

``observation`` is the *page readback* taken after the query finished and the
file was saved.  It is deliberately not derived from the workbook.  The caller
(an acceptance session) builds it from the visible controls and the manifest
row; these functions only check that it is complete and bound to the frozen
scope.  Codes are stable, uppercase and contain no business values.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .spec import (DATE_FIELDS, EXPORT_MODES, FILTER_READBACK, PRIMARY_DATASETS,
                   ROUTES)

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _text_list(value) -> list[str] | None:
    if (not isinstance(value, list) or not value
            or not all(isinstance(v, str) and v and v == v.strip() for v in value)
            or len(set(value)) != len(value)):
        return None
    return list(value)


def _aware(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo is not None else None


def check(frozen: dict, item: dict, observation, *, zero: bool = False) -> tuple[list[str], dict]:
    """Return (codes, context).  An empty list means the evidence is usable.

    ``zero=True`` is the dedicated path for a proven empty result: no export
    exists and the completed zero count was read twice and stayed the same.
    """
    codes: list[str] = []
    context: dict = {}
    if not isinstance(item, dict):
        return ["ITEM_INVALID"], context
    dataset = item.get("dataset")
    if dataset not in PRIMARY_DATASETS:
        return ["ADAPTER_UNKNOWN"], context
    context["dataset"] = dataset
    context["scopeHash"] = item.get("scopeHash")
    if not _text(item.get("scopeHash")):
        codes.append("ITEM_SCOPE_HASH_MISSING")

    if not isinstance(observation, dict):
        return ["OBSERVATION_INVALID"], context
    if observation.get("schemaVersion") != 1:
        codes.append("OBSERVATION_SCHEMA")
    if observation.get("dataset") != dataset:
        codes.append("OBSERVATION_DATASET_MISMATCH")
    if observation.get("scopeHash") != item.get("scopeHash"):
        codes.append("OBSERVATION_SCOPE_MISMATCH")
    if _text(observation.get("route")) != ROUTES[dataset]:
        codes.append("OBSERVATION_ROUTE_MISMATCH")

    adapter = item.get("adapterScope")
    if not isinstance(adapter, dict):
        codes.append("ADAPTER_SCOPE_MISSING")
        adapter = {}
    if dataset == "in_store_orders":
        snapshot = frozen.get("snapshot") if isinstance(frozen, dict) else None
        configuration = (snapshot or {}).get("configuration") or {}
        if configuration.get("orderScope") != "settled_only":
            codes.append("ORDER_SCOPE_MISMATCH")
    window = frozen.get("window") if isinstance(frozen, dict) else None
    if not isinstance(window, dict) or set(window) != {"startDate", "endDate"}:
        codes.append("FROZEN_WINDOW_INVALID")
        window = {}
    elif window.get("startDate") != window.get("endDate"):
        codes.append("WINDOW_NOT_SINGLE_DAY")
    if adapter.get("window") != window:
        codes.append("ADAPTER_SCOPE_MISMATCH")
    date = window.get("startDate")
    context["date"] = date

    query = observation.get("query")
    if not isinstance(query, dict):
        codes.append("OBSERVATION_QUERY_MISSING")
        query = {}
    if query.get("date") != date:
        codes.append("OBSERVATION_DATE_MISMATCH")
    if query.get("dateField") != DATE_FIELDS[dataset]:
        codes.append("OBSERVATION_DATE_FIELD_MISMATCH")

    expected_stores = _text_list(adapter.get("sourceStoreNames"))
    selected = _text_list(query.get("stores"))
    if expected_stores is None:
        codes.append("ADAPTER_STORES_MISSING")
    elif selected is None or sorted(selected) != sorted(expected_stores):
        codes.append("OBSERVATION_STORE_MISMATCH")
    context["stores"] = expected_stores or []

    filters = query.get("filters")
    if not isinstance(filters, dict):
        codes.append("OBSERVATION_FILTERS_MISSING")
        filters = {}
    if any(filters.get(key) != value
           for key, value in FILTER_READBACK[dataset].items()):
        codes.append("OBSERVATION_FILTER_MISMATCH")
    context["filters"] = filters

    account = observation.get("account")
    if not isinstance(account, dict):
        codes.append("OBSERVATION_ACCOUNT_MISSING")
        account = {}
    for key in ("accountRef", "group"):
        expected = adapter.get(key)
        if expected is not None and account.get(key) != expected:
            codes.append("OBSERVATION_ACCOUNT_MISMATCH")

    observed = _aware(observation.get("observedAt"))
    if observed is None:
        codes.append("OBSERVATION_TIME_INVALID")
    elif isinstance(frozen, dict) and frozen.get("executionDate"):
        if observed.astimezone(SHANGHAI).date().isoformat() != frozen["executionDate"]:
            codes.append("OBSERVATION_STALE")

    if query.get("loading") is not False:
        codes.append("OBSERVATION_QUERY_LOADING")
    if query.get("completed") is not True:
        codes.append("OBSERVATION_QUERY_NOT_COMPLETED")

    total = query.get("totalRows")
    if type(total) is not int or total < 0:
        codes.append("OBSERVATION_TOTAL_INVALID")
    context["totalRows"] = total
    context["zero"] = bool(zero)

    if zero:
        if total != 0:
            codes.append("ZERO_ROW_COUNT")
        if observation.get("export") not in (None, {}):
            codes.append("ZERO_EXPORT_PRESENT")
        if observation.get("file") not in (None, {}) or observation.get("files") not in (None, []):
            codes.append("ZERO_FILE_PRESENT")
        reads = observation.get("zero")
        reads = reads.get("reads") if isinstance(reads, dict) else None
        shaped = (isinstance(reads, list) and len(reads) == 2
                  and all(isinstance(item, dict) for item in reads))
        if not shaped:
            codes.append("ZERO_READBACK_MISSING")
        else:
            def snap(item):
                return (item.get("loading"), item.get("completed"), item.get("totalRows"))
            first, second = snap(reads[0]), snap(reads[1])
            if any(loading is not False or completed is not True or type(rows) is not int or rows != 0
                   for loading, completed, rows in (first, second)):
                codes.append("ZERO_READBACK_UNSTABLE")
            context["reads"] = list(reads)
    else:
        if total == 0:
            codes.append("ZERO_REQUIRES_ZERO_EVIDENCE")
        export = observation.get("export")
        if not isinstance(export, dict):
            codes.append("OBSERVATION_EXPORT_MISSING")
            export = {}
        mode = export.get("mode")
        if mode not in EXPORT_MODES:
            codes.append("OBSERVATION_EXPORT_MODE")
        if not _text(export.get("status")):
            codes.append("OBSERVATION_EXPORT_STATUS")
        if mode == "manifest":
            if not _text(export.get("taskName")):
                codes.append("OBSERVATION_MANIFEST_TASK_MISSING")
            if export.get("status") != "导出完成":
                codes.append("OBSERVATION_MANIFEST_NOT_READY")
            if export.get("newItems") != 1:
                codes.append("OBSERVATION_MANIFEST_NOT_UNIQUE")
        context["export"] = export

    if "runId" in observation and observation["runId"] != frozen.get("runId"):
        codes.append("OBSERVATION_RUN_MISMATCH")
    return codes, context
