"""Compare alternative lineups against the same set of eligible checks."""

from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal, ROUND_CEILING

D = Decimal
CLICK = D("0.10")
GAPS = (
    ("ingredient", "主食材"),
    ("band", "价格带"),
    ("section", "板块"),
    ("flavor", "味型"),
    ("function", "功能"),
)
UNKNOWN = {"", "--", "未知", "待核", "未分类", "待确认", "未提供"}


def amount(x):
    if x is None:
        return None
    if isinstance(x, bool):
        raise ValueError("数值字段不能是开关")
    value = D(str(x))
    if not value.is_finite() or abs(value.adjusted()) > 30:
        raise ValueError("数值必须有限")
    return value


def div(value, base):
    return D(value) / base if base is not None and base > 0 and value is not None else None


def add(rows, key):
    values = [amount(r.get(key)) for r in rows]
    return None if None in values else sum(values, D(0))


def band(price):
    return int((price / 10).to_integral_value(rounding=ROUND_CEILING)) if price and price > 0 else None


def products(facts, answers, floor):
    source = facts["products"]
    ids = {row["id"] for row in source}
    if len(ids) != len(source):
        raise ValueError("重复规格需要回到事实表核实")
    mapping, names = {}, {}
    # Explicit groupings take precedence. Never use a matching name or price as a key.
    groups = answers.get("groups", {})
    if not isinstance(groups, dict):
        raise ValueError("产品归并应按名称提供规格 ID")
    for name, group in groups.items():
        if not name.strip() or not isinstance(group, list) or len(group) < 2:
            raise ValueError("归并需明确产品名和至少两个规格")
        for ident in group:
            if ident in mapping or ident not in ids:
                raise ValueError("归并中存在重复或未核实规格")
            mapping[ident] = group[0]
        names[group[0]] = name
    for product in facts.get("recognitionProducts", []):
        members = product["members"]
        if len(members) < 2 or any(i in mapping for i in members):
            continue
        if not set(members) <= ids:
            raise ValueError("认知产品含未核实规格")
        primary = members[0]
        names[primary] = product["label"]
        for key in members:
            mapping[key] = primary
    by_group = defaultdict(list)
    for row in source:
        ident = row["id"]
        by_group[mapping.setdefault(ident, ident)].append(row)
    attrs = answers.get("attributes", {})
    if not isinstance(attrs, dict) or any(
        k not in ids or not isinstance(v, dict) for k, v in attrs.items()
    ):
        raise ValueError("属性需要使用本次产品 ID")
    total = facts["summary"]["orders"]
    baskets, counts = None, Counter()
    if facts.get("baskets"):
        if len(facts["baskets"]) != total:
            raise ValueError("点菜记录与独立桌数不一致")
        baskets = []
        for receipt in facts["baskets"]:
            if not isinstance(receipt, list) or any(k not in ids for k in receipt):
                raise ValueError("点菜记录含未核对的产品 ID")
            basket = {mapping[k] for k in receipt}
            baskets.append(basket)
            counts.update(basket)
    result = {}
    for ident, members in by_group.items():
        revenue, qty = add(members, "revenue"), add(members, "qty")
        if revenue is None or qty is None:
            raise ValueError("缺少分组金额或销量")
        sales = [r for r in members if (amount(r.get("qty")) or 0) > 0]
        units = {r["unit"] for r in sales if r.get("unit")}
        if len(units) > 1:
            raise ValueError("计量单位不同的规格需要先核对换算")
        complete = bool(sales) and all(
            amount(r.get("coveredRevenue")) == amount(r.get("revenue"))
            and (r.get("coveredQty") is None or amount(r["coveredQty"]) == amount(r["qty"]))
            for r in sales
        )
        gp = add(sales, "profit") if complete else None
        price, margin = div(revenue, qty), div(gp, revenue)
        orders = (
            counts[ident]
            if baskets is not None
            else (members[0].get("orders") if len(members) == 1 else None)
        )
        if orders is not None and (orders < 0 or total is None or orders > total):
            raise ValueError("点单桌数不在当前订单范围内")
        click = div(orders, total)
        if baskets is None and len(members) == 1 and click is None and total:
            click = amount(members[0].get("penetration"))
        record = dict(
            id=ident,
            label=names.get(ident, members[0]["label"]),
            members=members,
            qty=qty,
            price=price,
            revenue=revenue,
            gp=gp,
            margin=margin,
            orders=orders,
            click=click,
            band=band(price),
            unit=next(iter(units), None),
        )
        for key in ("section", "ingredient", "flavor", "function"):
            values = {
                attrs.get(m["id"], {}).get(key, m.get(key)) if key != "section" else m.get(key)
                for m in members
            }
            value = next(iter(values)) if len(values) == 1 else None
            record[key] = value if isinstance(value, str) and value.strip() not in UNKNOWN else None
        measurable = (
            orders
            and qty > 0
            and price
            and price > 0
            and margin is not None
            and floor is not None
            and click is not None
        )
        checks = (click > CLICK, margin > floor) if measurable else None
        record["checks"] = checks
        record["score"] = sum(checks) if checks else None
        record["gap"] = (
            (floor - margin if checks[0] else CLICK - click) if checks and sum(checks) == 1 else None
        )
        result[ident] = record
    return result, mapping, baskets


