"""Render one store's nine-section lineup comparison as a self-contained document."""

from __future__ import annotations

import argparse
from report_ui import linked, detail_link
from collections import Counter
from decimal import Decimal, InvalidOperation

from lineup import amount, div, plan
from report_ui import (
    unit_price,
    bars,
    document,
    e,
    kpis,
    load_inputs,
    money,
    note,
    num,
    pct,
    section,
    sub,
    table,
    unit_label,
    write_report,
)

CHAPTERS = (
    "现有组合与点单画像",
    "现状检验与联动拆解",
    "新组合与达标池",
    "备选帅与配将",
    "结构变化与复核",
    "分桌型点菜模拟",
    "一帅九将产品选择理由与独特卖点",
    "周、月、季营业额预估",
    "岗位看板",
)
QUADRANTS = ("帅和将都点", "只点将", "只点帅", "都没点")
SCORE = (
    ("受众", ("受众广", "消费习惯深", "价格亲民")),
    ("体验", ("耐吃度", "美味持久度", "五觉体验")),
    ("发展", ("出品稳定与难度", "食材供应", "价格空间")),
)
STYLE = """
.eval{counter-reset:score;border:1px solid var(--line);border-radius:10px;padding:14px;min-width:0;margin:14px 0}
.eval legend{color:var(--teal);font-weight:650;padding:0 6px}.eval label{display:flex;align-items:center;gap:7px;padding:6px 0;cursor:pointer;font-size:14px}
.eval input{width:18px;height:18px;accent-color:var(--teal)}.eval input:checked{counter-increment:score}
.eval output{display:block;color:var(--teal);font-weight:700;border-top:1px solid var(--line);padding-top:10px;margin-top:8px}
.eval output:after{content:counter(score) ' / 9 分'}.columns{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(100%,190px),1fr))}
.columns article{min-width:0;border-left:3px solid var(--line);padding-left:14px}.columns p{font-size:14px}
.columns h3{margin:5px 0 10px}.columns article strong{display:block;color:var(--teal)}.columns article p+p{margin-top:12px}
@media print{.eval,.columns article{break-inside:avoid}}
"""


def role(index):
    return f"将 {index}" if index else "帅"


def score_card(label):
    pieces = ['<fieldset class="eval"><legend>' + e(label) + ' · 人工评分</legend><div class="columns">']
    for category, items in SCORE:
        pieces.append("<div><strong>" + category + "</strong>")
        for task in items:
            pieces.append('<label><input autocomplete="off" type="checkbox">' + task + "</label>")
        pieces.append("</div>")
    pieces.append("</div><output>已核实得分　</output></fieldset>")
    return "".join(pieces)


def verdict(r, floor):
    if r["score"] is None:
        return "待核"
    if r["score"] == 2:
        return "达标"
    targets = []
    if not r["checks"][0]:
        targets.append("点击率须超过 10%")
    if not r["checks"][1]:
        targets.append("毛利率须超过 " + pct(floor))
    return "未达标，" + "，".join(targets)


def compare_checks(summary, s):
    margin = amount(s.get("margin")) if amount(s.get("coverage")) == 1 else None
    return [
        ("毛利额占比高于营业额占比", summary.get("profitShare"), summary.get("share"), True),
        ("营业额占比超过一半", summary.get("share"), Decimal(".5"), True),
        ("毛利额占比超过一半", summary.get("profitShare"), Decimal(".5"), True),
        ("帅将综合毛利率不低于整体", summary.get("margin"), margin, False),
    ]


def assess(value, limit, strict):
    if value is None or limit is None:
        return "待核"
    passed = value > limit if strict else value >= limit
    return ("达标" if passed else "未达标") + " · 差 " + num((value - limit) * 100) + " 个百分点"


def checks_table(checks):
    return table(
        ["检验项", "实测", "参照", "判定与差额"],
        [
            [label, pct(value), pct(limit), assess(value, limit, strict)]
            for label, value, limit, strict in checks
        ],
        numeric=(1, 2),
    )


