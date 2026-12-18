"""Planning checks. Product grades and historical order denominators are read-only."""

from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal as D, ROUND_CEILING
import re

from report_ui import num, pct

SOURCES = ("升位", "改版", "回归", "全新")
METRICS = {"结构营业额": "revenue", "毛利额": "profit", "桌均道数": "avgDishes", "人均消费": "perPerson"}


def require(test, message):
    if not test:
        raise ValueError(message)


def number(value, *, floor=None, ceiling=None):
    if value is None:
        return None
    require(not isinstance(value, bool), "请使用数值而非布尔值")
    x = D(str(value))
    require(
        x.is_finite() and (floor is None or x >= floor) and (ceiling is None or x <= ceiling),
        "金额、占比或规划数量超出范围",
    )
    return x


def divide(a, b):
    return number(a) / number(b) if a is not None and b is not None and number(b) > 0 else None


def amount(x):
    return num(x) + " 元" if x is not None else "待核"


def n(x):
    return num(x, 0) if x is not None else "待确认"


def contribution(r, s):
    return amount(r.get("profit")) + " · " + pct(divide(r.get("profit"), s["profit"]))


def complete(r):
    return (
        r.get("profit") is not None
        and r.get("margin") is not None
        and r.get("coveredRevenue") == r.get("revenue")
        and r.get("coveredQty", r.get("qty")) == r.get("qty", r.get("units"))
    )


def priority(products):
    """Weak performance has a high review score. Ties share the midpoint of their ranks."""
    eligible = [r for r in products if complete(r) and r.get("penetration") is not None]
    if len(eligible) < 2:
        return {}
    result = defaultdict(D)
    for key, weight in (("penetration", ".4"), ("profit", ".3"), ("margin", ".3")):
        groups = defaultdict(list)
        for r in eligible:
            groups[number(r[key])].append(r["id"])
        ahead = 0
        for _, ids in sorted(groups.items(), reverse=True):
            rank = (D(ahead) + D(len(ids) - 1) / 2) / (len(eligible) - 1)
            for product in ids:
                result[product] += D(weight) * rank
            ahead += len(ids)
    return result


def reasons(r, summary):
    flags = []
    if r.get("penetration") is not None and number(r["penetration"]) < D(".03"):
        flags.append("点击率低于 3%")
    if r.get("abc") == "CC":
        flags.append("双维 CC")
    if (
        complete(r)
        and complete(summary)
        and (r.get("abc") or "").endswith("C")
        and number(r["margin"]) < number(summary["margin"])
    ):
        flags.append("毛利贡献 C 且毛利率低于全店")
    if r.get("daily") is not None and 0 < number(r["daily"]) < 1:
        flags.append("日销不足一份")
    if r.get("qty") == 0 and r.get("saleState") == "全期在售":
        flags.append("全期在售未售")
    return flags


