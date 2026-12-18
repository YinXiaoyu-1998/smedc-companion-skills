#!/usr/bin/env python3
"""Render the nine-part menu diagnosis from one verified snapshot."""

import argparse
from collections import defaultdict
from datetime import date
import re
from decimal import Decimal as D

import profit_charts as charts
from report_ui import document, e, kpis, load_inputs, note, num, pct, section, sub, table, write_report

TYPES = ("1–2 人", "3–4 人", "5–6 人", "7 人以上")
STYLE = """<style>
.diagnosis-rating{background:var(--paper);border:1px solid var(--line);border-radius:14px;padding:clamp(16px,2.3vw,32px);margin-bottom:22px}
.profit-chart{overflow:auto;max-width:100%;margin:18px auto;break-inside:avoid}
.profit-chart svg{display:block;width:100%;max-width:760px;min-width:570px;margin:auto}
.diagnosis-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin-block:12px}
.diagnosis-grid article{padding:18px;border-top:3px solid #ae7621;background:#faf7f1;overflow-wrap:anywhere}
.diagnosis-grid article b{color:#965c10;display:block;font-size:14px;margin-bottom:8px}
.diagnosis-grid article strong{font-size:18px;line-height:1.45}
.verdict{border-left:3px solid #c39238;padding:10px 16px;background:#fff9ee;margin:16px 0;line-height:1.75}
.diagnosis-questions li{padding:10px 0;border-bottom:1px solid #dfddd8}
.diagnosis-questions strong{padding-right:1em}
@media(max-width:760px){.diagnosis-grid{grid-template-columns:1fr}}
@media print{.profit-chart{overflow:visible}.profit-chart svg{min-width:0}.diagnosis-grid{grid-template-columns:repeat(3,1fr)}}
</style>"""


def dec(value):
    return None if value is None else D(str(value))


def ratio(a, b):
    return dec(a) / dec(b) if a is not None and b is not None and dec(b) > 0 else None


def delta(a, b):
    return dec(a) - dec(b) if a is not None and b is not None else None


def points(v):
    return "待核" if v is None else f"{num(v * 100)} 个百分点"


def amount(v):
    return "待核" if v is None else f"{num(v)} 元"


def count(v):
    return "待核" if v is None else num(v, 0)


def share(value, total):
    return "待核" if value is None else f"{amount(value)} · {pct(ratio(value, total))}"


def total(rows, key):
    return sum((dec(r[key]) for r in rows if r.get(key) is not None), D(0))


def p(text):
    return f"<p>{e(text)}</p>"


def explain(content):
    return f'<div class="verdict">{e(content)}</div>'


def details(label, body):
    return f"<details><summary>{e(label)}</summary>{body}</details>"


def view(title, headers, data, numbers):
    columns = headers.split("|")
    if not data or any(len(r) != len(columns) for r in data):
        raise ValueError("诊断表缺少项目或列不一致")
    return table(columns, data, caption=title, numeric=numbers)


def rank(products, key):
    return sorted((r for r in products if r.get(key) is not None), key=lambda r: (-dec(r[key]), r["id"]))


def shape(values):
    if any(x is None for x in values):
        return "暂不判型"
    a, b, c = values
    if a > b > c:
        return "倒三角"
    if a < b < c:
        return "正三角"
    if b > max(a, c):
        return "菱形"
    if b < min(a, c):
        return "沙漏型"
    return "过渡形态"


def concentration(products, revenue):
    return [ratio(total(products[:n], "revenue"), revenue) if products else None for n in (1, 3, 10, 20)]


def abc_groups(products, abc):
    # Grades and threshold eligibility come from the shared calculation.
    if not all((abc.get(k) or {}).get(field) is not None for k in ("revenue", "profit") for field in ("a", "b")):
        return []
    return [
        r
        for r in products
        if r.get("abc") in {a + b for a in "ABC" for b in "ABC"}
        and r.get("profit") is not None
        and r.get("coveredRevenue") == r["revenue"]
        and r.get("coveredQty", r["qty"]) == r["qty"]
    ]


