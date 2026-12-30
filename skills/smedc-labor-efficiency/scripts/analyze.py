"""Compute local diagnostics for a single scope and an optional reference period."""
import argparse
import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path

from workforce import (AMOUNTS, COUNTS, EXTRA, RATES, InputError, decode, digest, duration, eligible, metrics,
                       cell_ref, metric_eligibility, order_key, payload, read_contributions, read_pages, require)


def rounded(n):
    if n is None:
        return None
    return float(Decimal(n).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def per(n, d, scale=1):
    return Decimal(n) * scale / d if n is not None and d and d > 0 else None


def project(rows, days):
    """Never pool across stores, departments, grains, or overlapping buckets."""
    first = rows[0]
    sources = sorted({r["source"] for r in rows})
    reasons = sorted({w for r in rows for w in r["warnings"]})
    if len(rows) != days:
        reasons.append("missing_days")
    if len(sources) > 1:
        reasons.append("mixed_sources")
    if first["unassigned"] or first["bucket"] == "—":
        reasons.append("unassigned_or_unlocated")
    if any(r["coverage"] != "complete" or r["unknownPeople"] or not r["seconds"]
           or any(r[k] is None for k in ("sales", "orders", "salesPerHour", "ordersPerHour"))
           or r["salesDifference"] or r["orderDifference"] for r in rows):
        reasons.append("incomplete_or_withheld")
    info = {k: first[k] for k in ("storeId", "departmentId", "departmentName", "bucket", "unassigned")}
    info.update(daysObserved=len(rows), sources=sources, excluded=reasons)
    if reasons:
        info["exceptions"] = [
            {**{k: r[k] for k in ("day", "version", "source", "coverage", "warnings", "sales",
                                  *COUNTS, *RATES, *EXTRA, *AMOUNTS)},
             **({"metricCoverage":metrics(r)["metricCoverage"]} if "metricCoverage" in r else {})} for r in rows
        ]
    if first["unassigned"] or first["bucket"] == "—":
        return info

    # Eligibility is local to one rate. Never replace a withheld server rate
    # with a ratio from nearby rows or attach a zero-hour sale to another day.
    info["metrics"] = {}
    for rate in RATES:
        numerator = "sales" if rate.startswith("sales") else "orders"
        denominator = "seconds" if rate.endswith("Hour") else "people"
        if denominator == "people" and first["bucket"] != "day" and days > 1:
            continue
        included = [r for r in rows if eligible(r, rate)]
        if not included:
            continue
        n, d = (sum(r[k] for r in included) for k in (numerator, denominator))
        info[rate] = included[0][rate] if len(included) == 1 else rounded(per(n, d, 3600 if denominator == "seconds" else 1))
        info["metrics"][rate] = dict(numerator=n, denominator=d, denominatorField=denominator,
                                     days=[r["day"] for r in included],
                                     omitted=[dict(day=r["day"], reasons=r["warnings"] or ["withheld"])
                                              for r in rows if r not in included])
    known = [r for r in rows if r["seconds"] and not r["unknownPeople"] and r["coverage"] != "unavailable"]
    if len(known) != days:
        return info
    seconds = sum(r["seconds"] for r in known)
    info.update(seconds=seconds, hours=rounded(per(seconds, 3600)))
    if first["bucket"] == "day" and all(r["people"] is not None for r in rows):
        info["personDays"] = sum(r["people"] for r in rows)
    plan = sum(r["plannedSeconds"] for r in rows) if all(r["plannedSeconds"] for r in rows) else None
    info["plannedHours"] = rounded(per(plan, 3600))
    info["actualMinusPlanHours"] = rounded(per(seconds - plan, 3600)) if plan else None
    if all(r["sales"] is not None and r["orders"] is not None for r in rows):
        sales, orders = (sum(r[k] for r in rows) for k in ("sales", "orders"))
        info.update(sales=sales, orders=orders)
        if all(metric_eligibility(r, field)["comparable"] for r in rows for field in ("sales", "orders")):
            info.update(salesPerOrder=rounded(per(sales, orders)),
                        laborMinutesPerOrder=rounded(per(seconds, 60 * orders)))
    return info


def workload(q, groups, entries):
    """Optional, independently evidenced work units for daily departments."""
    if not entries:
        return
    require(q["byDepartment"] and q["grain"] == "day")
    seen = set()
    tasks = defaultdict(list)
    for item in entries:
        key = (item["storeId"], item["departmentId"], "day", False)
        day = item["day"]
        require(key in groups and key[1] and (key, day) not in seen
                and q["startDate"] <= day <= q["endDate"] and day == date.fromisoformat(day).isoformat(),
                "作业量与部门店日不符或重复")
        seen.add((key, day))
        require(item["unit"] in ("桌次", "人次", "份", "杯", "打包单", "标准人分钟"))
        require(type(item["quantity"]) in (int, Decimal) and item["quantity"] >= 0)
        tasks[key].append(item)
    for key, values in tasks.items():
        group = groups[key]
        unit = values[0]["unit"]
        require(all(v["unit"] == unit for v in values), "作业量单位不一致")
        seconds = group.get("seconds")
        if not seconds or len(values) != duration(q):
            group["workloadGap"] = True
            continue
        quantity = sum(v["quantity"] for v in values)
        group["workload"] = {"unit": unit, "quantity": quantity, "seconds": seconds,
                             "perLaborHour": rounded(per(quantity, seconds, 3600))}


def finance(q, groups, response):
    """Only same-scope store-month rows, never a pro-rated payroll allocation."""
    data = payload(response)
    month = q["startDate"][:7]
    last = calendar.monthrange(*map(int, month.split("-")))[1]
    require(not q["byDepartment"] and q["grain"] == "day" and q["startDate"] == month + "-01"
            and q["endDate"] == f"{month}-{last}" and data["dataset"] == "profit_statements"
            and data["enterpriseKey"] == q["enterpriseKey"] and data["nextCursor"] is None,
            "仅接受同企业完整自然月的整店日查询和已取完的门店月报")
    seen = set()
    for item in data["items"]:
        store = item["storeId"]
        key = (store, None, "day", False)
        require(key in groups and store not in seen and item["period"] == month
                and item["currency"] == "CNY" and not item.get("voidReason"), "财务店月不匹配或已作废")
        seen.add(store)
        values = {line["code"]: Decimal(line["amount"]) for line in item["lines"]}
        require(len(values) == len(item["lines"]) and all(n.is_finite() for n in values.values()))
        cost, revenue = values.get("labor_cost"), values.get("operating_revenue")
        if (cost is None or cost < 0 or not revenue or revenue < 0
                or item["accountingBasis"] not in ("cash", "accrual")):
            continue
        g = groups[key]
        g["cost"] = {"basis": item["accountingBasis"], "policyId": item["policyId"],
                     "version": item["version"], "laborCost": cost, "operatingRevenue": revenue,
                     "laborCostPct": rounded(per(cost, revenue, 100)),
                     "costPerLaborHour": rounded(per(cost, g.get("seconds"), 3600))}


def comparison_index(block, q, focus):
    """Index only the selected time window. Never pool departments."""
    _, rows, _, _ = read_pages(block["pages"])
    start = date.fromisoformat(q["startDate"])
    details = read_contributions(block) if block.get("offline", {}).get("sales") is True else {}
    index = defaultdict(dict)
    multiple_stores = len({r["storeId"] for r in rows}) > 1
    for r in rows:
        if r["unassigned"] or r["bucket"] == "—" or ("bucket" in focus and r["bucket"] != focus["bucket"]):
            continue
        day = date.fromisoformat(r["day"])
        ref = cell_ref(r)
        key = (r["storeId"], r["departmentId"], (day-start).days//7, day.weekday(), r["bucket"], r["source"])
        orders = {order_key(line) for line in details.get(ref, ()) if line["kind"] == "sale" and order_key(line)}
        cell = (r, ref, orders)
        index[r["storeId"], r["departmentId"], r["bucket"]][key] = cell
        index[r["storeId"], r["departmentId"], None][key] = cell
        if multiple_stores:
            index["combined", r["departmentId"], None][key] = cell
    return index


def compare_cells(current, baseline, focus, metric):
    """Select the same units on each side and keep the exact inputs for the report."""
    left, right = (period.get(focus, {}) for period in (current, baseline))
    selected, omitted = [], []
    for key in dict.fromkeys([*left, *right]):
        reasons = set()
        for cells in (left, right):
            if key not in cells:
                reasons.add("no_counterpart")
            else:
                eligibility = metric_eligibility(cells[key][0], metric)
                if not eligibility["comparable"]:
                    reasons.update(eligibility["reasons"])
        if reasons:
            omitted.append(dict(refs=[cells[key][1] for cells in (left, right) if key in cells], reasons=sorted(reasons)))
        else:
            selected.append(key)

    def inputs(cells):
        numerator, seconds, refs = 0, 0, []
        by_day = defaultdict(list)
        for key in selected:
            row, ref, orders = cells[key]
            refs.append(ref)
            seconds += row["seconds"]
            if metric == "sales":
                numerator += row[metric]
            elif row["orders"]:
                by_day[row["storeId"], row["day"]].append((row["orders"], orders))
        for entries in by_day.values():
            if len(entries) == 1:
                numerator += entries[0][0]
            elif all(count == len(keys) for count, keys in entries):
                numerator += len(set.union(*(keys for _, keys in entries)))
            else:
                return None
        return dict(refs=refs, numerator=numerator, seconds=seconds)

    now, old = inputs(left), inputs(right)
    result = dict(current=now, baseline=old, omitted=omitted, change=None, growth=None)
    if not now or not old:
        omitted.append(dict(reasons=["missing_order_keys"], refs=[left[key][1] for key in selected]))
        return result
    if selected:
        current_rate, prior_rate = (per(side["numerator"], side["seconds"], 3600) for side in (now, old))
        result["change"] = rounded(current_rate - prior_rate)
        if prior_rate > 0:
            result["growth"] = float((current_rate - prior_rate) / prior_rate)
    return result


def decompose(comparison):
    """Only decompose a change when both metrics describe the same paired rows."""
    sales, orders = comparison["sales"], comparison["orders"]
    if sales["change"] is None:
        return None
    delta = {"salesPerHourChange": sales["change"]}
    if orders["change"] is None or any(sales[k]["refs"] != orders[k]["refs"] for k in ("current", "baseline")):
        return delta
    old, now = (dict(sales=sales[k]["numerator"], orders=orders[k]["numerator"], seconds=sales[k]["seconds"])
                for k in ("baseline", "current"))
    if min(old["orders"], now["orders"]) <= 0 or min(old["sales"], now["sales"]) < 0:
        return delta
    p0, p1 = (per(g["sales"], g["orders"]) for g in (old, now))
    v0, v1 = (per(g["orders"], g["seconds"], 3600) for g in (old, now))
    delta.update(orderValueEffect=rounded((p1 - p0) * (v0 + v1) / 2),
                 throughputEffect=rounded((v1 - v0) * (p0 + p1) / 2),
                 hoursAtPriorThroughput=rounded(per(now["orders"], v0)),
                 hoursVsPriorThroughput=rounded(per(now["seconds"], 3600) - per(now["orders"], v0)))
    return delta


def period(block):
    q, rows, totals, warnings = read_pages(block["pages"])
    grouped = defaultdict(list)
    versions = {}
    for r in rows:
        key = (r["storeId"], r["departmentId"], r["bucket"], r["unassigned"])
        grouped[key].append(r)
        versions.setdefault(r["storeId"], {})[r["day"]] = r["version"]
    groups = {k: project(rs, duration(q)) for k, rs in grouped.items()}
    workload(q, groups, block.get("workload"))
    if "finance" in block:
        finance(q, groups, block["finance"])
    result = {"version": q.get("version", 1), "from": q["startDate"], "to": q["endDate"], "grain": q["grain"],
              "byDepartment": q["byDepartment"], "departmentIds": q.get("departmentIds"),
              "serviceDayTotals": {**metrics(totals, True), "storeDays": totals["storeDays"],
                                   "availableStoreDays": totals["availableStoreDays"]},
              "warnings": warnings, "versions": versions, "groups": list(groups.values())}
    if block.get("contributions") or block.get("decisions"):
        from decisions import apply_decisions, coverage_summary
        local = result["local"] = apply_decisions(block, block.get("decisions", []))
        if q["byDepartment"]:
            by_store = defaultdict(list)
            for line in local["lines"]:
                by_store[line["storeId"]].append(line)
            local["byStore"] = [dict(storeId=store, coverage=coverage_summary(by_store[store]))
                                for store in versions]
    return q, result, groups


def analyze(bundle):
    q, current, groups = period(bundle["current"])
    result = {"current": current, "inputFingerprint": digest(bundle)}
    if "baseline" in bundle:
        prior, baseline, _ = period(bundle["baseline"])
        require(current["version"] == baseline["version"], "两期归属版本不一致，请按同一口径重查")
        require(all(q[k] == prior[k] for k in ("enterpriseKey", "byDepartment", "grain"))
                and set(q.get("departmentIds", [])) == set(prior.get("departmentIds", []))
                and prior["endDate"] < q["startDate"] and current["versions"].keys() == baseline["versions"].keys(),
                "对比期重叠或实际授权范围、粒度、部门不一致，请按共同可见范围重查")
        result["baseline"] = baseline
        focus = bundle.get("brief", {}).get("focus", {})
        require(isinstance(focus, dict))
        now = comparison_index(bundle["current"], q, focus)
        old = comparison_index(bundle["baseline"], prior, focus)
        result["comparisons"] = []
        for group in groups.values():
            group["change"] = None
        for scope in now:
            store, dept, bucket = scope
            selection = {field: compare_cells(now, old, scope, field) for field in ("sales", "orders")}
            if bucket is None:
                result["comparisons"].append(dict(storeId=store, departmentId=dept, bucket=bucket, **selection))
            else:
                group = groups[store, dept, bucket, False]
                group["comparison"] = selection
                group["change"] = decompose(selection)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="企业智脑餐饮人效分析（仅本地）")
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    try:
        output = analyze(decode(args.input.read_text(encoding="utf-8")))
        print(json.dumps(output, ensure_ascii=False, default=str, allow_nan=False))
    except (ValueError, TypeError, KeyError, ArithmeticError, OSError, AttributeError) as exc:
        reason = str(exc) if isinstance(exc, InputError) else "请复核完整原始分页、授权和输入格式"
        parser.exit(2, f"无法分析，{reason}\n")
