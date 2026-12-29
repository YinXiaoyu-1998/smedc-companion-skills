"""Read one complete, already authorized query. No network or employee records."""
from datetime import date
from decimal import Decimal
import json
from uuid import UUID


class InputError(ValueError):
    """Safe, fixed diagnostic without customer data."""


def require(ok, message="人效输入不符合查询契约"):
    if not ok:
        raise InputError(message)


def reject(value):
    raise ValueError("数值必须有限")


def decode(text):
    return json.loads(text, parse_float=Decimal, parse_constant=reject)


def payload(value):
    """Accept decoded results and the official single-text MCP envelope."""
    for key in ("result", "content"):
        require(isinstance(value, dict) and not value.get("isError") and "error" not in value,
                "查询失败，丢弃该批并复核当前授权")
        if key in value:
            require("action" not in value and "structuredContent" not in value)
            if key == "result":
                value = value[key]
            else:
                item, = value[key]
                require(item["type"] == "text")
                value = decode(item["text"])
    require(isinstance(value, dict) and "error" not in value and not value.get("isError"))
    return value


def ids(values, limit):
    require(isinstance(values, list) and 1 <= len(values) <= limit and len(set(values)) == len(values))
    for value in values:
        require(isinstance(value, str) and str(UUID(value)) == value.lower())


def duration(query):
    start, end = (date.fromisoformat(query[k]) for k in ("startDate", "endDate"))
    require((start.isoformat(), end.isoformat()) == (query["startDate"], query["endDate"]))
    return (end - start).days + 1


COUNTS = ("orders", "people", "seconds", "unknownPeople")
RATES = ("salesPerHour", "ordersPerHour", "salesPerPerson", "ordersPerPerson")
EXTRA = ("plannedSeconds", "dueSeconds", "locatedSeconds", "unassignedSeconds", "unlocatedSeconds",
         "completePeople", "missingTimeOrders")
AMOUNTS = ("unassignedSales", "salesDifference", "orderDifference")


def metrics(row, total=False):
    require(row["coverage"] in ("complete", "partial", "unavailable"))
    counts = COUNTS + (("storeDays", "availableStoreDays") if total else EXTRA)
    for key in counts:
        n = row[key]
        if n is None and key in ("orders", "people", "seconds", "dueSeconds"):
            continue
        require(type(n) is int and n >= 0)
    for key in ("sales", *RATES) + (() if total else AMOUNTS):
        require(row[key] is None or type(row[key]) in (int, Decimal))
    return {key: row[key] for key in (*COUNTS, *RATES, "sales", "coverage")}


def read_pages(pages):
    require(isinstance(pages, list) and pages, "需要同一查询的完整分页")
    q = pages[0]["request"]
    require(q["action"] == "labor_efficiency" and "cursor" not in q and q["enterpriseKey"])
    require(q["grain"] in ("day", "meal", "hour", "half_hour") and type(q["byDepartment"]) is bool)
    ids(q["storeIds"], 93)
    if "departmentIds" in q:
        ids(q["departmentIds"], 100)
        require(q["byDepartment"], "限定部门请分部门查询，避免混淆小计与整店")
    days = duration(q)
    require(1 <= days <= 31 and days * len(q["storeIds"]) <= 93)
    rows, keys, versions, cursors = [], set(), {}, set()
    totals = warnings = cursor = None
    for page in pages:
        expected = {**q, **({"cursor": cursor} if cursor else {})}
        require(cursor not in cursors and page["request"] == expected, "分页重复、断页或查询范围变化")
        cursors.add(cursor)
        data = payload(page["response"])
        require(data["action"] == q["action"] and 0 < len(data["rows"]) <= 500)
        if totals is None:
            totals, warnings = data["totals"], data["warnings"]
            metrics(totals, total=True)
            require(isinstance(warnings, list) and all(isinstance(w, str) for w in warnings))
        require((totals, warnings) == (data["totals"], data["warnings"]), "分页期间合计或警告发生变化")
        cursor = data["nextCursor"]
        require(cursor is None or (isinstance(cursor, str) and cursor))
        for r in data["rows"]:
            metrics(r)
            store, day, dept, bucket = (r[k] for k in ("storeId", "day", "departmentId", "bucket"))
            require(store in q["storeIds"] and q["startDate"] <= day <= q["endDate"]
                    and date.fromisoformat(day).isoformat() == day, "店日超出查询范围")
            require(isinstance(bucket, str) and bucket and (q["grain"] != "day" or bucket == "day"))
            require(r["source"] in ("lecai", "native") and isinstance(r["version"], str) and r["version"])
            require(isinstance(r["warnings"], list) and all(isinstance(w, str) for w in r["warnings"]))
            require(type(r["unassigned"]) is bool)
            if dept is not None:
                ids([dept], 1)
                require(q["byDepartment"] and not r["unassigned"] and dept in q.get("departmentIds", [dept]))
            elif r["unassigned"]:
                require(q["byDepartment"])
            else:
                require(not q["byDepartment"] or r["coverage"] != "complete" or bucket == "—")
            key = (store, day, dept, bucket, r["unassigned"])
            require(key not in keys, "重复行或跨日时段重名，不可叠加")
            keys.add(key)
            version = (r["source"], r["version"])
            require(versions.setdefault((store, day), version) == version, "同一店日来源或版本冲突")
            rows.append(r)
    require(cursor is None, "分页未结束")
    visible = {r["storeId"] for r in rows}
    require(totals["availableStoreDays"] <= totals["storeDays"] == len(versions) == len(visible) * days,
            "返回范围与店日覆盖不一致")
    return q, rows, totals, warnings