def menu_plan(facts, answers):
    require(facts["version"] == 1 and facts.get("products"), "请提供有效的单店事实 v1")
    rows = facts["products"]
    summary = facts["summary"]
    products = {r["id"]: r for r in rows}
    require(len(rows) == len(products) == summary.get("skuCount"), "存在重复产品身份或产品清单不完整")
    quarter = answers.get("quarter")
    if quarter:
        require(
            isinstance(quarter, str) and re.fullmatch(r"[0-9]{4}[- ]?Q[1-4]", quarter), "计划季度应使用 YYYYQ1 至 YYYYQ4"
        )
    launch = date.fromisoformat(answers["launchDate"]) if answers.get("launchDate") else None
    if launch and quarter:
        require(
            int(quarter[:4]) == launch.year and int(quarter[-1]) == (launch.month - 1) // 3 + 1,
            "上新日期不在确认的季度内",
        )
    require(isinstance(answers.get("testAssumptions", False), bool), "测试标记须为布尔值")
    threshold = number(answers.get("threshold"), floor=0)
    require(threshold is None or threshold < 1, "毛利目标须低于 100%")
    growth = number(answers.get("growth"), floor=-1)
    metric = answers.get("growthMetric")
    require(not metric or metric in METRICS, "增幅指标无法与观测事实对齐")
    baseline = summary.get(METRICS.get(metric, ""))
    if metric == "毛利额" and not complete(summary):
        baseline = None
    target = (
        number(baseline) * (1 + growth) if baseline is not None and growth is not None and number(baseline) > 0 else None
    )
    cuts = [number(c, floor=0) for c in answers.get("priceCuts", [])]
    require(cuts == sorted(set(cuts)) and all(c > 0 for c in cuts), "本店自然价格带须为递增正数")
    protected = answers.get("protected", [])
    exits = answers.get("exits", [])
    for selected in (protected, exits):
        require(
            isinstance(selected, list) and set(selected) <= products.keys() and len(set(selected)) == len(selected),
            "保护或退出名单须使用本次唯一产品 ID",
        )
    locked = set(protected)
    champion = answers.get("champion")
    if champion is not None:
        require(champion in products, "已确认的帅不在本次产品范围")
        locked.add(champion)
    exemptions = answers.get("exemptions", {})
    require(isinstance(exemptions, dict) and exemptions.keys() <= products.keys(), "豁免记录与本店产品不符")
    locked.update(exemptions)
    require(not locked.intersection(exits), "帅、保护菜及豁免菜不能进入退出名单")
    scores = priority(rows)
    flags = {r["id"]: reasons(r, summary) for r in rows}
    pool = [r for r in rows if r["id"] not in locked and flags[r["id"]]]
    pool.sort(key=lambda r: (-scores.get(r["id"], -1), r["id"]))
    candidates = answers.get("candidates", [])
    require(
        isinstance(candidates, list)
        and all(isinstance(c, dict) and isinstance(c.get("name"), str) and c["name"].strip() for c in candidates),
        "候选必须带名称",
    )
    require(len({c["name"] for c in candidates}) == len(candidates), "候选名称含规格后仍有重复")
    for c in candidates:
        require(not c.get("source") or c["source"] in SOURCES, "须明确候选来源")
        require(c.get("role") != "帅", "不能通过季度上新更换已确认的帅")
        for key in ("section", "station", "source", "pitch", "pitchType"):
            require(c.get(key) is None or isinstance(c[key], str), "候选板块、档口、来源和话术须用文本")
        for k in ("price", "cost", "forecastQty", "minutes", "minimumOrder", "valuePrice"):
            number(c.get(k), floor=0)
    candidates = sorted(candidates, key=lambda c: SOURCES.index(c["source"]) if c.get("source") else 4)
    planned = answers.get("newCount")
    require(planned is None or type(planned) is int and 0 <= planned <= len(rows), "拟上新数须在本店可核菜单范围内")
    if planned is None and candidates:
        planned = len(candidates)
    released = answers.get("releases", {})
    require(isinstance(released, dict) and released.keys() <= set(exits), "工时释放须对应本次拟退出产品")
    hours = defaultdict(D)
    confirmed = []
    for product in exits:
        record = released.get(product, {})
        mins = number(record.get("minutes"), floor=0)
        evidence = [record.get(k) for k in ("station", "operator", "kitchen")]
        if mins and all(isinstance(v, str) and v.strip() not in {"", "未知", "待核", "待确认"} for v in evidence):
            hours[record["station"]] += mins
            confirmed.append(product)
    required = defaultdict(D)
    for c in candidates:
        mins = number(c.get("minutes"), floor=0)
        if c.get("station") and mins:
            required[c["station"]] += mins
    issues = []
    if not quarter or not launch:
        issues.append("计划季度与 T0 待确认")
    if target is None or threshold is None:
        issues.append("增幅口径、基数或毛利目标不完整")
    if not cuts:
        issues.append("本店自然价格带待确认")
    if "champion" not in answers or "protected" not in answers:
        issues.append("现有帅及保护名单待确认")
    if planned is None or "exits" not in answers:
        issues.append("一进一出数量待确认")
    elif planned != len(exits):
        issues.append("拟上新与拟退出数量不等，退回存量清算")
    if planned is not None and planned > (5 if len(rows) > 60 else 3):
        issues.append("超过季度上新量的试算上限，先核对承载能力")
    if planned is not None and len(candidates) != planned:
        issues.append("候选清单未对齐拟上新数")
    if len(confirmed) != len(exits) or not required or not all(c.get("station") and c.get("minutes") for c in candidates):
        issues.append("经营者和厨政双确认、分档口工时待补")
    elif any(k not in hours or required[k] > hours[k] for k in required):
        issues.append("同档口释放工时不足")
    ceilings = answers.get("stationLimits", {})
    require(isinstance(ceilings, dict), "档口上限须按本店档口提供")
    added = Counter(c.get("station") for c in candidates if c.get("station"))
    removed = Counter(released[rid]["station"] for rid in confirmed)
    checks = []
    capacity_pending = not added
    for station in sorted(added):
        limits = ceilings.get(station, {})
        previous = number(limits.get("count"), floor=0)
        maximum = number(limits.get("maxCount"), floor=0)
        before = number(limits.get("peakMinutes"), floor=0)
        after = number(limits.get("projectedMinutes"), floor=0)
        tolerance = number(limits.get("growthLimit"), floor=0)
        proposed = previous - removed[station] + added[station] if previous is not None else None
        ratio = after / before - 1 if after and before else None
        if any(v is None for v in (proposed, maximum, ratio, tolerance)):
            state = "缺档口上限或高峰时长"
            capacity_pending = True
        elif proposed < 0 or proposed > maximum or ratio > tolerance:
            state = "超过承载范围，重新分批"
            capacity_pending = True
        else:
            state = "数值未超本店上限，待厨政核实"
        checks.append(
            [
                station + " · 产能",
                state,
                f"拟保留 {n(proposed)} 道，上限 {n(maximum)} 道。高峰时长增幅 {pct(ratio)}，上限 {pct(tolerance)}",
                "按高峰并发量复测",
            ]
        )
    if capacity_pending:
        issues.append("档口产能待核或超限")
    if not candidates or not all(c.get("season") and c.get("seasonEnd") for c in candidates):
        issues.append("时令窗口与收官处置待核")
    if not candidates or not all(
        c.get("lock") and c.get("minimumOrder") is not None and c.get("substitute") for c in candidates
    ):
        issues.append("供应承诺三栏待补")
    if sum(c.get("source") == "全新" for c in candidates) * 2 > len(candidates):
        issues.append("全新菜超过候选的一半，优先复查升位和改版")
    if facts.get("mode") == "simulation" or not complete(summary):
        issues.append("历史毛利未完整核实，不作退出结论")
    price_bands = []
    if cuts:
        assignments = defaultdict(list)
        for r in rows:
            v = number(r.get("price"))
            if v is not None and v > 0:
                idx = next((i for i, x in enumerate(cuts) if v <= x), len(cuts))
                assignments[idx].append(r)
        for i in range(len(cuts) + 1):
            label = (
                f"≤{num(cuts[0])} 元"
                if not i
                else f">{num(cuts[-1])} 元"
                if i == len(cuts)
                else f"({num(cuts[i - 1])}, {num(cuts[i])}] 元"
            )
            price_bands.append((label, assignments[i]))
    eight = next((t for t in facts["tables"] if t["name"] == "恰好 8 人" and t["orders"]), {})
    board = {r["name"]: number(r.get("avgDishes")) for r in eight.get("sections", [])}
    minimum = {k: int((v * 5).to_integral_value(rounding=ROUND_CEILING)) for k, v in board.items() if v is not None}
    return dict(
        products=products,
        champion=champion,
        locked=locked,
        exemptions=exemptions,
        exits=exits,
        threshold=threshold,
        quarter=quarter,
        launch=launch,
        planned=planned,
        metric=metric,
        growth=growth,
        baseline=baseline,
        target=target,
        candidates=candidates,
        pool=pool,
        scores=scores,
        flags=flags,
        confirmed=confirmed,
        hours=hours,
        required=required,
        issues=issues,
        stationChecks=checks,
        price_bands=price_bands,
        eight=eight,
        board=board,
        minimum=minimum,
    )