def quadrants(baskets, team):
    if not baskets or not team or len(team) < 2:
        return None
    head, rest = team[0]["id"], {r["id"] for r in team[1:]}
    counts = Counter((head in basket, bool(rest & basket)) for basket in baskets)
    return [counts[key] for key in ((True, True), (False, True), (True, False), (False, False))]


def summarize(team, facts, baskets):
    full = facts["summary"]
    rev = add(team, "revenue")
    gp = add(team, "gp")
    q = quadrants(baskets, team)
    return dict(
        team=team,
        share=div(rev, amount(full["revenue"])),
        profitShare=div(gp, amount(full["profit"])) if amount(full.get("coverage")) == 1 else None,
        margin=div(gp, rev),
        price=div(rev, add(team, "qty")) if len({p["unit"] for p in team}) == 1 else None,
        quadrants=q,
        link=div(q[0], len(baskets)) if q else None,
        passed=sum(r["score"] == 2 for r in team),
    )


def match_team(head, pool, reserves, slots):
    team, picked = [head], {head["id"]: "候选帅"}
    counts = Counter([head["ingredient"]])
    for candidates in (pool, reserves):
        while len(team) <= slots:
            remaining = [
                r
                for r in candidates
                if r["id"] not in picked and (not r["ingredient"] or counts[r["ingredient"]] < 2)
            ]
            if not remaining:
                break
            next_row = remaining[0]
            reason = "双项优先" if candidates is pool else "单项补位"
            if candidates is pool:
                for k, label in GAPS:
                    seen = {r[k] for r in team}
                    missing = next((r for r in remaining if r[k] and r[k] not in seen), None)
                    if missing:
                        next_row, reason = missing, f"补{label}空缺"
                        break
            team.append(next_row)
            picked[next_row["id"]] = reason
            counts[next_row["ingredient"]] += 1
    # Exhaust both normal pools before proposing an exception to the two-item cap.
    for candidate in pool + reserves:
        if len(team) > slots:
            break
        if candidate["id"] not in picked:
            team.append(candidate)
            picked[candidate["id"]] = "同类超限待核"
            counts[candidate["ingredient"]] += 1
    # Replace repeat ingredients only, never the head. Unknown produce isn't vegetarian evidence.
    for candidate in pool + reserves:
        if counts["素"] >= 2:
            break
        if candidate["ingredient"] != "素" or candidate["id"] in picked:
            continue
        remove = next(
            (
                r
                for r in reversed(team[1:])
                if r["ingredient"]
                and r["ingredient"] != "素"
                and counts[r["ingredient"]] > 1
                and r["score"] <= candidate["score"]
            ),
            None,
        )
        if remove:
            team[team.index(remove)] = candidate
            del picked[remove["id"]]
            picked[candidate["id"]] = "补素菜选择"
            counts["素"] += 1
            counts[remove["ingredient"]] -= 1
    return team, picked


