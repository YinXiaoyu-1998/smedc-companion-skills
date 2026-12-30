"""Reversible department decisions and independently reconciled local totals."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from attribution import index_evidence, validate_decision
from workforce import HOUR_GAPS, TIME_GAPS, amount, metric_eligibility, order_key, read_contributions, require

FIELDS = ("sales", "orders", "salesPerHour", "ordersPerHour")
STAGES = ("paired", "unpaired", "pending", "excluded", "unresolved")


def coverage_summary(lines):
    totals = {k: dict(sales=Decimal(0), rows=0, positive=Decimal(0), negative=Decimal(0))
              for k in ("total", "formal", "candidate", "verified", *STAGES)}
    for line in lines:
        stage = line["stage"]
        categories = ["total", stage]
        if line["formalDepartmentId"]:
            categories.append("formal")
        if stage in ("paired", "unpaired", "pending"):
            categories.append("candidate")
        if stage in ("paired", "unpaired"):
            categories.append("verified")
        for k in categories:
            piece, value = totals[k], line["amount"]
            piece["rows"] += 1
            piece["sales"] += value
            piece["positive" if value >= 0 else "negative"] += value
    denominator = totals["total"]["sales"]
    for piece in totals.values():
        piece["percent"] = piece["sales"] * 100 / denominator if denominator > 0 else None
    require(sum(totals[k]["sales"] for k in STAGES) == denominator, "归属分类未守恒")
    return totals


def expanded(ctx, choices):
    results = defaultdict(list)
    for decision in choices:
        require(decision.get("resultRef") == ctx["resultRef"], "归属判断已过期")
        if "groupId" in decision:
            require("metricRef" not in decision and "reference" not in decision and "basis" not in decision)
            group = ctx["groups"].get(decision["groupId"])
            require(group, "归属组不在当前结果中")
            require(all(p["ref"] in {c["ref"] for c in group["options"]} for p in decision.get("evidence", [])),
                    "归属组引用失效")
            keys = group["members"]
            decision = {k: v for k, v in decision.items() if k != "groupId"}
        else:
            keys = [(decision["metricRef"], decision["reference"])]
        for key in keys:
            require(key in ctx["lines"], "待归属销售不在明细内")
            d = dict(decision, metricRef=key[0], reference=key[1])
            dept, proof, flags = validate_decision(ctx["lines"][key], d, ctx)
            result = dict(match=d["match"], departmentId=dept, reason=d["reason"],
                          counterexample=d["counterexample"], evidence=proof, blockers=flags)
            if result not in results[key]:
                results[key].append(result)
    return results


def project_decisions(ctx, choices):
    decisions = expanded(ctx, choices)
    targets = {(r["storeId"], r["day"], r["bucket"], r["departmentId"]): r
               for r in ctx["byRef"].values() if r["departmentId"]}
    result = []
    for key, line in ctx["lines"].items():
        ref, reference = key
        row, entries = ctx["byRef"][ref], decisions[key]
        formal = line["departmentId"]
        status = line["status"]
        pending = (status == "pending" or not line["orderRef"]
                   or line.get("attributionEvidence", {}).get("orderState", "matched") != "matched")
        dept, flags = formal, []
        if status == "excluded":
            state = "excluded"
        elif not entries:
            state = "formal" if formal else "unresolved"
            if not formal:
                flags = ctx["groups"][ctx["slots"][key]]["blockers"]
        elif len({e["departmentId"] for e in entries}) > 1:
            state, flags = "conflict", ["contradictory_evidence"]
        elif entries[0]["match"] == "exclude":
            state, dept = "excluded", None
        else:
            flags = sorted({flag for e in entries for flag in e["blockers"]})
            state = "blocked" if flags else "accepted"
            dept = None if flags else entries[0]["departmentId"]
        target = targets.get((row["storeId"], row["day"], row["bucket"], dept))
        if state == "excluded":
            stage = "excluded"
        elif not dept:
            stage = "unresolved"
        elif pending:
            stage = "pending"
        elif target and target["seconds"] and row["bucket"] != "—":
            stage = "paired"
        else:
            stage = "unpaired"
        evidence = {(p["kind"], p["ref"]): p for e in entries for p in e["evidence"]}
        result.append(dict(metricRef=ref, reference=reference, groupId=ctx["slots"][key], storeId=row["storeId"],
                           day=row["day"], bucket=row["bucket"], amount=amount(line["amount"]), stage=stage,
                           formalDepartmentId=formal, departmentId=dept, targetRef=target and target["metricRef"],
                           orderPending=pending, decisionState=state, blockers=flags, evidence=list(evidence.values()),
                           match=entries[0]["match"] if entries else None,
                           reason=" / ".join(dict.fromkeys(e["reason"] for e in entries)),
                           counterexample=" / ".join(dict.fromkeys(e["counterexample"] for e in entries))))
    return result


def trial_rate(row, field, value, resolved):
    if not row:
        return None, ["missing_target"], False
    status = row.get("metricCoverage", {}).get(field)
    eligibility = metric_eligibility(row, field)
    reasons = set(eligibility["reasons"])
    if not row["seconds"]:
        reasons.add("zero_hours" if row["seconds"] == 0 else "unknown_hours")
    if row["unknownPeople"]:
        reasons.add("unknown_hours")
    if row["bucket"] != "day":
        reasons.update(set(row["warnings"]) & {"incomplete_punches", "outside_business_window", "overlapping_meals"})
    # The service can expose a verified subtotal while withholding full comparability.
    # Only a sole unassigned gap with a complete, reconciled scope can be cleared.
    restored = (resolved and reasons == {"unassigned_sales"} and row["coverage"] != "unavailable"
                and (not status or status["state"] == "partial" and status["unlocated"] is not None)
                and row["bucket"] != "—" and row[field] is not None)
    if restored:
        reasons.clear()
    if (value is None or not row["seconds"] or reasons & (HOUR_GAPS | TIME_GAPS | {"zero_hours",
            "incomplete_punches", "outside_business_window"}) or not (eligibility["subtotal"] or restored)):
        return None, sorted(reasons or {"withheld"}), False
    rate = (Decimal(value) * 3600 / row["seconds"]).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    return rate, sorted(reasons), bool(restored or eligibility["comparable"])


def trial_groups(ctx, lines):
    def scope(r):
        return r["storeId"], r["day"], r["bucket"]
    rows = {(*scope(r), r["departmentId"]): r for r in ctx["byRef"].values() if r["departmentId"]}
    cells, unresolved = defaultdict(list), defaultdict(list)
    balances, changed, unavailable = {}, set(), set()
    unassigned_sales, unassigned_orders = defaultdict(Decimal), defaultdict(set)
    for ref, r in ctx["byRef"].items():
        if ref not in ctx["details"] or r["sales"] is None or "missing_amount" in r["warnings"]:
            unavailable.add(scope(r))
        if r["unassigned"] and ref in ctx["details"]:
            balances[ref] = dict(metricRef=ref, before=Decimal(0), transferred=Decimal(0), excluded=Decimal(0))
    for line in lines:
        source = line["metricRef"]
        stage = line["stage"]
        if source in balances:
            sale = ctx["lines"][source, line["reference"]]
            if sale["status"] != "excluded":
                unassigned_sales[scope(line)] += line["amount"]
                if key := order_key(sale):
                    unassigned_orders[scope(line)].add(key)
                if not sale.get("attributionEvidence") or line["orderPending"]:
                    unavailable.add(scope(line))
            balance = balances[source]
            balance["before"] += line["amount"]
            if stage in ("paired", "unpaired"):
                balance["transferred"] += line["amount"]
                changed.add(scope(line))
            if stage == "excluded":
                balance["excluded"] += line["amount"]
        if stage in ("paired", "unpaired"):
            cells[(*scope(line), line["departmentId"])].append(line)
        elif stage in ("unresolved", "pending"):
            unresolved[scope(line)].append(line)
    for b in balances.values():
        b["after"] = b["before"] - b["transferred"] - b["excluded"]
    trials, groups = [], []
    for key in dict.fromkeys([*rows, *cells]):
        store, day, bucket, dept = key
        row = rows.get(key)
        ref = row and row["metricRef"]
        members = cells[key]
        raw = [ctx["lines"][l["metricRef"], l["reference"]] for l in members]
        before = {k: row and row[k] for k in FIELDS}
        known = not row or ref in ctx["details"] and row["sales"] is not None
        sales = sum((l["amount"] for l in members), Decimal(0)) if known else None
        orders = None
        if row and ref in ctx["details"] and row["orders"] is not None and all(
                not s["orderCounted"] or order_key(s) for s in raw):
            orders = len({order_key(s) for s in raw if order_key(s)})
        after, reasons, comparable = dict(sales=sales, orders=orders), {}, {}
        resolved = key[:3] in changed and key[:3] not in unavailable and not unresolved[key[:3]]
        # The service excludes already counted orders from each department's order gap.
        known_orders = {order_key(s) for s in raw if s["departmentId"] == dept and order_key(s)}
        gaps = dict(sales=unassigned_sales[key[:3]].quantize(Decimal(".01"), rounding=ROUND_HALF_UP),
                    orders=len(unassigned_orders[key[:3]] - known_orders))
        for field in ("sales", "orders"):
            status = row and row.get("metricCoverage", {}).get(field)
            verified = resolved and (not status or status["unlocated"] == gaps[field])
            after[field+"PerHour"], reasons[field], comparable[field] = trial_rate(row, field, after[field], verified)
        delta = sales - before["sales"] if sales is not None and before["sales"] is not None else None
        trial = dict(targetRef=ref, storeId=store, day=day, bucket=bucket, departmentId=dept,
                     departmentName=row and row["departmentName"], seconds=row and row["seconds"],
                     before=before, after=after, deltaSales=delta, reasons=reasons, comparable=comparable)
        trials.append(trial)
        additions = [l for l in members if l["decisionState"] == "accepted"]
        if ref and additions and delta is not None and delta == sum(l["amount"] for l in additions):
            groups.append(dict(trial, decisions=additions))
    return trials, groups, list(balances.values())


def apply_decisions(facts, decisions):
    require(isinstance(decisions, list))
    if not facts["pages"][0]["request"]["byDepartment"]:
        require(not decisions, "本期归属只适用于部门查询")
        read_contributions(facts)
        return dict(groups=[], pending=[])
    ctx = index_evidence(facts)
    lines = project_decisions(ctx, decisions)
    trials, groups, balances = trial_groups(ctx, lines)
    return dict(groups=groups, lines=lines, coverage=coverage_summary(lines), trialGroups=trials,
                balances=balances, complete=ctx["complete"], resultRef=ctx["resultRef"],
                pending=sorted(l["reference"] for l in lines if l["stage"] in ("unresolved", "pending")))
