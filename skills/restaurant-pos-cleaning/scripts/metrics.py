"""One deterministic ledger for products, structural margin, checks and baskets."""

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


def aggregate(data, days):
    lines = [r for r in data["items"] if r["model"]]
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
            name=item["name"],
            label=item["label"],
            spec=item.get("spec") or "",
            unit=item.get("unit"),
            section=one(rows, "section") or "未分类",
            ingredient=one(rows, "ingredient"),
            flavor=one(rows, "flavor"),
            price=ratio(v["revenue"], v["qty"]) if v["qty"] else item["price"],
            cost=ratio(v["expense"], v["qty"]) if v["qty"] == v["coveredQty"] else None,
            orders=len(refs) if count else None,
            penetration=ratio(len(refs), count),
            daily=ratio(v["qty"], days) if not data.get("missingDays") else None,
            saleState="有销售" if v["qty"] > 0 else "在售依据待核",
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
    pairs = Counter()
    for b in baskets.values():
        if len(b) > 500:
            raise ValueError("单桌产品种类异常，请检查订单号映射")
        pairs.update(combinations(sorted(b), 2))
    pairlist = [
        dict(
            a=a,
            b=b,
            orders=n,
            rate=ratio(n, count),
            aToB=ratio(n, indexed[a]["orders"]),
            bToA=ratio(n, indexed[b]["orders"]),
        )
        for (a, b), n in sorted(pairs.items(), key=lambda x: (-x[1], x[0]))
    ]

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
        people = [head_counts[k] for k in keys]
        persons = int(sum(people)) if keys and all(people) else None
        return dict(
            orders=len(keys) if count is not None else None,
            people=persons,
            orderIncome=income,
            avgTicket=ratio(income, len(keys)),
            perPerson=ratio(income, persons),
            avgDishes=ratio(sum(len(baskets[k]) for k in keys), len(keys)),
        )

    head_counts = {order_key(o): number(o.get("people")) for o in heads}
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
    summary = dict(
        **order_totals(baskets),
        **volume,
        rawRows=len(data["items"]),
        rows=len(lines),
        skuCount=len(products),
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
        sections=groupings("section"),
        bands=groupings("band"),
        tables=tables,
        pairs=pairlist,
        baskets=[sorted(v) for _, v in sorted(baskets.items())],
        abc=abc,
        days=days,
    )
