"""Reversible, period-local departmental assignments over authorized sale references."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from workforce import amount, metric_eligibility, order_key, payload, read_contributions, read_pages, require


def rate(value, row, field):
    # A local assignment changes the numerator only. It cannot certify a
    # withheld denominator or restore a rate suspended by the service.
    if value is None or not metric_eligibility(row, field)["subtotal"]:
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
        evidence = []
        # Confirmation may come from another daypart in this same query.
        # Only the pending sale moves, never the confirming line or its hours.
        for basis in decision["basis"]:
            require(basis in sales, "未取得指定销售证据")
            basis_ref, candidate = sales[basis]
            related = by_ref[basis_ref]
            require(candidate["status"] == "assigned" and related["storeId"] == target["storeId"]
                    and related["departmentId"] == candidate["departmentId"] == target["departmentId"],
                    "只可引用同批同店已归属目标部门的销售证据")
            evidence.append(dict(reference=basis, metricRef=basis_ref, day=related["day"],
                                 bucket=related["bucket"], version=related["version"]))
            if decision["match"] == "sku":
                require(all(line.get(k) and line[k] == candidate.get(k) for k in ("unit", "spec"))
                        and candidate.get("code"), "规格、单位或商品身份待核，可只判部门")
        choice = {k: decision[k] for k in ("reference", "reason", "counterexample", "basis", "match")}
        targets[dest].append(dict(choice, evidence=evidence))
        unresolved.remove(key)
    groups = []
    for ref, choices in targets.items():
        row = by_ref[ref]
        new = [sales[d["reference"]][1] for d in choices]
        delta = sum(amount(line["amount"]) for line in new)
        revenue = row["sales"] + delta
        existing = [line for line in details.get(ref, []) if line["kind"] == "sale"]
        orders = None
        if ref in details and row["orders"] is not None and all(order_key(line) for line in new):
            orders = len({order_key(line) for line in existing + new if order_key(line)})
        before = {k: row[k] for k in ("sales", "orders", "salesPerHour", "ordersPerHour")}
        after = dict(sales=revenue, orders=orders, salesPerHour=rate(revenue, row, "salesPerHour"),
                     ordersPerHour=rate(orders, row, "ordersPerHour"))
        groups.append(dict(targetRef=ref, decisions=choices, before=before, after=after, deltaSales=delta))
    return dict(groups=groups, pending=sorted(unresolved))