def forecasts(team, facts, growth):
    s = facts["summary"]
    days = facts["days"]
    if (
        growth is None
        or not team
        or not team["share"]
        or not days
        or not s["orders"]
        or facts.get("missingDays")
        or any(r.get("daily") is None for p in team["team"] for r in p["members"] if r.get("qty"))
    ):
        return [], []
    base = amount(s["revenue"]) / days
    stages = [
        ("未来一周", 7, 1 + growth * 7 / days),
        ("未来一月", 30, 1 + growth),
        ("未来一季", 92, (1 + growth) ** 3),
    ]
    periods = []
    for label, length, factor in stages:
        if factor < 0:
            raise ValueError("该增幅与样本天数导致负目标，需核实")
        share = min(D(1), team["share"] * factor)
        day = base * factor
        periods.append(dict(label=label, length=length, share=share, day=day, core=day * share))
    members = team["team"]
    if not all(r["price"] and r["click"] and r["orders"] for r in members):
        return periods, []
    weights = [r["price"] * r["click"] for r in members]
    targets = []
    for product, w in zip(members, weights):
        day_sales = periods[1]["core"] * w / sum(weights)
        need = day_sales / product["price"]
        potential = D(s["orders"]) / days * product["qty"] / product["orders"]
        ability = potential * product["click"]
        required = need / potential
        targets.append(
            dict(
                product=product,
                day_sales=day_sales,
                need=need,
                ability=ability,
                required=required,
                gap=required - product["click"],
                ratio=need / ability,
            )
        )
    return periods, sorted(targets, key=lambda x: -x["gap"])


def simulate(facts, proposal):
    # Use actual table-type quantities. This is click rate × portions per
    # ordering table, without a second rounding or an invented table size.
    # Value the remaining units at their own unit-specific average.
    amounts, volumes = Counter(), Counter()
    units = {}
    for product in facts["products"]:
        unit = product.get("unit")
        units[product["id"]] = unit
        amounts[unit] += amount(product["revenue"])
        volumes[unit] += amount(product["qty"])
    unit_prices = (
        {r["id"]: amount(r["price"]) for row in proposal["team"] for r in row["members"]}
        if proposal
        else {}
    )
    output = []
    for t in facts.get("tables", []):
        if t["name"] == "恰好 8 人" or not t["orders"]:
            continue
        records = t.get("products", [])
        qty = add(records, "qty") if records else None
        per_table = div(qty, t["orders"])
        sales = None
        if unit_prices and qty is not None:
            parts = [p for p in records if p["id"] in unit_prices]
            if all(p.get("revenue") is not None or unit_prices[p["id"]] is not None for p in parts):
                sales = (
                    sum(
                        (
                            amount(p["revenue"])
                            if p.get("revenue") is not None
                            else unit_prices[p["id"]] * amount(p["qty"])
                        )
                        for p in parts
                    )
                    + sum(amount(p["qty"]) * (div(amounts[units[p["id"]]], volumes[units[p["id"]]]) or 0)
                          for p in records if p["id"] not in unit_prices)
                )
        output.append(
            dict(
                name=t["name"],
                tables=t["orders"],
                share=div(t["orders"], facts["summary"]["orders"]),
                dishes=t.get("avgDishes"),
                qty=per_table if len({units[p["id"]] for p in records}) == 1 else None,
                avg=div(sales, t["orders"]),
                per=div(sales, t.get("people")),
            )
        )
    return output


