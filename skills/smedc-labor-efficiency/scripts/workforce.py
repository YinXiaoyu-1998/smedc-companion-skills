"""Read complete authorized pages locally. No live lookups or employee profiles."""
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
import re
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


TIME_GAPS = {"missing_order_time", "unknown_meal_period", "overlapping_meals"}
HOUR_GAPS = {"unknown_hours", "missing_attendance", "overlapping_window"}


def metric_eligibility(row, metric):
    """A verified amount, a rate over a subtotal, and a matched change are separate claims."""
    field = "orders" if metric.startswith("orders") else "sales"
    rate = metric if "Per" in metric else field + "PerHour"
    denominator = "seconds" if rate.endswith("Hour") else "people"
    raw = row[field] is not None
    status = row.get("metricCoverage", {}).get(field)
    warnings = set(row["warnings"])
    reasons = set(status["reasons"]) if status else set()
    if not status:
        if row["bucket"] != "day":
            reasons |= warnings & TIME_GAPS
            if row["missingTimeOrders"]:
                reasons.add("missing_order_time")
        reasons |= warnings & {"missing_amount", "pending_sales", "unassigned_sales"}
        if field == "orders":
            reasons |= warnings & {"unverified_order", "unknown_channel", "unknown_order", "unmatched_delivery"}
    reasons |= warnings & HOUR_GAPS
    subtotal = bool(raw and not row["unassigned"] and row["bucket"] != "—"
                    and row["coverage"] != "unavailable" and row[rate] is not None
                    and row[denominator] and not row["unknownPeople"]
                    and not reasons & (TIME_GAPS | HOUR_GAPS)
                    and (not status or status["state"] != "unavailable"))
    comparable = subtotal and not reasons and (not status or status["state"] == "complete")
    return dict(raw=raw, subtotal=subtotal, comparable=comparable,
                reasons=sorted(reasons) or ([] if comparable else ["withheld"]))


def eligible(row, rate):
    return metric_eligibility(row, rate)["subtotal"]


def cell_ref(row):
    return row.get("metricRef") or digest([row[k] for k in
        ("storeId", "day", "departmentId", "bucket", "unassigned", "version")])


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
    result = {key: row[key] for key in (*COUNTS, *RATES, "sales", "coverage")}
    if "metricCoverage" in row:
        result["metricCoverage"] = {}
        for field in ("sales", "orders"):
            status = row["metricCoverage"][field]
            gap = status["unlocated"]
            require(status["state"] in ("complete", "partial", "unavailable")
                    and isinstance(status["reasons"], list) and all(isinstance(reason, str) for reason in status["reasons"])
                    and (gap is None or (type(gap) in (int, Decimal) if field == "sales" else type(gap) is int and gap >= 0))
                    and (status["state"] != "complete" or (gap == 0 and not status["reasons"])))
            result["metricCoverage"][field] = {k: status[k] for k in ("state", "reasons", "unlocated")}
    if total and "rateBases" in row:
        result["rateBases"] = {}
        for metric in ("sales", "orders"):
            basis = row["rateBases"][metric]
            counts = ("seconds", "people", "units", "excludedUnits")
            require(all(type(basis[k]) is int and basis[k] >= 0 for k in counts)
                    and type(basis["numerator"]) in (int, Decimal))
            result["rateBases"][metric] = {key: basis[key] for key in ("numerator", *counts)}
            reasons = basis.get("excludedReasons", [])
            require(isinstance(reasons, list) and all(isinstance(reason, str) for reason in reasons))
            if reasons:
                result["rateBases"][metric]["excludedReasons"] = reasons
    return result


