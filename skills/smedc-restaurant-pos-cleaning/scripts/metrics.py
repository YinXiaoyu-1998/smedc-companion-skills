"""One deterministic ledger for products, structural margin, checks and baskets."""

import hashlib
import unicodedata
from collections import Counter, defaultdict
from decimal import ROUND_CEILING
from decimal import Decimal as D
from itertools import combinations


def number(x):
    if x in (None, "", "--"):
        return None
    n = D(str(x).replace(",", ""))
    if not n.is_finite() or abs(n.adjusted()) > 30:
        raise ValueError("无法核对数值")
    return n


def ratio(x, y):
    return x / D(y) if x is not None and y and y > 0 else None


def total(rows, key):
    return sum((row[key] for row in rows), D(0))


def thresholds(rows, key):
    """Only remove super products for the threshold. Classification uses original totals."""
    whole = total(rows, key)
    super_ids = sorted(r["id"] for r in rows if whole > 0 and r[key] >= whole / 10)
    out = set(super_ids)
    pool = sorted((r for r in rows if r["id"] not in out), key=lambda p: (-p[key], p["id"]))
    t = total(pool, key)
    result = dict(a=None, b=None, n=len(pool), total=t, super=super_ids, base=whole)
    if whole <= 0 or t <= 0 or not pool:
        return result
    s = D(0)
    for k, row in enumerate(pool, 1):
        before = s
        s += row[key]
        if s * 2 >= t:
            if k > 1 and t - 2 * before < 2 * s - t:
                k -= 1
                s = before
            a, b = s / k / t, D(1) / len(pool)
            if b <= a <= 1:
                result.update(a=a, b=b, h=s, k=k)
            break
    return result


def classify(products):
    eligible = [
        p
        for p in products
        if p["qty"] > 0 and p["revenue"] > 0 and p["coveredQty"] == p["qty"] and p["profit"] is not None
    ]
    abc = {key: thresholds(eligible, key) for key in ("revenue", "profit")}
    valid = all(x["a"] is not None for x in abc.values())
    for p in products:
        p.update(abc=None, abcRevenueShare=None, profitShare=None)
    for p in eligible:
        letters = ""
        for key, col in (("revenue", "abcRevenueShare"), ("profit", "profitShare")):
            cut = abc[key]
            part = p[col] = ratio(p[key], cut["base"])
            if valid:
                letters += "A" if part >= cut["a"] else "B" if part >= cut["b"] else "C"
        if valid:
            p["abc"] = letters
    return abc


def order_key(r):
    return r["day"], r["number"]


def summarize(rows):
    q = total(rows, "qty")
    covered = [r for r in rows if r["cost"] is not None]
    expense = total(covered, "expense") if covered else None
    earned = total(covered, "revenue")
    gain = earned - expense if covered else None
    return dict(
        qty=q,
        revenue=total(rows, "revenue"),
        coveredRevenue=earned,
        coveredQty=total(covered, "qty"),
        profit=gain,
        margin=ratio(gain, earned),
        expense=expense,
    )


def one(rows, key):
    values = {r.get(key) for r in rows if r.get(key) not in ("", None, "--", "待确认", "未分类")}
    return next(iter(values)) if len(values) == 1 else None


def menu_identity(row):
    """Compare menu identities without folding case or losing code prefixes."""
    def label(v):
        return " ".join(unicodedata.normalize("NFKC", v or "").split())
    spec = label(row.get("spec"))
    return (row.get("spu") or "", row.get("sku"), label(row.get("menuName") or row.get("name")),
            "" if spec in ("标准","标准规格","--") else spec)


