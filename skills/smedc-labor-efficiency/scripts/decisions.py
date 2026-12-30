"""Reversible, period-local departmental assignments over authorized sale references."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from workforce import amount, order_key, payload, read_contributions, read_pages, require


def rate(value, row):
    if not row["seconds"] or row["unknownPeople"] or value is None:
        return None
    return Decimal(value * 3600 / Decimal(row["seconds"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def apply_decisions(facts, decisions):
    q, rows, _, _ = read_pages(facts["pages"])
    require(q.get("version") == 2)
    version = payload(facts["pages"][0]["response"])["resultRef"]
    details = read_contributions(facts)
    by_ref = {row["metricRef"]: row for row in rows}
    sales = {line["reference"]: (ref, line) for ref, lines in details.items()
             for line in lines if line["kind"] == "sale"}
    unresolved = {ref for ref, (r, line) in sales.items()
                  if line["status"] == "unresolved" and by_ref[r]["unassigned"]}
    targets = defaultdict(list)
    for decision in decisions:
        key, dest = decision["reference"], decision["targetRef"]
        require(q["byDepartment"] and version == decision["resultRef"] and key in unresolved
                and dest in by_ref and by_ref[dest]["departmentId"], "来源变化、重复、非待归属或目标不可用")
        ref, line = sales[key]
        source, target = by_ref[ref], by_ref[dest]
        require(ref == decision["metricRef"] and all(source[k] == target[k]
                for k in ("storeId", "day", "bucket", "version", "source")) and source["bucket"] != "—"
                and target["sales"] is not None, "判断跨店、跨期、跨时段或销售未知")
        require(all(isinstance(decision[k], str) and decision[k].strip() for k in ("reason", "counterexample"))
                and decision["match"] in ("department", "sku")
                and isinstance(decision["basis"], list) and decision["basis"], "请记录证据与反向核查")
        for basis in decision["basis"]:
            require(basis in sales and sales[basis][0] == dest and sales[basis][1]["status"] == "assigned",
                    "只可引用同店同段已归属目标的销售证据")
            candidate = sales[basis][1]
            if decision["match"] == "sku":
                require(all(line.get(k) and line[k] == candidate.get(k) for k in ("unit", "spec"))
                        and candidate.get("code"), "规格、单位或商品身份待核，可只判部门")
        targets[dest].append({k: decision[k] for k in
                              ("reference", "reason", "counterexample", "basis", "match")})
        unresolved.remove(key)
    groups = []
    for ref, choices in targets.items():
        row = by_ref[ref]
        new = [sales[d["reference"]][1] for d in choices]
        delta = sum(amount(line["amount"]) for line in new)
        revenue = row["sales"] + delta
        existing = [line for line in details[ref] if line["kind"] == "sale"]
        orders = None
        if row["orders"] is not None and all(order_key(line) for line in new):
            orders = len({order_key(line) for line in existing + new if order_key(line)})
        before = {k: row[k] for k in ("sales", "orders", "salesPerHour", "ordersPerHour")}
        after = dict(sales=revenue, orders=orders, salesPerHour=rate(revenue, row), ordersPerHour=rate(orders, row))
        groups.append(dict(targetRef=ref, decisions=choices, before=before, after=after, deltaSales=delta))
    return dict(groups=groups, pending=sorted(unresolved))