def make_bands(facts, s, full):
    # The common file may be sparse. Only fill known-empty bands once its
    # partition covers the entire positive-quantity sample.
    bands = facts["bands"]
    by_upper = {}
    other = []
    for b in bands:
        label = b["name"]
        match = re.fullmatch(r"(\d+)[–-](\d+)\s*元", label)
        if match and int(match[2]) - int(match[1]) == 10 and int(match[2]) % 10 == 0:
            upper = int(match[2])
            if upper in by_upper:
                raise ValueError("价格分档不能重叠")
            by_upper[upper] = b
        else:
            other.append({**b, "name": "零价及非正价"} if label in ("-10–0 元", "-10-0 元") else b)
    complete = bool(bands) and abs(total(bands, "qty") - dec(s["units"])) < D(".00000001")
    absent = 0 if complete else None
    output, gaps = [], []
    displayed = []
    for upper in sorted(set(range(10, 101, 10)) | set(by_upper)):
        row = by_upper.get(upper)
        if row is None:
            row = dict(
                name=f"{upper - 10}–{upper} 元",
                skuCount=absent,
                revenue=absent,
                qty=absent,
                coveredQty=absent,
                profit=absent if s["profit"] is not None else None,
                margin=None,
            )
        displayed.append(row)
    for b in displayed + other:
        n = b["skuCount"]
        qty = ratio(b["qty"], s["units"])
        profit = ratio(b.get("profit"), s["profit"])
        # A cost subset has a different denominator. Use it on both sides or omit this comparison.
        basis = qty if full else ratio(b.get("coveredQty"), s.get("coveredQty"))
        gaps.append((b["name"], delta(basis, profit) if n else None))
        output.append(
            [
                f"{b['name']} · {count(n)} 道",
                pct(ratio(n, s["skuCount"])),
                pct(qty),
                share(b["revenue"], s["revenue"]),
                share(b.get("profit"), s["profit"]),
                pct(b.get("margin")),
            ]
        )
    return output, gaps