def add_net_sales(data, results):
    """One place per receipt line. Identity controls assignment, units control quantities."""
    groups = defaultdict(list)
    by_sku = defaultdict(list)
    for product in results["products"]:
        by_sku[menu_identity(product)].append(product)
    ledger = [r for r in data["items"] if r.get("netCategory")]
    seen = set()
    by_order = defaultdict(lambda: D(0))
    rows = []
    for r in ledger:
        if r["ref"] in seen:
            raise ValueError("净额明细重复")
        seen.add(r["ref"])
        by_order[order_key(r)] += r["income"]
        if r["netCategory"] in ("fee", "other"):
            continue
        rows.append(r)
        kind = r["netEvent"]
        quantity = number(r["netQuantity"]) if r.get("unit") not in (None,"","--") else None
        r["netQty"] = D(0) if kind == "赠送" else quantity
        r["netRevenue"] = D(0) if kind == "赠送" else r["sales"]
        r["netExpense"] = (number(r.get("periodLineCost", r["lineCost"]))
                           if r["netCategory"] == "sku" and r["cost"] is not None else None)
        if kind == "退款":
            r.update(netQty=D(0), netExpense=D(0))
        r["retainedExpense"] = D(0) if kind == "退菜" else r["netExpense"]
        if r["netCategory"] == "pending":
            continue
        candidates = by_sku[menu_identity(r)]
        exact = [p for p in candidates if p.get("unit") == r.get("unit")]
        match = exact or candidates
        # A missing unit cannot erase a known SKU amount. If the positive
        # basket split that SKU, give the adjustment its own signed row.
        if len(match) == 1:
            key = match[0]["id"]
        else:
            key = ("adjustment",menu_identity(r),r.get("unit"))
        groups[key].append(r)

    def bridge(batch):
        def amount(field, selected):
            return total(selected, field) if all(r[field] is not None for r in selected) else None

        same_unit = len({r.get("unit") for r in batch}) == 1 and batch[0].get("unit") not in ("","--",None)
        sales = total(batch, "netRevenue")
        income = total(batch, "income")
        expense = amount("netExpense", batch)
        retained = amount("retainedExpense", batch)
        gifts = [r for r in batch if r["netEvent"] == "赠送"]
        returns = [r for r in batch if r["netEvent"] == "退菜"]
        returned = amount("netQty", returns)
        gift_qty = [number(r.get("netQuantity")) for r in gifts]
        return dict(
            netQty=amount("netQty", batch) if same_unit else None,
            netUnit=batch[0].get("unit") if same_unit else None,
            returnQty=-returned if same_unit and returned is not None else None,
            returnIncome=total(returns, "income"),
            giftQty=sum(gift_qty, D(0)) if same_unit and None not in gift_qty else None,
            giftIncome=total(gifts, "income"),
            netRevenue=sales, netIncome=income, incomeAdjustment=income - sales,
            netExpense=expense, netProfit=income - expense if expense is not None else None,
            retainedExpense=retained, retainedProfit=income - retained if retained is not None else None,
        )

    results["netOnlyProducts"] = []
    for p in results["products"]:
        batch = groups.pop(p["id"], [])
        if batch:
            p.update(bridge(batch))
            for r in batch:
                r["netProduct"] = p["id"]
    for key,batch in groups.items():
        r = batch[0]
        pid = "net:" + hashlib.sha256(repr(key).encode()).hexdigest()[:16]
        results["netOnlyProducts"].append(dict(id=pid, label=r.get("menuName") or r["name"],
            spu=r["spu"], sku=r["sku"], spec=r["spec"], unit=r.get("unit"), **bridge(batch)))
        for entry in batch:
            entry["netProduct"] = pid

    summary = results["summary"]
    summary.update(bridge(rows))
    pending = [r for r in rows if r["netCategory"] == "pending"]
    refunds = ("退菜","退款","退货","return")
    summary["unassignedReturnIncome"] = total([r for r in pending if r["netEvent"] in refunds], "income")
    summary["unassignedSaleIncome"] = total([r for r in pending if r["netEvent"] not in refunds], "income")
    linked = sum((p.get("netIncome",D(0)) for p in results["products"]+results["netOnlyProducts"]),D(0))
    if linked + summary["unassignedReturnIncome"] + summary["unassignedSaleIncome"] != summary["netIncome"]:
        raise ValueError("商品与待归属品项净额不守恒")
    summary["assignedIncome"] = linked
    summary["feeIncome"] = total([r for r in ledger if r["netCategory"] == "fee"], "income")
    summary["classifiedIncome"] = total([r for r in ledger if r["netCategory"] == "other"], "income")
    summary["otherIncome"] = summary["feeIncome"] + summary["classifiedIncome"]
    net_heads = [o for o in data["orders"] if o.get("netHead")]
    receipt = (sum((number(o["dishIncome"]) for o in net_heads), D(0))
               if net_heads and all(number(o.get("dishIncome")) is not None for o in net_heads) else None)
    summary["orderIncome"] = receipt
    summary["reconciliationDifference"] = (receipt - summary["netIncome"] - summary["otherIncome"]
                                            if receipt is not None else None)
    results["unreconciledOrders"] = []
    for o in net_heads:
        income = number(o.get("dishIncome"))
        delta = income - by_order[order_key(o)] if income is not None else None
        if delta != 0:
            results["unreconciledOrders"].append(dict(day=o["day"],ref=o.get("ref"),difference=delta))
    bad_refs = {item["ref"] for item in results["unreconciledOrders"]}
    for r in ledger:
        if r.get("orderRef") in bad_refs:
            r["orderReconciliationGap"] = True
    if not ledger:
        for key in ("netIncome","netRevenue","netExpense","retainedExpense","incomeAdjustment"):
            summary[key] = None
    if results["unreconciledOrders"] or not ledger:
        for product in [summary,*results["products"],*results["netOnlyProducts"]]:
            product["netProfit"] = product["retainedProfit"] = None