def simulation(rows, excluded, full):
    """Static holdout. Preserve the original grade; never assign new ABC classes."""
    kept = [r for r in rows if r["id"] not in excluded]
    cc = sum(r.get("abc") == "CC" for r in kept) if all(r.get("abc") for r in rows) else None
    margin = divide(sum(number(r["profit"]) for r in kept), sum(number(r["revenue"]) for r in kept)) if full else None
    return (len(kept), cc, margin)


def price_review(c, threshold):
    cost = number(c.get("cost"))
    floor = cost / (1 - threshold) if cost and threshold is not None else None
    market = c.get("market", [])
    require(isinstance(market, list), "市场样本须为本次同渠道的清单")
    prices = [number(r.get("price"), floor=0) for r in market]
    for r in market:
        if r.get("date"):
            date.fromisoformat(r["date"])
    usable = (
        len({r.get("shop") for r in market if r.get("shop")}) >= 3
        and len({r.get("channel") for r in market}) == 1
        and all(r.get("date") and r.get("channel") for r in market)
        and all(prices)
    )
    value = number(c.get("valuePrice"))
    price = number(c.get("price"))
    status = "三锚依据待补"
    if price is not None and floor is not None and price < floor:
        status = "低于成本锚，须调整价格或成本"
    elif usable and floor is not None and value is not None:
        low = max(min(prices), floor)
        status = (
            "三锚冲突，回看规格与配方"
            if not low <= value <= max(prices)
            else "拟售价与取位不同"
            if price is not None and price != value
            else "取位可比，待经营者定价"
        )
    return floor, (min(prices), max(prices)) if usable else None, status


def tasting(c):
    panel = c.get("tasting", [])
    if not panel:
        return "未提交盲测"
    require(
        all(len(person) == 5 and all(number(x, floor=1, ceiling=5) is not None for x in person) for person in panel),
        "每份盲评须含五项 1 到 5 分的打分",
    )
    if len(panel) < 5:
        return "盲测人数不足五人"
    averages = [sum(map(number, col)) / len(panel) for col in zip(*panel)]
    avg = sum(averages) / 5
    return f"均分 {num(avg)} · " + ("达到试评参考线，待核岗位" if min(averages) > 2 and avg >= D("3.5") else "需复试")
