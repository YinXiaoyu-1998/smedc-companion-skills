"""Zero-row evidence: a completed query, not an empty spreadsheet.

A missing store, a still-loading table, a timeout or an empty download is never
turned into "zero".  The evidence object carries the same tenant/source store,
date, filter and account as the frozen scope and a digest over those fields.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .inputs import MENU_DATASETS
from .plan import shared_modules
from .util import DailyError, digest

SHANGHAI = ZoneInfo("Asia/Shanghai")
BUSINESS_FILTERS = {
    "view": "自助营业取数",
    "plan": "全量数据",
    "退单状态": "全部",
    "订单分类": "全部",
    "订单来源": "全部",
}


def base_dataset(dataset: str) -> str:
    return "coupon_redemptions" if dataset == "coupon_redemptions_partial" else dataset


def scope_date(item: dict) -> str:
    """The business day a zero-result query would witness."""
    window = item["scope"].get("window")
    if window:
        return window["startDate"]
    return item["scope"].get("weekStart") or item.get("executionDate")


def expected(frozen: dict, item: dict) -> dict:
    dataset = item["dataset"]
    base = base_dataset(dataset)
    if dataset in MENU_DATASETS or dataset == "coupon_redemptions_partial":
        _execution, menu = shared_modules()
        filters = menu.FILTERS[base]
        stores = list(item["scope"].get("sourceStoreNames", []))
        account = item["scope"].get("accountRef")
    else:
        filters = BUSINESS_FILTERS if dataset == "business" else None
        adapter_scope = item.get("adapterScope") or {}
        stores = list(adapter_scope.get("sourceStoreNames", []))
        account = adapter_scope.get("accountRef")
    if dataset in {"store_dish_catalog", "store_cost_cards", "dish_catalog", "cost_cards"}:
        raise DailyError("weekly_zero_not_allowed")
    window = item["scope"].get("window")
    day = window["startDate"] if window else item["scope"].get("weekStart")
    return {
        "dataset": base,
        "date": day,
        "storeNames": stores,
        "accountRef": account,
        "filters": filters,
        "partial": dataset == "coupon_redemptions_partial",
    }


def _parse_shanghai(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(hours=8):
        return None
    return parsed


def build(frozen: dict, item: dict, *, observed_at: str, query_hash: str,
          row_count=0, query_completed=True, loading=False) -> dict:
    """Build a zero evidence object, or raise ``zero_evidence_invalid``."""
    expected_context = expected(frozen, item)
    if type(row_count) is not int or row_count != 0:
        raise DailyError("zero_evidence_row_count")
    if query_completed is not True or loading is not False:
        raise DailyError("zero_query_not_complete")
    observed = _parse_shanghai(observed_at)
    if observed is None or observed.date().isoformat() != frozen["executionDate"]:
        raise DailyError("zero_observation_not_current")
    if expected_context["partial"] and observed.time() == datetime.min.time():
        raise DailyError("zero_partial_cutoff_invalid")
    if not (isinstance(query_hash, str) and len(query_hash) == 64
            and all(c in "0123456789abcdef" for c in query_hash)):
        raise DailyError("zero_query_hash_invalid")
    body = {
        "version": 1,
        "zero": True,
        "rowCount": 0,
        "complete": True,
        "queryCompleted": True,
        "loading": False,
        "observedAt": observed_at,
        "queryHash": query_hash,
        **expected_context,
    }
    body["evidenceHash"] = digest(body)
    return body


def check(frozen: dict, item: dict, evidence) -> list[str]:
    """Return a list of stable rejection codes; empty means valid zero proof."""
    codes = []
    if not isinstance(evidence, dict):
        return ["ZERO_EVIDENCE_SHAPE"]
    expected_context = expected(frozen, item)
    for key in ("dataset", "date", "storeNames", "accountRef", "filters", "partial"):
        if evidence.get(key) != expected_context[key]:
            codes.append("ZERO_SCOPE_" + key.upper())
    if type(evidence.get("rowCount")) is not int or evidence.get("rowCount") != 0:
        codes.append("ZERO_ROW_COUNT")
    if not (evidence.get("zero") is True and evidence.get("complete") is True
            and evidence.get("queryCompleted") is True and evidence.get("loading") is False):
        codes.append("ZERO_QUERY_NOT_COMPLETE")
    observed = _parse_shanghai(evidence.get("observedAt"))
    if observed is None or observed.date().isoformat() != frozen["executionDate"]:
        codes.append("ZERO_OBSERVATION_STALE")
    if expected_context["partial"] and observed is not None and observed.time() == datetime.min.time():
        codes.append("ZERO_PARTIAL_CUTOFF")
    query_hash = evidence.get("queryHash")
    if not (isinstance(query_hash, str) and len(query_hash) == 64
            and all(c in "0123456789abcdef" for c in query_hash)):
        codes.append("ZERO_QUERY_HASH")
    body = {key: value for key, value in evidence.items() if key not in {"evidenceHash", "sha256", "bytes"}}
    if evidence.get("evidenceHash") != digest(body):
        codes.append("ZERO_EVIDENCE_HASH")
    return codes