def aggregate(data, days):
    lines = [r for r in data["items"] if r["model"]]
    daily_days = days - len(data.get("closedDays", [])) if not data.get("missingDays") else None
    heads = [r for r in data["orders"] if r["model"]]
    groups = defaultdict(list)
    baskets = {order_key(r): set() for r in heads}

    for r in lines:
        groups[r["product"]].append(r)
        if not data.get("summaryOnly") and r["qty"] > 0:
            baskets[order_key(r)].add(r["product"])

    if len(baskets) != len(heads):
        raise ValueError("同店同营业日订单号重复")
    count = len(heads) if not data.get("summaryOnly") else None
    volume = summarize(lines)
    products = []
    indexed = {}
    for pid, rows in groups.items():
        item = rows[0]
        v = summarize(rows)
        refs = {order_key(r) for r in rows if r["qty"] > 0} if count else set()
        if (
            len(
                {
                    (
                        r.get("spu"),
                        r.get("sku"),
                        r.get("spec") if r.get("spec") not in ("标准", None, "--", "") else "",
                        r.get("unit"),
                    )
                    for r in rows
                }
            )
            > 1
        ):
            raise ValueError("同一 SKU 出现冲突规格或计量单位，请拆分核对")
        p = dict(
            id=pid,
            spu=item.get("spu") or "",
            sku=item["sku"],
            name=item.get("menuName") or item["name"],
            rawName=item["name"],
            label=item["label"],
            spec=item.get("spec") or "",
            unit=item.get("unit"),
            section=one(rows, "section") or "未分类",
            ingredient=one(rows, "ingredient"),
            menuUnit=one(rows, "menuUnit"),
            outputUnit=one(rows, "outputUnit"),
            preparationTime=one(rows, "preparationTime"),
            role=one(rows, "role") or "core",
            roleBasis=one(rows, "roleBasis"),
            roleEvidence=one(rows, "roleEvidence"),
            production=one(rows, "production"),
            orderDays=len({day for day, _ in refs}) if count is not None else None,
            revenuePerOrder=ratio(v["revenue"], len(refs)),
            unitConversion=next((r["unitConversion"] for r in rows if r.get("unitConversion")), None),
            quantityStatus="unknown" if any(r.get("quantityStatus") == "unknown" for r in rows) else "confirmed",
            flavor=one(rows, "flavor"),
            price=ratio(v["revenue"], v["qty"]) if v["qty"] else item["price"],
            cost=ratio(v["expense"], v["qty"]) if v["qty"] == v["coveredQty"] else None,
            orders=len(refs) if count else None,
            penetration=ratio(len(refs), count),
            daily=ratio(v["qty"], daily_days)
            if not any(r.get("quantityStatus") == "unknown" for r in rows) else None,
            saleState=item.get("saleState") or ("有销售" if v["qty"] > 0 else "在售依据待核"),
            revenueShare=ratio(v["revenue"], volume["revenue"]),
            **v,
        )
        indexed[pid] = p
        products.append(p)
        for r in rows:
            r["section"] = p["section"]
            r["label"] = p["label"]
    for p in data.get("unsold", []):
        if p["id"] not in indexed:
            products.append(p)
            indexed[p["id"]] = p
    products.sort(key=lambda p: (-p["revenue"], p["id"]))
    abc = classify(products)
    pairlist = pairs_for(baskets, indexed, count)
    recognition, recognition_baskets, recognition_pairs = recognition_for(products, baskets, count)
    if recognition_pairs is None:
        recognition_pairs = pairlist

    def groupings(key):
        piles = defaultdict(list)
        for p in products:
            if p["qty"] <= 0:
                continue
            bucket = (
                p["section"]
                if key == "section"
                else int((p["price"] / 10).to_integral_value(rounding=ROUND_CEILING))
            )
            piles[bucket].append(p)
        out = []
        for bucket, parts in sorted(piles.items()):
            name = (
                bucket
                if key == "section"
                else (f"{10 * (bucket - 1)}–{10 * bucket} 元" if bucket > 0 else "零价")
            )
            rs = [r for p in parts for r in groups[p["id"]]]
            n = len({order_key(r) for r in rs}) if count else None
            s = summarize(rs)
            out.append(
                dict(
                    name=name,
                    skuCount=len(parts),
                    orders=n,
                    penetration=ratio(n, count),
                    price=ratio(s["revenue"], s["qty"]),
                    **s,
                )
            )
        return out if key != "section" else sorted(out, key=lambda r: -r["revenue"])

    head_income = {order_key(o): number(o.get("dishIncome")) for o in heads}

    def order_totals(keys):
        income = (
            sum((head_income[k] for k in keys), D(0))
            if keys and all(head_income[k] is not None for k in keys)
            else None
        )
        person_keys = [k for k in keys if head_counts[k] is not None]
        people = sum(head_counts[k] for k in person_keys) if person_keys else None
        income_keys = [k for k in person_keys if head_income[k] is not None]
        person_income = sum((head_income[k] for k in income_keys), D(0)) if income_keys else None
        return dict(
            orders=len(keys) if count is not None else None,
            people=int(people) if people else None,
            peopleOrders=len(person_keys) if count is not None else None,
            peopleIncomeOrders=len(income_keys) if count is not None else None,
            peopleIncome=person_income,
            orderIncome=income,
            avgTicket=ratio(income, len(keys)),
            perPerson=ratio(person_income, sum(head_counts[k] for k in income_keys)),
            avgDishes=ratio(sum(len(baskets[k]) for k in keys), len(keys)),
        )

    head_counts = {
        order_key(o): number(o.get("people")) if o.get("peopleStatus") == "confirmed" else None
        for o in heads
    }
    tables = []
    for name, lo, hi in [
        ("1–2 人", 1, 2),
        ("3–4 人", 3, 4),
        ("5–6 人", 5, 6),
        ("7 人以上", 7, None),
        ("恰好 8 人", 8, 8),
    ]:
        keys = {k for k, n in head_counts.items() if n and n >= lo and (hi is None or n <= hi)}
        hits = Counter(p for k in keys for p in baskets[k])
        section_hits = Counter(sec for k in keys for sec in {indexed[p]["section"] for p in baskets[k]})
        subset = defaultdict(list)
        for r in lines:
            if order_key(r) in keys:
                subset[r["product"]].append(r)
        pr = [
            dict(
                id=p,
                label=indexed[p]["label"],
                orders=n,
                penetration=ratio(n, len(keys)),
                qty=total(subset[p], "qty"),
                revenue=total(subset[p], "revenue"),
            )
            for p, n in sorted(hits.items(), key=lambda x: (-x[1], x[0]))
        ]
        sec = []
        for key in sorted({p["section"] for p in products} if keys else []):
            inside = [r for r in pr if indexed[r["id"]]["section"] == key]
            sec.append(
                dict(
                    name=key,
                    orders=section_hits[key],
                    penetration=ratio(section_hits[key], len(keys)),
                    avgDishes=ratio(total(inside, "orders"), len(keys)),
                    qty=total(inside, "qty"),
                    revenue=total(inside, "revenue"),
                )
            )
        tables.append(dict(name=name, products=pr, sections=sec, **order_totals(keys)))
    unverified = [o for o in heads if o.get("peopleStatus") != "confirmed"]
    unverified_income = [head_income[order_key(o)] for o in unverified]
    summary = dict(
        **order_totals(baskets),
        **volume,
        rawRows=len(data["items"]),
        rows=len(lines),
        skuCount=len(products),
        activeSkuCount=sum(p["qty"] > 0 for p in products),
        unverifiedPeopleOrders=len(unverified) if count is not None else None,
        unverifiedPeopleIncome=sum(unverified_income, D(0)) if all(
            v is not None for v in unverified_income
        ) else None,
        unverifiedPeopleOriginal=sum((number(o.get("originalPeople")) or 0 for o in unverified), D(0)),
        quantityUncertainRows=sum(r.get("quantityStatus") == "unknown" for r in lines),
        recognitionCount=len(recognition),
        emptyOrders=sum(not b for b in baskets.values()) if count is not None else None,
        observedDays=daily_days,
        unitTotals=[
            dict(unit=k, qty=total(v, "qty"), revenue=total(v, "revenue"))
            for k, v in group_units(lines).items()
        ],
        units=volume["qty"],
        cost=volume["expense"],
        coverage=ratio(volume["coveredRevenue"], volume["revenue"]),
        abcRevenue=abc["revenue"]["base"],
        abcProfit=abc["profit"]["base"],
    )
    comparable = [p for p in products if p["qty"] > 0 and p["price"] and p["cost"] is not None]
    summary["theoreticalMargin"] = (
        ratio(
            sum((p["price"] - p["cost"] for p in comparable), D(0)),
            total(comparable, "price"),
        )
        if comparable and len(comparable) == len([p for p in products if p["qty"] > 0])
        else None
    )
    return dict(
        summary=summary,
        products=products,
        recognitionProducts=recognition,
        recognitionBaskets=[sorted(v) for _, v in sorted(recognition_baskets.items())],
        recognitionPairs=recognition_pairs,
        sectionSamples=section_samples(data, heads, head_counts, recognition, recognition_baskets),
        peopleAudit=[
            {k: o.get(k) for k in ("day", "number", "originalPeople", "people", "peopleStatus",
                                    "peopleSource", "peopleReason", "dishIncome")}
            for o in heads
            if o.get("peopleStatus") != "confirmed" or o.get("peopleReason")
        ],
        emptyBaskets=[dict(day=k[0], number=k[1]) for k, b in sorted(baskets.items()) if not b],
        sections=groupings("section"),
        bands=groupings("band"),
        tables=tables,
        pairs=pairlist,
        baskets=[sorted(v) for _, v in sorted(baskets.items())],
        abc=abc,
        days=days,
    )