def plan(facts, answers):
    if facts.get("version") != 1 or not isinstance(answers, dict):
        raise ValueError("需要第一版事实和本轮输入")
    if "testAssumptions" in answers and type(answers["testAssumptions"]) is not bool:
        raise ValueError("请明确是否使用测试假设")
    if type(facts.get("days")) is not int or facts["days"] <= 0:
        raise ValueError("营业天数必须是正整数")
    floor, growth = amount(answers.get("threshold")), amount(answers.get("growth"))
    slots = answers.get("generalSlots", 9)
    if floor is not None and not 0 < floor < 1:
        raise ValueError("门店理论毛利率应为 0 与 1 之间的小数")
    if growth is not None and growth <= -1:
        raise ValueError("月增幅须大于负百分之百")
    if type(slots) is not int or slots < 0:
        raise ValueError("配将席位须为非负整数")
    target = amount(answers.get("targetPerPerson"))
    if target is not None and target <= 0:
        raise ValueError("目标人均须为正值")
    menu, ids, baskets = products(facts, answers, floor)
    champion = answers.get("champion")
    generals = answers.get("generals", [])
    if not isinstance(generals, list) or (generals and not champion):
        raise ValueError("现有将名单必须与已确认的帅一起提供")
    given = ([champion] if champion is not None else []) + generals
    if any(not isinstance(k, str) or k not in ids for k in given):
        raise ValueError("提供的名单与本轮事实 ID 不符")
    current_ids = [ids[k] for k in given]
    if len(set(current_ids)) != len(current_ids):
        raise ValueError("现有名单包含同一认知产品的重复席位")
    current = [menu[k] for k in current_ids]
    actual = summarize(current, facts, baskets) if current and "generals" in answers else None

    def ranking(r):
        return (-r["click"], -r["margin"], r["id"])

    pool = sorted((r for r in menu.values() if r["score"] == 2), key=ranking)
    reserve = sorted(
        (r for r in menu.values() if r["score"] == 1),
        key=lambda r: (not r["checks"][0], r["gap"], r["id"]),
    )
    highest = sorted(pool, key=lambda r: (-r["margin"], -r["click"], r["id"]))
    def resolve(key):
        if not isinstance(key, str) or key not in ids:
            raise ValueError("请核实指定帅的本店产品 ID")
        return menu[ids[key]]

    chosen = answers.get("heroPick")
    preferred = resolve(chosen) if chosen is not None else None
    candidates = answers.get("heroCandidates", [])
    if not isinstance(candidates, list):
        raise ValueError("备选帅须按产品 ID 列出")
    named = [resolve(key) for key in candidates]
    top_ids = {r["id"] for r in highest[:3]}
    leader = next((r for r in pool[:3] if r["id"] in top_ids), None)
    if preferred:
        selected, why = preferred, "经营者指定帅"
    elif leader:
        selected = leader
        why = "点击率与毛利率双第一" if leader == highest[0] == pool[0] else "双项前三中点击率最高"
    elif pool:
        selected, why = pool[0], "达标池点击率第一"
    else:
        selected, why = None, ""
    options, best = [], None
    heads = [(selected, why)] + [(p, "备选方案") for p in named]
    heads += [(p, "现帅保留案") for p in current[:1]]
    heads += [(p, "达标池点击率第一") for p in pool[:1]]
    heads += [(p, "达标池毛利率第一") for p in highest[:1]]
    heads += [(p, "达标池备选") for p in pool]
    for head, reason in heads:
        if not head or any(alt["team"][0]["id"] == head["id"] for alt in options):
            continue
        team, reasons = match_team(head, pool, reserve, slots)
        reasons[head["id"]] = reason
        option = dict(**summarize(team, facts, baskets), reasons=reasons)
        options.append(option)
        if head is selected:
            best = option
        if len(options) == 3:
            break
    for candidate in options:
        members = candidate["team"]
        q = candidate["quadrants"]
        if (
            len({p["id"] for p in members}) != len(members)
            or len(members) > slots + 1
            or (q and sum(q) != facts["summary"]["orders"])
        ):
            raise ValueError("席位或联动桌数未通过守恒检查")
    forecast, targets = forecasts(best, facts, growth)
    return dict(
        selectionReason=why,
        current=current,
        actual=actual,
        options=options,
        best=best,
        floor=floor,
        growth=growth,
        target=target,
        menu=menu,
        pool=pool,
        reserve=reserve,
        slots=slots,
        forecast=forecast,
        targets=targets,
        tables=simulate(facts, best),
        mapping=ids,
        hasEight=any(t["name"] == "恰好 8 人" and t["orders"] for t in facts.get("tables", [])),
    )
