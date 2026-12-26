"""Semantic readback checks for the 自助营业取数 page before any export.

The browser adapter (dsh/page) turns the current accessibility observation into
this small JSON contract.  These functions are pure so that every negative
case is reproducible without a live merchant page.
"""

from __future__ import annotations

from .util import DailyError

BUSINESS_PAGE = "自助营业取数"
BUSINESS_PLAN = "全量数据"
BUSINESS_FILTERS = {"退单状态": "全部", "订单分类": "全部", "订单来源": "全部"}


def expectation(frozen: dict, item: dict, baseline: dict) -> dict:
    adapter = item.get("adapterScope") or {}
    return {
        "date": frozen["window"]["startDate"],
        "stores": list(adapter.get("sourceStoreNames") or []),
        "fields": list(baseline.get("headers") or []),
        "rows": baseline.get("rows"),
        "filters": dict(BUSINESS_FILTERS),
    }


def _as_date(value):
    return value.get("start") if isinstance(value, dict) else value


def evaluate(expected: dict, readback: dict) -> dict:
    """Return counts/codes; only a clean, settled, non-zero readback may export."""
    codes = set()
    counts = {"missingStores": 0, "extraStores": 0, "missingMetrics": 0, "extraMetrics": 0}
    if not isinstance(readback, dict):
        return {"ok": False, "codes": ["READBACK_SHAPE"], **counts,
                "resultCount": None, "readyToExport": False, "zeroCandidate": False}

    if readback.get("page") != BUSINESS_PAGE:
        codes.add("PAGE_MISMATCH")
    if readback.get("plan") != BUSINESS_PLAN:
        codes.add("PLAN_MISMATCH")
    date_value = readback.get("date")
    if isinstance(date_value, dict):
        actual_start, actual_end = date_value.get("start"), date_value.get("end")
    else:
        actual_start = actual_end = date_value
    if actual_start != expected["date"] or actual_end != expected["date"]:
        codes.add("DATE_MISMATCH")

    stores = readback.get("stores")
    store_names = []
    if not isinstance(stores, list) or not all(isinstance(row, dict) for row in stores):
        codes.add("STORE_READBACK_SHAPE")
        stores = []
    else:
        for row in stores:
            name = row.get("name")
            if not isinstance(name, str) or not name:
                codes.add("STORE_READBACK_SHAPE")
                continue
            store_names.append(name)
        if len(set(store_names)) != len(store_names):
            codes.add("AMBIGUOUS_STORE")
        ids = [row.get("id") for row in stores if isinstance(row.get("id"), str) and row.get("id")]
        if len(ids) != len(set(ids)):
            codes.add("AMBIGUOUS_STORE")
        if len(ids) != len({row.get("id") for row in stores if row.get("id") is not None}):
            codes.add("STORE_ID_SHAPE")
    wanted = set(expected["stores"])
    have = set(store_names)
    counts["missingStores"] = len(wanted - have)
    counts["extraStores"] = len(have - wanted)
    if counts["missingStores"]:
        codes.add("MISSING_STORE")
    if counts["extraStores"]:
        codes.add("EXTRA_STORE")
    if isinstance(readback.get("storeCount"), int) and readback["storeCount"] != len(store_names):
        codes.add("STORE_COUNT_MISMATCH")
    if len(store_names) != len(expected["stores"]) and not (counts["missingStores"] or counts["extraStores"]):
        codes.add("STORE_COUNT_MISMATCH")

    fields = readback.get("fields")
    expected_fields = expected["fields"]
    if not isinstance(fields, list) or not all(isinstance(v, str) for v in fields):
        codes.add("METRICS_SHAPE")
        fields = []
    if len(set(fields)) != len(fields):
        codes.add("DUPLICATE_METRIC")
    counts["missingMetrics"] = len(set(expected_fields) - set(fields))
    counts["extraMetrics"] = len(set(fields) - set(expected_fields))
    if counts["missingMetrics"]:
        codes.add("MISSING_METRIC")
    if counts["extraMetrics"]:
        codes.add("EXTRA_METRIC")

    filters = readback.get("filters")
    if not isinstance(filters, dict) or any(filters.get(k) != v for k, v in expected["filters"].items()):
        codes.add("FILTER_MISMATCH")

    if readback.get("loading") is not False or readback.get("queryCompleted") is not True:
        codes.add("QUERY_NOT_COMPLETE")
    count = readback.get("resultCount")
    if type(count) is not int or count < 0:
        codes.add("COUNT_UNKNOWN")
    elif expected.get("rows") is not None and count > 0 and count != expected["rows"]:
        codes.add("COUNT_MISMATCH")

    ok = not codes
    return {
        "ok": ok,
        "codes": sorted(codes),
        "missingStores": counts["missingStores"],
        "extraStores": counts["extraStores"],
        "missingMetrics": counts["missingMetrics"],
        "extraMetrics": counts["extraMetrics"],
        "resultCount": count if type(count) is int else None,
        "readyToExport": ok and count > 0,
        "zeroCandidate": ok and count == 0,
    }


def require_export_ready(outcome: dict) -> None:
    """Gate placed directly before the export control is armed."""
    if not isinstance(outcome, dict) or outcome.get("readyToExport") is not True:
        raise DailyError("readback_not_export_ready")


def zero_query_hash(readback: dict) -> str:
    """Stable digest of the completed zero query (not the whole page chrome)."""
    from .util import digest

    return digest({
        "page": readback.get("page"), "plan": readback.get("plan"),
        "date": _as_date(readback.get("date")), "stores": readback.get("stores"),
        "fields": readback.get("fields"), "filters": readback.get("filters"),
        "resultCount": readback.get("resultCount"),
    })