def group_units(lines):
    groups = defaultdict(list)
    for row in lines:
        groups[row.get("unit") or "单位待核"].append(row)
    return dict(sorted(groups.items()))


def pairs_for(baskets, indexed, count):
    pairs = Counter()
    for b in baskets.values():
        if len(b) > 500:
            raise ValueError("单桌产品种类异常，请检查订单号映射")
        pairs.update(combinations(sorted(b), 2))
    return [
        dict(a=a, b=b, orders=n, rate=ratio(n, count),
             aToB=ratio(n, indexed[a]["orders"]), bToA=ratio(n, indexed[b]["orders"]))
        for (a, b), n in sorted(pairs.items(), key=lambda x: (-x[1], x[0]))
    ]


def recognition_for(products, baskets, count):
    sizes = defaultdict(list)
    for product in products:
        if product["spu"] and product["unit"] and product["section"] != "未分类":
            key = tuple(product.get(k) for k in ("spu", "name", "unit", "section", "ingredient", "flavor", "role"))
            sizes[key].append(product)
    groups = {p["id"]: [p] for p in products}
    for candidates in sizes.values():
        if len(candidates) == 2 and {p["spec"] for p in candidates} == {"大份", "小份"}:
            members = sorted(p["id"] for p in candidates)
            identity = hashlib.sha256(("size:" + ":".join(members)).encode()).hexdigest()[:16]
            for member in members:
                del groups[member]
            groups[identity] = candidates
    lookup = {}
    indexed = {}
    for identity, members in groups.items():
        p = dict(members[0], id=identity, members=sorted(m["id"] for m in members),
                 memberSkus=sorted({m["sku"] for m in members}))
        if len(members) > 1:
            for key in ("revenue", "qty", "coveredRevenue", "coveredQty"):
                p[key] = total(members, key)
            for key in ("profit", "expense"):
                values = [m[key] for m in members if m.get(key) is not None]
                p[key] = sum(values, D(0)) if values else None
            p.update(label=p["name"], sku=None, spec="", margin=ratio(p["profit"], p["coveredRevenue"]),
                     price=ratio(p["revenue"], p["qty"]),
                     cost=ratio(p["expense"], p["qty"]) if p["qty"] == p["coveredQty"] else None,
                     abc=None, abcRevenueShare=None, profitShare=None,
                     daily=sum(m["daily"] for m in members) if all(m["daily"] is not None for m in members) else None,
                     revenueShare=sum(m["revenueShare"] or 0 for m in members))
        indexed[identity] = p
        for member in members:
            member["recognitionId"] = identity
            lookup[member["id"]] = identity
    unions = {k: {lookup[p] for p in v} for k, v in baskets.items()}
    hits = Counter(p for b in unions.values() for p in b)
    days = defaultdict(set)
    for (day, _), b in unions.items():
        for p in b:
            days[p].add(day)
    for identity, p in indexed.items():
        n = hits[identity]
        p.update(orders=n if count is not None else None, penetration=ratio(n, count),
                 orderDays=len(days[identity]) if count is not None else None,
                 revenuePerOrder=ratio(p["revenue"], n))
    pairs = pairs_for(unions, indexed, count) if any(len(v) > 1 for v in groups.values()) else None
    return sorted(indexed.values(), key=lambda p: (-p["revenue"], p["id"])), unions, pairs