def digest(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    return sha256(raw.encode()).hexdigest()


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
    result_ref, refs = None, set()
    require(type(q.get("version", 1)) is int and q.get("version", 1) in (1, 2))
    totals = warnings = cursor = None
    for page in pages:
        expected = {**q, **({"cursor": cursor} if cursor else {})}
        require(cursor not in cursors and page["request"] == expected, "分页重复、断页或查询范围变化")
        cursors.add(cursor)
        data = payload(page["response"])
        require(data["action"] == q["action"] and 0 < len(data["rows"]) <= 500)
        require(data.get("version", 1) == q.get("version", 1), "汇总版本不一致")
        if q.get("version") == 2:
            require(isinstance(data["resultRef"], str) and data["resultRef"]
                    and (not result_ref or result_ref == data["resultRef"]), "汇总来源已变化")
            result_ref = data["resultRef"]
        if totals is None:
            totals, warnings = data["totals"], data["warnings"]
            metrics(totals, total=True)
            require(isinstance(warnings, list) and all(isinstance(w, str) for w in warnings))
        require((totals, warnings) == (data["totals"], data["warnings"]), "分页期间合计或警告发生变化")
        cursor = data["nextCursor"]
        require(cursor is None or (isinstance(cursor, str) and cursor))
        for r in data["rows"]:
            metrics(r)
            if result_ref:
                require(isinstance(r["metricRef"], str) and r["metricRef"] and r["metricRef"] not in refs)
                refs.add(r["metricRef"])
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


def order_key(sale):
    # Already scoped to one store-day.
    if sale["orderCounted"] and sale["orderRef"]:
        return sale["channel"], sale["orderRef"]


def amount(value):
    require(isinstance(value, str))
    result = Decimal(value)
    require(result.is_finite())
    return result


def contribution_totals(lines, visible):
    money, seconds, orders, keys = Decimal(0), 0, 0, set()
    for item in lines:
        if item["kind"] == "hours":
            if item["seconds"] is not None:
                seconds += item["seconds"]
        elif item["kind"] == "business":
            if item["amount"] is not None:
                money += amount(item["amount"])
            orders += item["orders"] or 0
        else:
            money += amount(item["amount"])
            if key := order_key(item):
                keys.add(key)
    return dict(sales=money.quantize(Decimal(".01"), rounding=ROUND_HALF_UP), seconds=seconds if visible else None, orders=orders + len(keys))


def check_detail(line, row, visible):
    kind = line["kind"]
    require(isinstance(line["reference"], str) and line["reference"])
    if kind == "business":
        require(row["bucket"] == "day" and not row["departmentId"] and not row["unassigned"]
                and (line["orders"] is None or type(line["orders"]) is int and line["orders"] >= 0))
    elif kind == "hours":
        require(visible and line["source"] == row["source"] and line["workerRef"]
                and (line["seconds"] is None or type(line["seconds"]) is int and line["seconds"] >= 0))
        for slot in line["intervals"]:
            start, end = (datetime.fromisoformat(slot[k].replace("Z", "+00:00")) for k in ("start", "end"))
            require(start < end)
    else:
        require(kind == "sale" and type(line["orderCounted"]) is bool
                and line["status"] in ("assigned", "conflict", "excluded", "pending", "unresolved"))
        if line.get("quantity") not in (None, "", "--"):
            amount(line["quantity"])
    if kind != "business" and (row["departmentId"] or row["unassigned"]):
        require(line["departmentId"] == row["departmentId"], "明细部门不一致")


def check_attribution(proof, query):
    """Only the department evidence extension is accepted, never caller-defined facts."""
    require(query["byDepartment"] and type(proof["policyVersion"]) is int and proof["policyVersion"] == 1
            and proof["relationState"] in ("assigned", "unresolved", "name_difference", "conflict",
                                          "excluded", "revoked", "suppressed")
            and proof["orderState"] in ("matched", "missing_head", "multiple_heads", "refund", "not_completed",
                                       "unknown_channel", "missing_number")
            and isinstance(proof["reasonCodes"], list) and all(isinstance(x, str) for x in proof["reasonCodes"]),
            "归属证据版本或状态不可用")
    candidates = proof["candidates"]
    require(isinstance(candidates, list) and proof["candidateRefs"] == [c["ref"] for c in candidates]
            and len(set(proof["candidateRefs"])) == len(candidates))
    for ref in [proof["sourceIdentityRef"], proof["menuRef"]]:
        require(ref is None or re.fullmatch("[a-f0-9]{64}", ref))
    for item in candidates:
        require(item["kind"] in ("store_menu", "catalog", "relation")
                and isinstance(item["version"], str) and item["version"] and re.fullmatch("[a-f0-9]{64}", item["ref"]))
        if item["departmentId"] is not None:
            ids([item["departmentId"]], 1)
            require(item["departmentId"] in query.get("departmentIds", [item["departmentId"]]))
    if proof["menuRef"]:
        require(any(c["kind"] == "store_menu" and c["ref"] == proof["menuRef"] for c in candidates))


def read_contributions(block):
    q, rows, _, _ = read_pages(block["pages"])
    pages = block.get("contributions", [])
    if not pages:
        return {}
    require(q.get("version") == 2, "明细需要新版汇总")
    result_ref = payload(block["pages"][0]["response"])["resultRef"]
    scope = {k: v for k, v in q.items() if k != "version"}
    scope.update(action="labor_contributions", resultRef=result_ref)
    extended = pages[0]["request"].get("includeAttributionEvidence", False)
    require(type(extended) is bool and (not extended or q["byDepartment"]))
    if "includeAttributionEvidence" in pages[0]["request"]:
        scope["includeAttributionEvidence"] = extended
    summary = {row["metricRef"]: row for row in rows}
    details, cursors, visibility, seen, refs = {}, {}, {}, set(), set()
    for page in pages:
        request = page["request"]
        ref = request["metricRef"]
        cursor = cursors.get(ref)
        require(ref in summary and (ref, cursor) not in seen and (ref not in cursors or cursor)
                and request == {**scope, "metricRef": ref, **({"cursor": cursor} if cursor else {})},
                "明细请求重复、断页或范围已变")
        seen.add((ref, cursor))
        response = payload(page["response"])
        visible = response["hoursVisible"]
        row = summary[ref]
        require(response["action"] == scope["action"] and response["metricRef"] == ref
                and response["resultRef"] == result_ref and type(visible) is bool
                and visible == visibility.setdefault(ref, visible)
                and response["total"] == {k: row[k] for k in ("sales", "orders", "seconds")},
                "授权、来源或合计已变化，请重新查询")
        lines = response["rows"]
        require(isinstance(lines, list) and len(lines) <= 500)
        for line in lines:
            check_detail(line, row, visible)
            if line["kind"] == "sale":
                require(("attributionEvidence" in line) == extended, "缺少同批归属证据或使用了未请求的字段")
                if extended:
                    check_attribution(line["attributionEvidence"], q)
            key = (line["kind"], ref if line["kind"] == "hours" else (row["storeId"], row["day"]),
                   line["reference"])
            require(key not in refs, "重复贡献记录")
            refs.add(key)
        for name, n in contribution_totals(lines, visible).items():
            if response["subtotal"][name] is None and response["total"][name] is None:
                continue
            require(response["subtotal"][name] == n, "明细页小计不符")
        details.setdefault(ref, []).extend(lines)
        cursors[ref] = response["nextCursor"]
        require(cursors[ref] is None or isinstance(cursors[ref], str) and cursors[ref] and lines)
    for ref, lines in details.items():
        require(cursors[ref] is None, "明细未取完")
        for name, n in contribution_totals(lines, visibility[ref]).items():
            if n is not None and summary[ref][name] is not None:
                require(summary[ref][name] == n, "去重后明细与汇总不符")
    return details