def customer_checks(team, menu, target, average):
    bands = Counter(r["band"] for r in team["team"])
    ingredients = Counter(r["ingredient"] for r in team["team"])
    price_ok = None not in bands
    food_ok = None not in ingredients
    volume = Counter()
    for r in menu.values():
        if r["band"]:
            volume[r["band"]] += r["qty"]
    leaders = [b for b, q in volume.items() if q == max(volume.values())]
    high = (
        div(sum(r["price"] > target for r in team["team"]), len(team["team"]))
        if price_ok and target
        else None
    )

    def check(title, actual, rule, ok):
        return [title, actual, rule, "待核" if ok is None else "达标" if ok else "未达标"]

    return table(
        ["检验项", "实测", "判定标准", "结果"],
        [
            check(
                "销量加权均价",
                money(team["price"]),
                f"至少 {money(average)} 元" if average else "整体均价待核",
                team["price"] >= average if average and team["price"] else None,
            ),
            check(
                "同价带最多道数",
                max(bands.values()) if price_ok else None,
                "至多 2 道",
                max(bands.values()) <= 2 if price_ok else None,
            ),
            check(
                "超过目标人均的比例",
                pct(high),
                "至多 30%",
                high <= Decimal(".3") if high is not None else None,
            ),
            check(
                "高销量价格带",
                f"覆盖 {sum(b in bands for b in leaders)} / {len(leaders)} 档"
                if price_ok and leaders
                else None,
                "销量首位均覆盖",
                all(b in bands for b in leaders) if price_ok and leaders else None,
            ),
            check(
                "同类主料最多道数",
                max(ingredients.values()) if food_ok else None,
                "至多 2 道",
                max(ingredients.values()) <= 2 if food_ok else None,
            ),
            check(
                "主食材类别数",
                len(ingredients) if food_ok else None,
                "至少 5 类",
                len(ingredients) >= 5 if food_ok else None,
            ),
        ],
    )


def sell_lines(answers, mapping):
    lines, kinds = {}, Counter()
    supplied = answers.get("selling", {})
    if not isinstance(supplied, dict):
        raise ValueError("卖点需要使用菜品 ID")
    for raw, evidence in supplied.items():
        if raw not in mapping or not isinstance(evidence, dict):
            raise ValueError("卖点对应的规格未核实")
        line, kind, source = (evidence.get(k) for k in ("line", "type", "source"))
        if (
            kind not in ("原料", "工艺", "份量", "场景", "故事", "视觉", "限定")
            or not isinstance(line, str)
            or not line.strip()
            or len(line) > 20
            or not isinstance(source, str)
            or not source.strip()
            or any(word in line for word in ("毛利", "点击率", "销售额", "营业额", "利润", "成本"))
        ):
            raise ValueError("顾客卖点须有来源和类别，不超过 20 字且不含经营指标")
        kinds[kind] += 1
        if kinds[kind] > 2 or mapping[raw] in lines:
            raise ValueError("每道菜最多一条卖点，同类卖点最多两道")
        lines[mapping[raw]] = line
    return lines


def board():
    routines = [
        (
            "每日 · 到店执行",
            [
                ("前厅主管", "同时点帅和将的桌数低于一半，查菜单陈列和点单顺序。"),
                ("厨师长", "日销未达到目标时，先核对缺货与出餐记录。"),
                ("档口负责人", "出现退菜或分量投诉，逐单复查规格和出品。"),
            ],
        ),
        (
            "每周 · 动销复盘",
            [
                ("运营负责人", "联动率低于 50%，按四象限定位未点原因。"),
                ("店长", "将的点击率不超过 10%，先查曝光和可售时段。"),
                ("厨师长", "单份毛利率未超过确认线，核实领料和加工份数。"),
            ],
        ),
        (
            "每月 · 结构复核",
            [
                ("经营者", "毛利额占比未高于营业额占比，比较候补组合。"),
                ("产品负责人", "主料覆盖低于五类，优先核实有差异的替补。"),
                ("采购与财务", "成本覆盖未到 100%，分规格复核有效版本。"),
            ],
        ),
    ]
    return (
        '<div class="columns">'
        + "".join(
            "<article><h3>"
            + title
            + "</h3>"
            + "".join("<p><strong>" + who + "</strong>" + what + "</p>" for who, what in items)
            + "</article>"
            for title, items in routines
        )
        + "</div>"
    )