def section_samples(data, heads, people, products, baskets):
    scope_by_name = defaultdict(set)
    roster_by_section = defaultdict(list)
    for p in products:
        scope_by_name[p["section"]]
    for evidence in data.get("sectionAvailability", []):
        scope_by_name[evidence["name"]].add(evidence.get("segment") or None)
    for row in data.get("roster", {}).values():
        if row.get("state") == "available":
            roster_by_section[row.get("section") or "未分类"].append(row)
    product_section = {p["id"]: p["section"] for p in products}
    product_members = {sku: p["id"] for p in products for sku in p.get("memberSkus", [p["sku"]])}
    segments = defaultdict(set)
    known_segments = {o.get("segment") for o in heads if o.get("segment")}
    for o in heads:
        if o.get("segment"):
            segments[o["segment"]].add(order_key(o))
    hit_counts = defaultdict(dict)
    for key, hits in baskets.items():
        for section, n in Counter(product_section[p] for p in hits).items():
            hit_counts[section][key] = n
    evidence_by_scope = {(r["name"], r.get("segment") or None): r for r in data.get("sectionAvailability", [])}
    result = []
    eligible_by_segment = {None: set(baskets), **segments}
    eight_by_segment = {seg: {k for k in keys if people[k] == 8} for seg, keys in eligible_by_segment.items()}
    for section, chosen in sorted(scope_by_name.items()):
        # Show independently observed demand opportunities for each known segment.
        for segment in sorted(chosen | known_segments, key=lambda x: x or "") or [None]:
            eligible = eligible_by_segment.get(segment, set())
            eight = eight_by_segment.get(segment, set())
            hits = hit_counts[section]
            observed = [hits.get(k, 0) for k in eight]
            demand = len(eligible.intersection(hits))
            evidence = evidence_by_scope.get((section, segment), {})
            roster_rows = [
                r for r in roster_by_section[section]
                if (r.get("segment") or None) == segment
            ]
            roster = {product_members.get(r["sku"], r["sku"]) for r in roster_rows}
            all_observed_present = bool(roster) and all(
                p in roster for k in eligible.intersection(hits)
                for p in baskets[k] if product_section[p] == section
            )
            available = bool(evidence.get("complete") is True and roster and all_observed_present
                             and not data.get("missingDays") and not data.get("summaryOnly")
                             and segment and all(o.get("segment") for o in heads))
            average = ratio(sum(observed), len(observed))
            recommendation = minimum = maximum = None
            status = "unknown"
            if available and observed and segment not in {"早餐", "早市", "breakfast"}:
                rounded = int((average * 5).to_integral_value(rounding=ROUND_CEILING))
                observed_total = sum(observed)
                loo = [
                    int((D(observed_total - n) * 5 / (len(observed) - 1)).to_integral_value(
                        rounding=ROUND_CEILING
                    )) for n in set(observed)
                ] if len(observed) > 1 else []
                if loo:
                    minimum, maximum = min(loo), max(loo)
                    signs = {(len(roster) > n, len(roster) < n) for n in (rounded, *loo)}
                    if len(signs) == 1:
                        status, recommendation = "confirmed", rounded
                    else:
                        status = "unstable"
                else:
                    status = "unstable"
            result.append(dict(
                name=section, segment=segment, orders=len(eligible), eightOrders=len(eight),
                demandOrders=demand, penetration=ratio(demand, len(eligible)),
                rosterCount=len(roster) if available else None, available=available, average=average,
                recommendation=recommendation, status=status, minimum=minimum, maximum=maximum,
            ))
    return result