def build(facts, answers):
    if facts.get("version") != 1:
        raise ValueError("不支持的事实版本")
    s, products, abc = facts["summary"], facts["products"], facts["abc"]
    if not products or not s.get("skuCount"):
        raise ValueError("没有可核验的菜单产品，请先检查门店、期间和剔除范围")
    if len(products) != s["skuCount"]:
        raise ValueError("产品清单与汇总道数不一致，不能用截断清单作集中度")
    by_id = {r["id"]: r for r in products}
    if len(by_id) != len(products):
        raise ValueError("产品身份重复，请检查规格映射")
    full = (
        s.get("profit") is not None
        and s.get("coveredRevenue") == s["revenue"]
        and s.get("coveredQty", s["units"]) == s["units"]
    )
    basis = "全量" if full else "成本可核子集" if s["profit"] is not None else "成本未覆盖"
    if facts["mode"] == "simulation":
        basis = "模拟 · " + basis
    rev, gp = s["revenue"], s["profit"]
    sales = rank(products, "revenue")
    profit = rank(
        [
            r
            for r in products
            if r["revenue"] > 0
            and r["qty"] > 0
            and r["revenue"] == r.get("coveredRevenue")
            and r.get("coveredQty", r["qty"]) == r["qty"]
        ],
        "profit",
    )
    profit_base = s.get("abcProfit", total(profit, "profit"))
    qty = rank(products, "qty")
    overlaps = set.intersection(*({r["id"] for r in rows[:10]} for rows in (sales, profit, qty)))
    shares = concentration(sales, rev)
    classified = abc_groups(products, abc)
    group_rev, group_gp = total(classified, "revenue"), total(classified, "profit")
    segments = [
        ("头部", [r for r in classified if r["abc"] == "AA"]),
        ("腰部", [r for r in classified if r["abc"] not in {"AA", "CC"}]),
        ("尾部", [r for r in classified if r["abc"] == "CC"]),
    ]
    levels = [
        (
            label,
            len(rows) if classified else None,
            ratio(total(rows, "revenue"), group_rev),
            ratio(total(rows, "profit"), group_gp),
        )
        for label, rows in segments
    ]
    form = shape([r[2] for r in levels])
    head_gap = delta(levels[0][3], levels[0][2])
    tail = pct(ratio(len(segments[2][1]), len(classified)))
    cells = {}
    if classified:
        for code in (x + y for x in "ABC" for y in "ABC"):
            members = rank([r for r in classified if r["abc"] == code], "revenue")
            cells[code] = (
                len(members),
                ratio(total(members, "revenue"), group_rev),
                ratio(total(members, "profit"), group_gp),
                members[0]["label"] if members else None,
            )
    sections = sorted(facts["sections"], key=lambda r: -dec(r["revenue"]))
    bands, gaps = make_bands(facts, s, full)
    with_gap = [(label, v) for label, v in gaps if v is not None]
    largest = max(with_gap, key=lambda x: abs(x[1])) if with_gap else None
    price_text = (
        f"{largest[0]}的销量占比减毛利贡献为 {points(largest[1])}，绝对差最大。"
        if largest and largest[1]
        else "可比价格带的销量占比与毛利额占比一致。"
        if largest
        else "销量和毛利缺少可比的共同范围，暂不判价格带错配。"
    )
    if not sales:
        raise ValueError("缺少可用的结构营业额")
    top = sales[0]
    conc = (
        f"前 {min(10, len(sales))} 道贡献营业额 {pct(shares[2])}，首位「{top['label']}」为 {share(top['revenue'], rev)}。"
    )
    structure = (
        f"{len(classified)} 道参评，按营业额占比呈{form}，头、腰、尾依次为"
        f" {pct(levels[0][2])}、{pct(levels[1][2])}、{pct(levels[2][2])}。"
        if classified
        else "双维 ABC 阈值或可比成本不足，不推断结构形态。"
    )
    tail_text = (
        f"尾部 {len(segments[2][1])} 道，占参评道数 {tail}，贡献营业额 {pct(levels[2][2])}。"
        if classified
        else "本期没有足够证据划分 CC 尾部。"
    )
    section_text = (
        f"「{sections[0]['name']}」营业额居首，为 {share(sections[0]['revenue'], rev)}，"
        f"毛利贡献为 {share(sections[0].get('profit'), gp)}。"
        if sections
        else "板块分类缺失，无法比较。"
    )
    ranking_text = (
        f"三榜前十共同出现 {len(overlaps)} 道，包含" + "、".join(str(by_id[x]["label"]) for x in sorted(overlaps)) + "。"
        if overlaps
        else "三榜前十没有共同菜品，须分别检查点单、定价和成本。"
        if profit
        else "毛利榜缺少成本可核的菜品，不能判断三榜重合度。"
    )
    coverage = (
        f"结构营业额 {amount(rev)}，可核算营业额 {amount(s['coveredRevenue'])}，"
        f"收入覆盖率 {pct(s['coverage'])}。{basis}，对应成本 {amount(s.get('cost'))}、毛利额 {amount(gp)}。"
    )
    theory = s.get("theoreticalMargin")
    actual = s.get("margin")
    signal = (
        f"毛利率 {pct(actual)}，理论毛利率 {pct(theory)}，相差 {points(delta(actual, theory))}。"
        if theory is not None and full
        else f"毛利率 {pct(actual)}。缺少同范围不加权基准，不判实理差。"
    )
    pages = []
    rating = '<div class="diagnosis-rating"><h2>评级说明 · 评级待核</h2>'
    rating += p("本次没有经确认的评级标准，以下四项用于定位复核问题，不给出健康等级。")
    rating += p(coverage)
    rating += p(
        f"有效单点销量 {num(s['units'])} 份，销量加权均价 {amount(ratio(rev, s['units']))}。"
        + (
            f"头单收入 {amount(s.get('orderIncome'))}，按 {count(s.get('people'))} 人计算人均。"
            if s.get("people") and s.get("orderIncome") is not None
            else "缺头单收入或人数，不计算人均。"
        )
    )
    rating += (
        view(
            "评级组成项",
            "组成项|本期值（指标事实）|健康方向",
            [
                ["核心产品集中度", conc, "参考线待核，观察单品依赖"],
                ["核心盈利质量", f"头部毛利贡献减营业额占比为 {points(head_gap)}", "比较同范围两种贡献"],
                ["销售结构兑现", signal, "排查销量集中与单品毛利差"],
                ["尾部产品负担", tail_text, "结合在售期、功能和工时核对"],
            ],
            [],
        )
        + "</div>"
    )
    cards = [
        ("营业额主要来自哪里", conc + structure),
        ("价格贡献与尾部占位", tail_text + price_text),
        ("哪个板块承担主要销售", section_text),
    ]
    body = (
        '<div class="diagnosis-grid">'
        + "".join(f"<article><b>0{i}</b><strong>{e(h)}</strong>{p(v)}</article>" for i, (h, v) in enumerate(cards, 1))
        + "</div>"
    )
    overview=kpis([
        ("结构营业额",amount(rev),"入选单点菜品"),
        ("可核算毛利额",amount(gp),"有成本的销售子集"),
        ("加权毛利率",pct(actual),"分母为成本可核营业额"),
        ("有效桌数",count(s.get("orders")),"同一桌只计一次"),
    ])
    pages.append(section(1, "核心结论", overview + body + rating))
    avg_dishes = s.get("avgDishes")
    if avg_dishes is None and s["orders"] and all(r.get("orders") is not None for r in products):
        avg_dishes = total(products, "orders") / dec(s["orders"])
    pages.append(
        section(
            2,
            "关键指标总览",
            kpis(
                [
                    ("有效堂食订单", count(s["orders"]), "桌 · 订单去重"),
                    ("菜品营业额", amount(rev), "结构营业额"),
                    ("人均消费", amount(s["perPerson"]), f"{count(s['people'])} 人 · 订单口径"),
                    ("桌均点菜道数", num(avg_dishes), "按桌去重菜品"),
                    ("综合毛利率", pct(actual), basis),
                    ("有效菜品数", count(s["skuCount"]), "按规格区分"),
                ]
            ),
            intro=coverage,
        )
    )
    body = sub("结构形态判定", p(structure) + charts.tiers(levels))
    layer_rows = []
    for i, (label, n, rp, pp) in enumerate(levels):
        group = segments[i][1]
        layer_rows.append(
            [
                label,
                count(n),
                pct(ratio(n, len(classified))),
                share(total(group, "revenue"), group_rev) if classified else "未分档",
                share(total(group, "profit"), group_gp) if classified else "未分档",
                ("AA", "除 AA 与 CC 外", "CC")[i] if classified else "待核",
            ]
        )
    body += view("参评菜品头腰尾", "层级|道数|道数占比|营业额占比|毛利额占比|判定", layer_rows, [1, 2, 3, 4])
    body += explain(tail_text + "先查在售天数与替代关系，再讨论去留。")
    body += sub(
        "营业额集中度",
        charts.concentration(shares, len(products))
        + explain(conc + "参考线待核。先核主销菜缺货风险，再跟踪前三道营业额占比。"),
    )
    body += sub(
        "ABC 九宫格", p("首字母为营业额档，次字母为毛利额档。两轴分别计算，按未舍入数据判档。") + charts.grid(cells)
    )
    methods = []
    for k, label in (("revenue", "营业额"), ("profit", "毛利额")):
        ax = abc.get(k) or {}
        methods.append(
            f"{label}维 A 线 {pct(ax.get('a'))}、B 线 {pct(ax.get('b'))}，"
            f"阈值样本 {count(ax.get('n'))} 道，另有 {len(ax.get('super', []))} 道超级单品。"
        )
    body += details(
        "核对两条分档线与参评范围",
        p("".join(methods))
        + p(
            f"参评范围营业额 {amount(group_rev) if classified else '待核'}，毛利额 {amount(group_gp) if classified else '待核'}。"
            "各维分别排除原占比至少 10% 的单品求线，再让它们回归。A 线按最接近半额的累计均值求得。"
        ),
    )
    body += explain(structure + "比较不同期间前，先核对参与分档的菜品范围。")
    body += sub(
        "三榜 TOP10",
        p(ranking_text)
        + p("毛利榜只比较正价、正销量且全部成本可核的产品，贡献分母为 " + amount(profit_base if profit else None) + "。"),
    )
    for label, ranked, key, den in [
        ("营业额", sales, "revenue", rev),
        ("毛利额", profit, "profit", profit_base),
        ("销量", qty, "qty", s["units"]),
    ]:
        data = []
        for i in range(10):
            if i >= len(ranked):
                data.append([i + 1, "无更多数据" if ranked else "未覆盖", "—", "—", "—", "—"])
                continue
            r = ranked[i]
            v = f"{num(r[key])} 份 · {pct(ratio(r[key], den))}" if key == "qty" else share(r[key], den)
            data.append(
                [i + 1, r["label"], amount(r.get("price")), v, pct(r.get("margin")), r.get("section") or "待确认"]
            )
        body += view(
            label + "榜 · " + (basis if key == "profit" else "全部入选菜品"),
            f"名次|{label}榜|售价|{label}占比|毛利率|板块",
            data,
            [0, 2, 3, 4],
        )
    body += explain(ranking_text + "为三榜交集核对备货，分榜看销量与毛利贡献。")
    pages.append(section(3, "产品结构", body, intro=f"{basis}。分层图、九宫格用参评范围，排行榜按各自可用范围。"))
    types = {t["name"]: t for t in facts["tables"]}
    groups = [types.get(key, {}) for key in TYPES]
    visible = [t for t in groups if t.get("orders")]
    top_table = max(visible, key=lambda t: t["orders"]) if visible else None
    group_text = (
        f"{top_table['name']}桌共 {count(top_table['orders'])} 桌，占有效桌数 "
        f"{pct(ratio(top_table['orders'], s['orders']))}，人均 {amount(top_table.get('perPerson'))}。"
        if top_table
        else "没有可分桌型的订单，不能根据销量推算人数。"
    )
    body = sub(
        "分桌型人均消费",
        view(
            "消费与点菜规模",
            "桌型|桌数|桌数占比|桌均道数|人均消费",
            [
                [
                    name,
                    count(t.get("orders")),
                    pct(ratio(t.get("orders"), s["orders"])),
                    num(t.get("avgDishes")) if t.get("orders") else "—",
                    amount(t.get("perPerson")) if t.get("orders") else "—",
                ]
                for name, t in zip(TYPES, groups)
            ],
            [1, 2, 3, 4],
        )
        + explain(group_text + "同桌型跨期跟踪，不能把大桌多点菜当作效率优势。"),
    )
    matrices = [{r["name"]: r for r in t.get("sections", [])} for t in groups]
    all_sections = list(dict.fromkeys([r["name"] for r in sections] + [n for m in matrices for n in m]))
    for key, title, header in (("avgDishes", "桌均点菜道数", "桌均道数"), ("penetration", "板块点击率", "点击率")):
        matrix = []
        for name in all_sections:
            values = []
            for t, m in zip(groups, matrices):
                value = m.get(name, {}).get(key) if t.get("orders") else None
                values.append((pct if key == "penetration" else num)(value))
            matrix.append([name, *values])
        body += sub(
            title,
            p(
                "桌均道数反映同桌点了几道不同菜。"
                if key == "avgDishes"
                else "点击率反映点过该板块的桌数占比。同一桌同板块只算一次。"
            )
            + view(
                title,
                header + " · 板块 × 桌型|" + "|".join(TYPES),
                matrix or [["缺板块映射", "—", "—", "—", "—"]],
                [1, 2, 3, 4],
            ),
        )
    clicks = [
        (dec(r["penetration"]), name, r["name"])
        for t, name in zip(groups, TYPES)
        if t.get("orders")
        for r in t.get("sections", [])
        if r.get("penetration") is not None
    ]
    click_text = (
        "点击率最高的组合是" + max(clicks)[1] + "桌的「" + max(clicks)[2] + "」，" + pct(max(clicks)[0]) + "。"
        if clicks
        else "未取得按桌去重的板块点击率。"
    )
    body += explain(click_text + "核对同桌型的点单明细后再调整推荐次序。")
    ranks = [rank(t.get("products", []), "penetration") if t.get("orders") else [] for t in groups]
    rows = []
    for i in range(20):
        row = [i + 1]
        for t, items in zip(groups, ranks):
            if len(items) > i:
                row += [items[i]["label"], pct(items[i]["penetration"])]
            else:
                row += ["无更多数据" if t.get("orders") else "未覆盖", "—"]
        rows.append(row)
    body += sub(
        "分桌型单品点击率 TOP20",
        view("按各桌型内点单桌数排序", "排名|" + "|".join(name + "|点击率" for name in TYPES), rows, [0, 2, 4, 6, 8]),
    )
    body += p(
        "每列分母为该桌型有效订单。"
        + "、".join(f"{key}桌 {count(t.get('orders'))} 桌" for key, t in zip(TYPES, groups))
        + "。恰好八人桌属于七人以上，不重复相加。"
    )
    pairs = sorted(facts["pairs"], key=lambda r: -r["orders"])

    def pair_text(r):
        a, b = by_id[r["a"]]["label"], by_id[r["b"]]["label"]
        return (
            f"「{a}」与「{b}」共现 {r['orders']} 桌，占全部有效桌数 {pct(r['rate'])}。"
            f"点前者的桌中有 {pct(r['aToB'])} 也点了后者，反向为 {pct(r['bToA'])}。"
        )

    co = pair_text(pairs[0]) if pairs else "没有可核对的同桌共现记录，不能用单品点击率相乘代替。"
    body += p("同桌共现分析 · " + co)
    if len(pairs) > 1:
        body += details("查看其余高频搭配（最多九组）", "".join(p(pair_text(r)) for r in pairs[1:10]))
    body += explain(
        "共现只说明点菜组合。"
        + ("先在相同桌型试行一组搭配推荐，观察共现桌占比和桌均消费。" if pairs else "保留完整单号和明细后复查。")
    )
    pages.append(section(4, "点菜结构", body, intro="一桌点多份同一道菜，点击率只计一次。未覆盖的桌型不填零。"))
    body = sub(
        "每 10 元价格带的四种分布",
        view(
            "左开右闭，10 元整计入第一档",
            "价格带|道数占比|销量占比|营业额占比|毛利额占比|带毛利率",
            bands or [["缺售价范围", "—", "—", "—", "—", "—"]],
            [1, 2, 3, 4, 5],
        ),
    )
    body += charts.mismatch(gaps) + p(
        "图 4 用同一成本覆盖范围内的销量占比减毛利额占比，红色向右，绿色向左。"
        "表中销量、营业额为全部入选项，毛利和毛利率只覆盖可核成本。"
    )
    body += explain(
        price_text
        + (
            "排查该带的定价、成本与规格组合，不能据差值直接提价。"
            if largest and largest[1]
            else "先核对各档销量、成本覆盖和规格组合。"
        )
    )
    by_food = defaultdict(list)
    for r in products:
        food = r.get("ingredient") or "待确认"
        by_food["【素】" if food in ("素", "【素】") else food].append(r)
    unknown = len(by_food.get("待确认", []))
    ingredients = []
    for food, items in sorted(by_food.items(), key=lambda x: -total(x[1], "revenue")):
        ingredients.append(
            [
                food,
                len(items),
                pct(ratio(len(items), len(products))),
                share(total(items, "revenue"), rev),
                pct(ratio(total(items, "qty"), s["units"])),
            ]
        )
    if "【素】" not in by_food:
        ingredients.append(
            [
                "【素】",
                "待核" if unknown else 0,
                *(["—"] * 3 if unknown else [pct(0), share(0, rev), pct(ratio(0, s["units"]))]),
            ]
        )
    body += sub(
        "主食材覆盖（含【素】）",
        view("按核实的主料分组", "主食材|道数|道数占比|营业额占比|销量占比", ingredients, [1, 2, 3, 4]),
    )
    body += explain(
        f"已核对主料 {len(products) - unknown} 道，另有 {unknown} 道待确认。"
        + (
            "请厨政补齐原料标记，不从菜名推断主料。"
            if unknown
            else "核对每类的营业额与销量占比，区分结构依赖和采购风险。"
        )
    )
    pages.append(section(5, "价格结构", body))
    rows = []
    for r in sections:
        ps = ratio(r.get("profit"), gp)
        rs = ratio(r["revenue"], rev)
        verdict = (
            "待核同范围成本"
            if not full or ps is None or rs is None
            else "毛利贡献较高"
            if ps > rs
            else "营业额贡献较高"
            if ps < rs
            else "贡献持平"
        )
        rows.append(
            [
                r["name"],
                r["skuCount"],
                pct(ratio(r["qty"], s["units"])),
                share(r["revenue"], rev),
                share(r.get("profit"), gp),
                pct(r.get("margin")),
                amount(ratio(r["revenue"], r["qty"])),
                verdict,
            ]
        )
    body = sub(
        "各板块营业额与毛利额贡献",
        p("板块菜均价按销量加权。只有全量可比时才对照两种贡献。")
        + view(
            "板块贡献对照",
            "板块|道数|销量占比|营业额占比|毛利额占比|毛利率|板块菜均价|判定",
            rows or [["板块缺失", "—", "—", "—", "—", "—", "—", "待归类"]],
            [1, 2, 3, 4, 5, 6],
        ),
    )
    body += explain(section_text + "先看板块内头部菜和成本覆盖，再讨论菜单位置。")
    pages.append(section(6, "板块结构", body))
    target = answers.get("threshold")
    if target is not None and (isinstance(target, bool) or not 0 <= dec(target) < 1):
        raise ValueError("目标毛利率须为 0 至 1 之间的小数")
    missing = [
        r
        for r in products
        if r.get("profit") is None or r.get("coveredRevenue") != r["revenue"] or r.get("coveredQty", r["qty"]) != r["qty"]
    ]
    negative = [r for r in products if r.get("profit") is not None and r["profit"] < 0]
    focus = missing or negative or [top]
    affected = total(missing, "revenue") - total(missing, "coveredRevenue")
    p0 = "核对成本版本和加工份数" if missing else "复核负毛利及损耗" if negative else "检查主销菜供货与规格一致性"
    target_note = "测试假设的目标毛利率" if answers.get("testAssumptions") is True else "本次确认的目标毛利率"
    actions = [
        [
            "P0",
            f"先对「{focus[0]['label']}」{p0}，由厨政与财务一起复核。",
            f"{target_note} {pct(target)}" if target is not None else "待确认，观察成本覆盖率和毛利率",
        ],
        ["P1", f"复看「{top['label']}」的桌型与同点菜品，按桌型记录推荐前后的差异。", "待确认，观察点击率和共现率"],
        [
            "P2",
            (f"逐菜复核 {largest[0]} 的单份贡献和份量。" if largest else "补齐分档所需的售价与成本。")
            + "保持规格一致再复盘。",
            "待确认，观察同范围销量和毛利贡献差",
        ],
    ]
    pages.append(
        section(
            7,
            "行动建议",
            view("建议按核对顺序推进", "优先级|动作|量化目标", actions, []),
            intro="以下是核对和试行建议，未获经营者确认的价格与去留均不执行。",
        )
    )
    body = note(
        f"成本异常 · 可核范围内负毛利 {len(negative)} 道。"
        + ("、".join(str(r["label"]) for r in negative[:6]) if negative else "缺成本部分不在此项判定。"),
        "warn",
    )
    body += note(
        f"成本缺失 · {len(missing)} 道有缺口，涉及未覆盖营业额 {amount(affected)}。"
        + "、".join(str(r["label"]) for r in missing[:6]),
        "warn",
    )
    body += note(f"待确认处理 · {unknown} 道主料待确认。评级参考线、实际耗用和经营动作须另核。", "warn")
    body += note(
        f"{facts['start']} 至 {facts['end']} · {facts['scope']} · 事实版本 {facts['version']}。"
        f"原始 {count(s['rawRows'])} 行，入选 {count(s['rows'])} 行。{coverage}"
        "单点售价乘销量为结构营业额。售价减单份成本再乘销量为结构毛利，不代表净利润。"
        "头腰尾按 AA、其余七格、CC 分组。价格带左开右闭，每档 10 元。四桌型点击率各用本组去重桌数，"
        "共现率用全部有效桌数。无基准时不评分。"
    )
    pages.append(section(8, "数据边界与提示", body))
    checks = [
        ("营业额集中度", conc),
        ("产品形态", structure),
        ("尾部负担", tail_text),
        ("主销菜点击", f"「{top['label']}」点击率 {pct(top.get('penetration'))}。" + click_text),
        ("三榜关系", ranking_text),
        ("价格贡献", price_text),
        ("板块分工", section_text),
        ("数据完整性", coverage),
    ]
    body = (
        '<ol class="diagnosis-questions">'
        + "".join(f"<li><strong>{e(k)}</strong>{e(v)}</li>" for k, v in checks)
        + "</ol>"
    )
    body += p(f"{facts['store']} · {facts['start']} 至 {facts['end']}")
    body += p(f"{facts['scope']} · 入选 {count(s['rows'])} 行 · 生成于 {date.today().isoformat()}")
    pages.append(section(9, "问题清单", body, intro="按八项事实回看本期结构。需要采取的动作见第七章。"))
    html = document(facts, "菜单盈利结构诊断报告", "产品 · 点菜 · 价格 · 板块", pages, status=basis + " · 评级待核")
    return html.replace("</head>", STYLE + "</head>", 1)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--facts", required=True)
    cli.add_argument("--output", required=True)
    cli.add_argument("--answers")
    args = cli.parse_args()
    try:
        facts, answers = load_inputs(args.facts, args.answers)
        write_report(args.output, build(facts, answers))
    except (KeyError, ValueError, TypeError, OSError, ArithmeticError) as error:
        cli.exit(2, f"无法生成菜单诊断，请核对事实和本次口径。{error}\n")


if __name__ == "__main__":
    main()
