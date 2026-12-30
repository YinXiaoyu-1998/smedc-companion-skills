#!/usr/bin/env python3
"""Render the nine-part menu diagnosis from one verified snapshot."""

import argparse
from report_ui import linked, detail_link
from collections import defaultdict
import re
from decimal import Decimal as D

import profit_charts as charts
from report_ui import document, e, kpis, load_inputs, note, num, pct, section, sub, table, write_report, unit_label, segment_actions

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
                linked(f"{b['name']} · {count(n)} 道","band:"+str(bands.index(b))) if b in bands else f"{b['name']} · {count(n)} 道",
                pct(ratio(n, s["skuCount"])),
                pct(basis),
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
    if (not products and s.get("skuCount")==0 and facts.get("_trace")
            and facts.get("rulesVersion")=="menu-facts.v3" and s.get("netIncome") is not None):
        # Keep the accounting trail, with no invented winners or ingredient mix.
        body = note("请店长从净收入进入调节明细，核对原始品项、规格和退赠记录，确认后再评估毛利和备货。")
        return document({**facts,"assessment":{}}, "菜单净收入核对",
                        "本期没有可用于正价结构排名的规格，先核对收入归属。",
                        [section(1,"本次核对",body)])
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
    margin_name = "配方模拟毛利率" if facts["mode"] == "simulation" else "可核毛利率"
    profit_name = "配方模拟毛利额" if facts["mode"] == "simulation" else "可核毛利额"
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
        else "先检查主力价位的销量和单价。"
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
        else "先核对销售集中度和主力规格。"
    )
    tail_text = (
        f"尾部 {len(segments[2][1])} 道，占参评道数 {tail}，贡献营业额 {pct(levels[2][2])}。"
        if classified
        else "优先复核低频产品的在售天数。"
    )
    section_text = (
        f"「{sections[0]['name']}」营业额居首，为 {share(sections[0]['revenue'], rev)}，"
        f"毛利贡献为 {share(sections[0].get('profit'), gp)}。"
        if sections
        else "先按菜品销售贡献安排备货。"
    )
    ranking_text = (
        f"三榜前十共同出现 {len(overlaps)} 道，包含" + "、".join(str(by_id[x]["label"]) for x in sorted(overlaps)) + "。"
        if overlaps
        else "三榜前十没有共同菜品，须分别检查点单、定价和成本。"
        if profit
        else "先从销售榜和点单量挑选备货重点。"
    )
    theory = s.get("theoreticalMargin")
    actual = s.get("margin")
    signal = (
        f"毛利率 {pct(actual)}，理论毛利率 {pct(theory)}，相差 {points(delta(actual, theory))}。"
        if theory is not None and full
        else f"{margin_name} {pct(actual)}。" if actual is not None else "先核畅销规格的配方成本。"
    )
    pages = []
    rating = '<div class="diagnosis-rating"><h2>本期经营重点</h2>'
    rating += (
        view(
            "经营检查表",
            "组成项|本期值（指标事实）|健康方向",
            [
                ["核心产品集中度", conc, "观察单品依赖"],
                ["核心盈利质量", f"头部毛利贡献减营业额占比为 {points(head_gap)}" if head_gap is not None else "先核对主销品的单份成本", "比较同范围两种贡献"],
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
        ("结构营业额",amount(rev),""),
        (profit_name,amount(gp),""),
        (margin_name,pct(actual),""),
        ("有效桌数",count(s.get("orders")),"桌"),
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
                    ("有效堂食订单", count(s["orders"]), "桌"),
                    ("菜品营业额", amount(rev), ""),
                    ("人均消费", amount(s["perPerson"]), f"{count(s['people'])} 人"),
                    ("桌均点菜道数", num(avg_dishes), "道"),
                    (margin_name, pct(actual), ""),
                    ("有效规格", count(s["skuCount"]), "个"),
                ]
            ),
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
        + explain("跟踪前三道营业额占比和缺货频次。"),
    )
    body += sub(
        "ABC 九宫格", charts.grid(cells)
    )
    methods = []
    for k, label in (("revenue", "营业额"), ("profit", "毛利额")):
        ax = abc.get(k) or {}
        methods.append(
            f"{label}维 A 线 {pct(ax.get('a'))}、B 线 {pct(ax.get('b'))}，"
            f"阈值样本 {count(ax.get('n'))} 道，另有 {len(ax.get('super', []))} 道超级单品。"
        )
    methods.extend([
        f"参评规格营业额 {amount(group_rev)}，毛利额 {amount(group_gp)}。营业额和毛利额各自剔除原占比至少 10% 的超级单品求线，再按原占比入档。",
        f"毛利榜贡献分母为 {amount(profit_base if profit else None)}。价格带每 10 元左开右闭，销量和毛利贡献差采用相同可核范围。",
        "共现按同一张有效结账单计一次。恰好八人桌已包括在七人以上组内。"
    ])
    body += sub("三榜 TOP10", p(ranking_text))
    for label, ranked, key, den in [
        ("营业额", sales, "revenue", rev),
        ("毛利额", profit, "profit", profit_base),
        ("销量", qty, "qty", s["units"]),
    ]:
        data = []
        for i in range(min(10,len(ranked))):
            r = ranked[i]
            v = f"{unit_label(r)} · {pct(ratio(r[key], den))}" if key == "qty" else share(r[key], den)
            data.append(
                [i+1, detail_link(r,r["label"]), amount(r.get("price")) + ("/"+r["unit"] if r.get("unit") else ""), detail_link(r,v,{"qty":"qty","profit":"earn","revenue":"amount"}[key]), detail_link(r,pct(r.get("margin")),"earn"), r.get("section") or "—"]
            )
        body += view(
            (profit_name if key=="profit" else label) + "榜",
            f"名次|{label}榜|售价|{label}占比|毛利率|板块",
            data or [["—"]*6],
            [0, 2, 3, 4],
        )
    body += explain("为三榜交集核对备货，分榜看销量与毛利贡献。")
    pages.append(section(3,"产品结构",body))
    types = {t["name"]: t for t in facts["tables"]}
    groups = [types.get(key, {}) for key in TYPES]
    visible = [t for t in groups if t.get("orders")]
    top_table = max(visible, key=lambda t: t["orders"]) if visible else None
    group_text = (
        f"{top_table['name']}桌共 {count(top_table['orders'])} 桌，占有效桌数 "
        f"{pct(ratio(top_table['orders'], s['orders']))}，人均 {amount(top_table.get('perPerson'))}。"
        if top_table
        else "前厅按桌型记录就餐人数与点餐组合。"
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
        + explain(group_text + "优先跟踪同桌型的跨期变化。"),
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
            view(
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
        else "按桌型记录用餐人数与点单板块。"
    )
    body += explain(click_text + "核对同桌型的点单明细后再调整推荐次序。")
    ranks = [rank(t.get("products", []), "penetration") if t.get("orders") else [] for t in groups]
    rows = []
    for i in range(max(1, min(20, max(map(len, ranks), default=0)))):
        row = [i + 1]
        for items in ranks:
            if len(items) > i:
                row += [items[i]["label"], pct(items[i]["penetration"])]
            else:
                row += ["—", "—"]
        rows.append(row)
    body += sub(
        "分桌型单品点击率 TOP20",
        view("按各桌型内点单桌数排序", "排名|" + "|".join(name + "|点击率" for name in TYPES), rows, [0, 2, 4, 6, 8]),
    )
    body += segment_actions(facts)
    pairs = sorted(facts["pairs"], key=lambda r: -r["orders"])

    def pair_text(r):
        a, b = by_id[r["a"]]["label"], by_id[r["b"]]["label"]
        return (
            f"「{a}」与「{b}」共现 {r['orders']} 桌，占全部有效桌数 {pct(r['rate'])}。"
            f"点前者的桌中有 {pct(r['aToB'])} 也点了后者，反向为 {pct(r['bToA'])}。"
        )

    if pairs:
        body += e(linked("按单品查看同桌搭配","pairs"))
    co = pair_text(pairs[0]) if pairs else "—"
    body += p("同桌共现分析 · " + co)
    if len(pairs) > 1:
        body += details("查看其余高频搭配（最多九组）", "".join(p(pair_text(r)) for r in pairs[1:10]))
    body += explain("在相同桌型试行一组搭配推荐，观察共现桌占比和桌均消费。" if pairs else "前厅收集逐桌菜品明细。")
    pages.append(section(4,"点菜结构",body))
    body = sub(
        "每 10 元价格带的四种分布",
        view(
            "价格带贡献比较",
            "价格带|道数占比|可核销量占比|营业额占比|毛利额占比|带毛利率",
            bands or [["缺售价范围", "—", "—", "—", "—", "—"]],
            [1, 2, 3, 4, 5],
        ),
    )
    for band in facts["bands"]:
        if band.get("qty"):
            methods.append(
                f"{band['name']}价格带 · 全量销量占比 {pct(ratio(band['qty'], s['units']))}，"
                f"有成本的销量占比 {pct(ratio(band.get('coveredQty'),s.get('coveredQty')))}，"
                f"毛利贡献 {pct(ratio(band.get('profit'),gp))}。"
            )
    body += charts.mismatch(gaps)
    body += explain(
        price_text
        + (
            "核对该带的定价、成本与规格组合。"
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
    body += explain("厨政优先核实高营业额菜品的主料与供应商。" if unknown else "对照每类的营业额与销量占比，排查采购集中风险。")
    pages.append(section(5, "价格结构", body))
    rows = []
    for r in sections:
        members = [x for x in products if x.get("section") == r["name"] and x.get("qty")]
        units = {x.get("unit") for x in members}
        unit = next(iter(units)) if len(units) == 1 else None
        section_price = amount(ratio(r["revenue"], r["qty"])) + "/" + unit if unit else "—"
        ps = ratio(r.get("profit"), gp)
        rs = ratio(r["revenue"], rev)
        verdict = (
            "—"
            if not full or ps is None or rs is None
            else "毛利贡献较高"
            if ps > rs
            else "营业额贡献较高"
            if ps < rs
            else "贡献持平"
        )
        rows.append(
            [
                linked(r["name"],"section:"+str(facts["sections"].index(r))),
                r["skuCount"],
                pct(ratio(r["qty"], s["units"])),
                share(r["revenue"], rev),
                share(r.get("profit"), gp),
                pct(r.get("margin")),
                section_price,
                verdict,
            ]
        )
    body = sub(
        "各板块营业额与毛利额贡献",
        p("优先复核高销售板块的毛利贡献。")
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
        if r["qty"]>0 and (r.get("profit") is None or r.get("coveredRevenue") != r["revenue"] or r.get("coveredQty", r["qty"]) != r["qty"])
    ]
    negative = [r for r in products if r.get("profit") is not None and r["profit"] < 0]
    focus = sorted(missing,key=lambda x:dec(x["coveredRevenue"])-dec(x["revenue"])) or negative or [top]
    affected = total(missing, "revenue") - total(missing, "coveredRevenue")
    p0 = "核对成本版本和加工份数" if missing else "复核负毛利及损耗" if negative else "检查主销菜供货与规格一致性"
    target_note="单品目标毛利率"
    gaps_by_section=sorted(((dec(x["revenue"])-dec(x["coveredRevenue"]),x["name"]) for x in sections if x.get("coveredRevenue") is not None),reverse=True)
    priority = f"先对「{focus[0]['label']}」{p0}，由厨政与财务一起复核。"
    if gaps_by_section and gaps_by_section[0][0]>0:
        name=gaps_by_section[0][1]
        priority=f"优先补齐「{name}」的成本卡，从{'、'.join([r['label'] for r in focus if r.get('section')==name][:3])}开始。"
    actions = [
        [
            "P0",
            priority,
            f"{target_note} {pct(target)}" if target is not None else "复核单位成本",
        ],
        ["P1", f"复看「{top['label']}」的桌型与同点菜品，按桌型记录推荐前后的差异。", "点击率和共现率"],
        [
            "P2",
            (f"逐菜复核 {largest[0]} 的单份贡献和份量。" if largest else "补齐分档所需的售价与成本。")
            + "保持规格一致再复盘。",
            "同范围销量和毛利贡献差",
        ],
    ]
    pages.append(
        section(
            7,
            "行动建议",
            view("行动清单", "优先级|动作|跟踪指标", actions, []),
        )
    )
    methods.append(f"成本异常 {len(negative)} 道，缺成本 {len(missing)} 道，涉及未覆盖营业额 {amount(affected)}。主料待核 {unknown} 道。")
    if gp is None:
        methods.append("成本未覆盖")
    body = note(priority)
    if negative:
        body += sub("负毛利产品",p("、".join(r["label"] for r in negative[:6])+"。先核出品规格和加工份数，再核价。"))
    if missing:
        body += sub("优先补卡",p("、".join(r["label"] for r in focus[:6])))
    pages.append(section(8,"成本复核与备货",body))
    checks = [
        ("营业额集中度", conc),
        ("产品形态", structure),
        ("尾部负担", tail_text),
        ("主销菜点击", f"「{top['label']}」点击率 {pct(top.get('penetration'))}。" + click_text),
        ("三榜关系", ranking_text),
        ("价格贡献", price_text),
        ("板块分工", section_text),
        ("优先动作", priority),
    ]
    body = (
        '<ol class="diagnosis-questions">'
        + "".join(f"<li><strong>{e(k)}</strong>{e(v)}</li>" for k, v in checks)
        + "</ol>"
    )
    pages.append(section(9,"问题清单",body))
    facts["_decision"]=dict(title="盈利诊断与成本复核", groups=[["成本待核",[x["id"] for x in missing]],["负毛利",[x["id"] for x in negative]]])
    html = document(facts,"菜单盈利结构诊断报告",f"「{top['label']}」贡献营业额 {amount(top['revenue'])}，占 {pct(shares[0])}。",pages,notes=methods)
    return html.replace("</head>", STYLE + "</head>", 1)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--facts", required=True)
    cli.add_argument("--output", required=True)
    cli.add_argument("--answers")
    cli.add_argument("--archive-control", action="store_true", help="仅本次已授权的离线旧档模拟")
    args = cli.parse_args()
    try:
        facts, answers = load_inputs(args.facts, args.answers,args.archive_control)
        write_report(args.output, build(facts, answers))
    except (KeyError, ValueError, TypeError, OSError, ArithmeticError) as error:
        cli.exit(2, f"无法生成菜单诊断，请核对事实和本次口径。{error}\n")


if __name__ == "__main__":
    main()