def render(facts, answers):
    r = plan(facts, answers)
    menu, actual, best = r["menu"], r["actual"], r["best"]
    for idx,product in enumerate(menu.values()):
        product["_group"]=idx
    def group_value(product,value):
        return linked(value,"group:"+str(product["_group"]))
    current, floor, options = r["current"], r["floor"], r["options"]
    s = facts["summary"]
    sales = amount(s["revenue"])
    units = {p.get("unit") for p in facts["products"] if p.get("qty")}
    avg = div(sales, amount(s["units"])) if len(units)==1 else None
    unit = next(iter(units)) if len(units)==1 else None
    margin_name = "配方模拟毛利率" if facts["mode"] == "simulation" else "可核毛利率"
    gp = amount(s.get("profit")) if amount(s.get("coverage")) == 1 else None
    floor_text = pct(floor) if floor is not None else "待确认"
    labels = sell_lines(answers, r["mapping"])
    team = best["team"] if best else []
    seats = r["slots"] + 1
    missing = []
    if floor is None:
        missing.append("单品理论毛利率线")
    if r["growth"] is None:
        missing.append("下月增幅或明确持平")
    if "champion" not in answers:
        missing.append("现任帅或明确没有帅")
    if current and actual is None:
        missing.append("现有将名单")
    if not menu:
        missing.append("可核对的产品身份")
    if not r["hasEight"]:
        missing.append("恰好八人桌样本")
    if not facts.get("baskets"):
        missing.append("逐单点菜证据")
    pages = []

    def page(body, intro=""):
        pages.append(section(len(pages) + 1, CHAPTERS[len(pages)], body, intro=intro))

    now = ("现任帅 · " + current[0]["label"]) if current else ("门店尚无现帅" if "champion" in answers else "本期产品结构")
    cards = [
        ("有效桌数", num(s.get("orders"), 0), "桌"),
        ("认知产品", len(menu), f"{len(facts['products'])} 个规格"),
        ("结构营业额", money(sales), "元"),
        ("点单最高",pct(max((p["click"] for p in menu.values() if p["click"] is not None),default=None)),"点击率"),
        (margin_name, pct(s.get("margin")), ""),
        ("单品达标线", floor_text, ""),
    ]
    body = kpis(cards)
    if current:
        body += table(
            [
                "角色",
                "菜名",
                "单价",
                "所属板块",
                "主食材",
                "点击率",
                "毛利率",
                "营业额",
                "营业额占比",
                "毛利额占比",
            ],
            [
                [
                    role(i),
                    group_value(p,p["label"]),
                    unit_price(p),
                    p["section"],
                    p["ingredient"],
                    group_value(p,pct(p["click"])),
                    group_value(p,pct(p["margin"])),
                    money(p["revenue"]),
                    pct(div(p["revenue"], sales)),
                    pct(div(p["gp"], gp)),
                ]
                for i, p in enumerate(current)
            ],
            numeric=(2, 5, 6, 7, 8, 9),
        )
    ranked = sorted([p for p in menu.values() if p["click"] is not None], key=lambda p: -p["click"])
    if ranked:
        body += bars(
            "点单覆盖最高的产品 · 至多八道",
            [(p["label"], p["click"] * 100) for p in ranked[:8]],
            unit="%",
        )
    if menu:
        body += (
            "<details><summary>展开全部产品与规格</summary>"
            + table(
                ["认知产品", "原规格", "单价", "销量", "营业额", "产品点单桌数"],
                [
                    [
                        group_value(p,p["label"]),
                        detail_link(m,m["label"]),
                        unit_price(m),
                        detail_link(m,unit_label(m),"qty"),
                        money(m["revenue"]),
                        num(p["orders"], 0),
                    ]
                    for p in menu.values()
                    for m in p["members"]
                ],
                numeric=(2, 3, 4, 5),
            )
            + "</details>"
        )
    page(body, now)

    body = ""
    if current:
        head = current[0]
        body += sub(
            "帅的四项检验",
            checks_table(
                [
                    ("营业额占比", div(head["revenue"], sales), Decimal(".15"), False),
                    ("毛利额占比", div(head["gp"], gp), Decimal(".15"), False),
                    (
                        "毛利率不低于整体",
                        head["margin"],
                        amount(s.get("margin")) if gp is not None else None,
                        False,
                    ),
                    ("点击率", head["click"], Decimal(".5"), False),
                ]
            ),
        )
    if actual:
        body += sub("企业视角", checks_table(compare_checks(actual, s)))
        body += sub("顾客视角与主食材", customer_checks(actual, menu, r["target"], avg))
        if actual["quadrants"]:
            body += bars(
                "联动四象限 · 占全部有效桌",
                [(k, div(v, s["orders"]) * 100) for k, v in zip(QUADRANTS, actual["quadrants"])],
                unit="%",
            )
            body += note(
                f"内部联动率 {pct(actual['link'])}。"
                + (
                    "达到 50% 参考线。"
                    if actual["link"] >= Decimal(".5")
                    else "低于 50%，先核实只点帅和只点将的桌次。"
                )
            )
    if not body:
        body = note("先比较本店点单表现，再挑选带动搭配的产品。")
    page(body)

    headline = f"建议以「{team[0]['label']}」为帅，配 {len(team)-1} 道将。" if team else "先从高点击产品里挑选主推菜。"
    if answers.get("heroPick") is not None:
        headline = f"围绕指定帅「{team[0]['label']}」搭配 {len(team)-1} 道将。"
    if floor is not None:
        headline += f"双项达标 {len(r['pool'])} 道，单项补位 {len(r['reserve'])} 道。"
    body = ""
    if len(team)<seats and team:
        body += note(f"保留 {seats-len(team)} 个空位，优先试菜和复评。")
    if team:
        body += table(
            [
                "角色",
                "菜名",
                "主食材",
                "所属板块",
                "单价",
                "营业额占比",
                "点击率",
                "毛利率",
                "综合判定 · 点击率 + 毛利率",
                "入选方式",
            ],
            [
                [
                    role(i),
                    group_value(p,p["label"]),
                    p["ingredient"],
                    p["section"],
                    unit_price(p),
                    pct(div(p["revenue"], sales)),
                    group_value(p,pct(p["click"])),
                    group_value(p,pct(p["margin"])),
                    verdict(p, floor),
                    best["reasons"][p["id"]],
                ]
                for i, p in enumerate(team)
            ],
            numeric=(4, 5, 6, 7),
        )
        if any(len(p["members"]) > 1 for p in team):
            body += table(
                ["产品", "规格", "单价", "销量", "营业额"],
                [
                    [p["label"], m["label"], unit_price(m), unit_label(m), money(m["revenue"])]
                    for p in team
                    for m in p["members"]
                ],
                numeric=(2, 3, 4),
            )
    if r["pool"]:
        body += (
            "<details><summary>核对达标池</summary>"
            + table(
                ["菜名", "点击率", "毛利率", "点单桌数"],
                [[p["label"], pct(p["click"]), pct(p["margin"]), p["orders"]] for p in r["pool"]],
                numeric=(1, 2, 3),
            )
            + "</details>"
        )
    reserves = [p for p in r["reserve"] if p not in team][:4]
    if reserves:
        body += sub(
            "备选将 · 替补清单",
            table(
                ["菜名", "现状缺口", "点击率", "毛利率"],
                [[p["label"], verdict(p, floor), pct(p["click"]), pct(p["margin"])] for p in reserves],
                numeric=(2, 3),
            ),
        )
        body += note("只有在位将缺货、退出或主料重复时才评估替补。换入前重新检查五类空缺和同类上限。")
    manual = [
        ("价格结构", "同板块同价能否区分"),
        ("场景功能", "覆盖哪些就餐场景"),
        ("食材结构", "主料是否重复"),
        ("口味结构", "主味与调剂是否平衡"),
        ("菜品品质", "出品能否稳定"),
        ("规格分量", "各桌型份量是否合适"),
        ("出餐速度", "高峰能否按时出品"),
    ]
    body += sub(
        "将的人工判断七项",
        '<div class="columns">'
        + "".join(
            f"<article><strong>G{i}　{k}</strong><p>{q}？</p></article>"
            for i, (k, q) in enumerate(manual, 1)
        )
        + "</div>",
    )
    page(
        body,
        (
            f"本案 {best['passed']} 道同时达标，其余为定位保留或补位候选。"
            if best
            else "先核对下列七项，再确定主推搭配。"
        ),
    )

    if options:
        body = table(
            ["备选帅", "比较依据", "配套将", "达标数", "组合毛利率", "营业额占比", "联动率", "相对主案"],
            [
                [
                    o["team"][0]["label"],
                    o["reasons"][o["team"][0]["id"]],
                    "、".join(p["label"] for p in o["team"][1:]) or "无",
                    f"{o['passed']} / {len(o['team'])}",
                    linked(pct(o["margin"]),f"team:{opt_index}"),
                    linked(pct(o["share"]),f"team:{opt_index}"),
                    linked(pct(o["link"]),f"team:{opt_index}"),
                    num((o["link"] - best["link"]) * 100) + " 个百分点"
                    if best and o["link"] is not None and best["link"] is not None
                    else "—",
                ]
                for opt_index,o in enumerate(options)
            ],
            numeric=(3, 4, 5, 6),
        )
        if any(o["link"] is not None for o in options):
            body += bars(
                "各方案联动率",
                [
                    (o["team"][0]["label"], o["link"] * 100 if o["link"] is not None else None)
                    for o in options
                ],
                unit="%",
            )
        for o in options:
            h = o["team"][0]
            body += sub(h["label"], note(f"点击率 {pct(h['click'])}，单品毛利率 {pct(h['margin'])}。{verdict(h,floor)}。"))
            body += score_card(h["label"])
    else:
        body = note("用点击率和毛利率筛选首批备选，再逐道安排试吃。")
    if best:
        decision = f"主案选「{team[0]['label']}」为帅，依据为{r['selectionReason']}。"
        if best["link"] is not None:
            decision += f"帅将同点 {best['quadrants'][0]} 桌，联动率 {pct(best['link'])}。"
            other = max((o for o in options if o is not best and o["link"] is not None), key=lambda x:x["link"],default=None)
            if other:
                swing = (other["link"]-best["link"])*100
                decision += (f"换成「{other['team'][0]['label']}」，历史联动率"
                             + (f"{'高' if swing>0 else '低'} {num(abs(swing))} 个百分点。" if swing else "持平。"))
        if team[0]["score"]!=2:
            decision += "优先搭配高贡献产品，跟踪组合毛利。"
    else:
        decision = "先围绕高点击产品核对出品和毛利，再确定帅位。"
    page(body,decision)

    if best:
        original = compare_checks(actual or {}, s)
        proposal = compare_checks(best, s)
        body = table(
            ["企业检验", "基线", "新组合", "新组合结果"],
            [
                [name, pct(original[i][1]), pct(value), assess(value, limit, strict)]
                for i, (name, value, limit, strict) in enumerate(proposal)
            ],
        )
        if best["quadrants"]:
            body += table(
                ["联动四象限", "基线桌数", "新组合桌数", "占全部有效桌"],
                [
                    [
                        q,
                        actual["quadrants"][i] if actual and actual["quadrants"] else "—",
                        n,
                        pct(div(n, s["orders"])),
                    ]
                    for i, (q, n) in enumerate(zip(QUADRANTS, best["quadrants"]))
                ],
                numeric=(1, 2, 3),
            )
        food = Counter(p["ingredient"] or "主料待核" for p in team)
        body += bars("新结构主食材分布", food.items(), unit=" 道", digits=0)
        body += sub("新组合的顾客检验", customer_checks(best, menu, r["target"], avg))
        if "主料待核" not in food and food["素"] < 2 and len(team) >= 5:
            body += note("全素选择空间不足，先核实可补位的素菜。", "warn")
        if any(x > 2 for k, x in food.items() if k != "主料待核"):
            body += note("候选不足时已放宽同类主料上限，需重新核实席位。", "warn")
    else:
        body = note("优先比较畅销品、主料重复度和价格梯度。")
    page(body)

    body = (
        table(
            ["人数", "桌数", "桌数占比", "点菜道数", "桌均销量", "桌均消费", "人均消费"],
            [
                [
                    t["name"],
                    t["tables"],
                    pct(t["share"]),
                    num(t["dishes"]),
                    num(t["qty"]),
                    money(t["avg"]),
                    money(t["per"]),
                ]
                for t in r["tables"]
            ],
            numeric=(1, 2, 3, 4, 5, 6),
        )
        if r["tables"]
        else note("按桌型收集点菜组合，分别设计双人和多人搭配。")
    )
    page(body)

    sales_rows = []
    for i, p in enumerate(team):
        rank = 1 + sum(other["click"] is not None and other["click"] > p["click"] for other in team) if p["click"] is not None else "—"
        reason = (
            best["reasons"][p["id"]]
            + f"。点击率 {pct(p['click'])}，组内第 {rank}，毛利率 {pct(p['margin'])}。"
            + verdict(p, floor)
        )
        if p["score"] != 2:
            reason += "。" + ("按定位保留，复核组合毛利。" if not i else "暂补空位，未过线前复评。")
        sales_rows.append(
            [
                role(i),
                p["label"],
                p["ingredient"],
                p["section"],
                reason,
                labels.get(p["id"], "—"),
            ]
        )
    body = (
        table(
            ["帅将角色", "菜名", "原材料", "所属板块", "选择理由（企业视角）", "独特卖点（顾客视角）"],
            sales_rows,
        )
        if sales_rows
        else note("围绕主料、工艺和就餐场景准备一线推荐语。")
    )
    page(body)

    if r["forecast"]:
        body = table(
            ["期间", "天数", "增幅", "门店日均", "门店累计", "帅将占比", "帅将日均", "帅将累计"],
            [
                [
                    linked(p["label"],"decision"),
                    p["length"],
                    pct(div(p["day"], sales / facts["days"]) - 1),
                    money(p["day"]),
                    money(p["day"] * p["length"]),
                    pct(p["share"]),
                    money(p["core"]),
                    money(p["core"] * p["length"]),
                ]
                for p in r["forecast"]
            ],
            numeric=(1, 2, 3, 4, 5, 6, 7),
        )
        body += sub(
            "月目标拆到每日",
            table(
                [
                    "菜名",
                    "日收入目标",
                    "日需销量",
                    "历史日均销量",
                    "所需点击率",
                    "点击率差（百分点）",
                    "复核动作",
                ],
                [
                    [
                        t["product"]["label"],
                        money(t["day_sales"]),
                        unit_label({**t, "unit":t["product"].get("unit")}, "need"),
                        unit_label({**t, "unit":t["product"].get("unit")}, "ability"),
                        pct(t["required"]),
                        num(t["gap"] * 100),
                        "复核目标与客流"
                        if t["ratio"] > Decimal("1.2") or t["required"] > 1
                        else "需提高点击率"
                        if t["ratio"] > 1
                        else "历史销量可覆盖",
                    ]
                    for t in r["targets"]
                ],
                numeric=(1, 2, 3, 4, 5),
            ),
        )
    else:
        body = note("以本期日均销量安排首轮备货，逐日记录缺货和退菜。")
    page(body)
    page(board(),"每日检查出品，每周复核点菜，月末再决定是否更换产品。")
    notes = [
        "认知产品合并同款规格，点单桌数取各规格订单的并集。联动率以全部有效桌为分母，统计同时点帅和至少一道将的桌数。",
        "达标池采用点击率超过 10% 且毛利率超过单品线。分桌型模拟按核心产品销售额和其余产品同单位均价计算。",
        "人工评分每项 1 分，保留在当前页面。",
    ]
    if missing:
        notes.append("本次未提供或未覆盖："+"、".join(missing)+"。")
    if r["forecast"]:
        notes.append(f"本期 {facts['days']} 天。月增幅 {pct(r['growth'])}，周按 7 天折算，季度按三个月复合。目标按单价乘点击率分配。")
    facts["_decision"]=dict(title="选帅与各案联动",note=r["selectionReason"] or "先核对候选与门槛",
        fields=[(item["product"]["label"]+" · 每日目标销售额",money(item["day_sales"])+" 元") for item in r["targets"]],
        products=[dict(label=p["label"],orders=p["orders"],members=[m["id"] for m in p["members"]]) for p in menu.values()],
        groups=[["达标池规格",[m["id"] for p in r["pool"] for m in p["members"]]]],
        teams=[dict(name=o["team"][0]["label"],why=o["reasons"][o["team"][0]["id"]],
                    hero=[m["id"] for m in o["team"][0]["members"]],rest=[m["id"] for p in o["team"][1:] for m in p["members"]],
                    both=o["quadrants"][0] if o["quadrants"] else None,link=o["link"],margin=o["margin"],share=o["share"])
               for o in options])
    html = document(facts, "一帅九将产品结构设计方案", headline, pages, notes=notes)
    return html.replace("</head>", f"<style>{STYLE}</style></head>", 1)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--facts", required=True)
    cli.add_argument("--answers")
    cli.add_argument("--output", required=True)
    cli.add_argument("--archive-control", action="store_true", help="仅本次已授权的离线旧档模拟")
    args = cli.parse_args()
    try:
        facts, answers = load_inputs(args.facts, args.answers,args.archive_control)
        html = render(facts, answers)
        if html.count('<section id="p') != len(CHAPTERS) or any(
            f"</b>{e(t)}</h2>" not in html for t in CHAPTERS
        ):
            raise ValueError("章节校验失败")
        write_report(args.output, html)
    except (ValueError, InvalidOperation, OSError, KeyError, TypeError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
