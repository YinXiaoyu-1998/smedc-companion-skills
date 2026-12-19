"""Build the requested SKU review only. No network or state outside this invocation."""

from __future__ import annotations

import argparse
from report_ui import linked, detail_link
from collections import Counter
from decimal import Decimal, InvalidOperation

from report_ui import (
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
    write_report, segment_actions, unit_label,
)
from slimming import diagnose, number, ratio

CHAPTERS = (
    "菜单现状",
    "八人桌与板块道数",
    "ABC 双维贡献",
    "日销量",
    "毛利率",
    "主料与味型重叠",
    "精简顺序与承接",
    "新品观察期",
    "核对成本与调价",
    "静态调整前后",
    "菜品明细与月度看板",
)


def distribution(title, counts, total):
    if not total:
        return note("先核实在售规格及销售记录。", "warn")
    labels = [(f"{pct(ratio(Decimal(v), total))} {k}", v) for k, v in counts.items()]
    return bars(title, labels, unit=" 道", digits=0) + table(
        ["分档", "道数", "占菜单道数"],
        [[k, n, pct(ratio(Decimal(n), total))] for k, n in counts.items()],
        numeric=(1, 2),
    )


def detail(rows):
    return table(
        ["菜品与规格", "板块", "销量", "日销", "结构营业额", "毛利额", "ABC"],
        [
            [
                detail_link(r,r["label"],"review"),
                r["section"],
                unit_label(r),
                detail_link(r,unit_label(r,"daily"),"daily"),
                detail_link(r,money(r["revenue"]),"amount"),
                money(r["profit"] if r["complete"] else None),
                detail_link(r,r["abc"] or "待核","grade"),
            ]
            for r in rows
        ],
        numeric=(2, 3, 4, 5),
    )


def board():
    return sub(
        "月度经营看板",
        table(
            ["模块", "月底核对", "来源", "经营者", "运营负责人"],
            [
                ["营收与客群", "单点桌数、人均", "订单事实", "对照目标客群", "排查客流和桌型变化"],
                ["菜单效率", "板块道数与销售占比", "菜单与八人桌", "确认选择空间", "查超配与缺口"],
                ["单品效率", "日销与点击率", "品项与营业日", "决定主推次序", "跟踪承接菜销量"],
                [
                    "成本与毛利",
                    "覆盖、毛利额和毛利率",
                    "有效配方版本",
                    "评估贡献暴露",
                    "核对加工份数与成本",
                ],
                [
                    "结构与冲突",
                    "CC 与同质组",
                    "双维分档及已核属性",
                    "保留差异化产品",
                    "核实主料、味型和功能",
                ],
                ["执行力", "观察期和动销变化", "门店复评记录", "确认调整或恢复", "逐条记录验证结果"],
            ],
        ),
    ) + sub(
        "月度节奏",
        table(
            ["时间", "负责人", "复核动作"],
            [
                ["每月 1 日", "运营负责人", "冻结上月范围与缺口"],
                ["2–3 日", "店长", "核实新品、低频菜和调价草案"],
                ["5 日", "运营负责人", "复核承接关系与保护名单，报请审批"],
                ["10 日", "店长", "核查承接菜能否吸收需求，未吸收时讨论恢复"],
                ["季末", "经营者", "按三个月同范围趋势调整结构与预算"],
            ],
        ),
    )


def render(facts, answers):
    result = diagnose(facts, answers)
    notes=["日销量按已核营业日计算。八人桌建议数按适用板块的桌均点菜数乘 5 向上取整，招牌必点按现有数保留。", "静态移除保留原分档，未计顾客转点。退出产品的原营业额与毛利额为历史贡献。"]
    rows, exits = result["rows"], result["exits"]
    plates, minimum = result["plates"], result["minimum"]
    b, a = result["before"], result["adjusted"]
    protected, observing = result["protected"], result["observing"]
    levels, freq = result["levels"], result["frequency"]
    groups, review = result["groups"], result["review"]
    count, ref = len(rows), result["threshold"]
    zero, sporadic = freq["在册零销量"], freq["零星在售"]
    known_roster=bool(facts.get("rosterComplete"))
    window=f"{minimum} 至 {minimum+15} 道" if minimum is not None else "按餐段逐板块复核"
    if minimum is None:
        notes.append("缺少完整八人桌依据或板块在售范围，暂不合计全菜单建议道数。")
    if not known_roster:
        notes.append("全期可售名册未齐，零销量总数未知。")
    protected_known = "protected" in answers
    pages = []

    def page(body, intro):
        pages.append(section(len(pages) + 1, CHAPTERS[len(pages)], body, intro=intro))

    proposed = f"{len(exits)} 道" if protected_known and count else "待确认"
    overview = (
        f"本期分析 {count} 个规格，优先复核 {len(review)} 个。" + (f"拟退出 {proposed}。" if protected_known else "")
        if count
        else "未取得可分析的规格。先核对身份、期间和授权。"
    )
    body = kpis(
        [
            ("分析规格",count,"个"),
            ("结构营业额", money(b["revenue"]) if count else "—", "元"),
            ("配方模拟毛利额" if facts["mode"]=="simulation" else "可核毛利额", money(b["profit"]), "元"),
            ("配方模拟毛利率" if facts["mode"]=="simulation" else "可核毛利率", pct(b["margin"]), ""),
            ("CC 道数", num(b["cc"], 0), "道"),
            ("拟退出", proposed, ""),
        ]
    )
    if not protected_known:
        notes.append("本轮未提供保护名单。")
    body += sub(
        "五项核心判断",
        table(
            ["维度", "本期判断"],
            [
                ["道数", window],
                ["双维贡献", f"{sum(bool(r['abc']) for r in rows)} 道有有效分档，优先复查双低贡献菜。"],
                ["日销量",f"零星在售 {sporadic} 个规格。" + (f"全期可售零销量 {zero} 个规格。" if known_roster or zero else "")],
                [
                    "毛利率",
                    f"有 {levels['极低毛利']} 道落在极低档。" if ref is not None else "先定单品目标毛利率。",
                ],
                ["同质化", f"复核 {len(groups)} 个重叠组的用途与售价。" if groups else "按板块核对相近产品的顾客用途。"],
            ],
        ),
    )
    page(body,"优先检查低频产品能否由同板块菜品承接。")

    body = ""
    if plates and any(p["delta"] is not None for p in plates):
        body = bars(
            "板块道数差额 · 实际减建议最少",
            [(p["name"], p["delta"]) for p in plates if p["delta"] is not None],
            unit=" 道",
            digits=0,
        )
    body+=segment_actions(facts)
    if plates:
        body += table(
            ["板块", "实际", "八人桌均道数", "建议最少", "差额", "判断", "复核次序"],
            [
                [
                    linked(p["name"],"meals"),
                    p["n"],
                    num(p["points"], 2),
                    num(p["minimum"], 0),
                    num(p["delta"], 0),
                    p["state"],
                    f"T{i}" if p["state"] == "超配" else "—",
                ]
                for i, p in enumerate(plates, 1)
            ],
            numeric=(1, 2, 3, 4),
        )
    page(
        body,
        (
            f"恰好八人桌 {result['eight']} 桌。建议范围为 {window}。"
            if minimum is not None and result["eight"]
            else "按餐段和桌型安排菜单复盘。"
        ),
    )

    abc = Counter(r["abc"] or "未分档" for r in rows)
    notes.append("双维 ABC 第一位看营业额，第二位看毛利额。")
    body = ""
    body += distribution("各档规格分布", dict(sorted(abc.items())), count)
    if any(r["abc"] for r in rows):
        body += kpis(
            [
                (name, sum(1 for r in rows if r["abc"] and cond(r["abc"])), "道")
                for name, cond in [
                    ("双 A", lambda x: x == "AA"),
                    ("腰部", lambda x: x not in {"AA", "CC"}),
                    ("双 C", lambda x: x == "CC"),
                ]
            ]
        )
    body += sub(
        "结论与动作", note("把 CC 与低日销交叉核对。未分档产品先补成本资料。")
    )
    page(body, f"双低贡献产品有 {abc['CC']} 道。" if count>abc["未分档"] else "优先检查点击与销售表现。")

    scope = ("在册零销量", "零星在售", "日销 1 至 2 份", "日销超过 2 份", "按原单位跟踪", "不判定")
    body = distribution("日销量分布", {k: freq[k] for k in scope if k!=scope[0] or known_roster or zero}, count)
    body += table(
        ["关注点", "结论", "依据与动作"],
        [
            [
                "正日销不足 1 份",
                f"{sporadic} 道，占 {pct(ratio(Decimal(sporadic), count))}",
                "核对全期可售证据与零星需求。",
            ],
            [
                "日销不超过 2 份",
                f"{zero + sporadic + freq[scope[2]]} 道",
                "先排除保护菜，再查双维贡献和承接。",
            ],
            ["未判定", f"{freq['不判定']} 道", "核实仅套餐、停售及缺失的在售范围。"],
        ],
    )
    low = [r for r in rows if r["frequency"] in scope[1:3]]
    if low:
        body += sub("正销量低频明细", detail(sorted(low, key=lambda r: r["daily"])))
    weighted = [r for r in rows if r["frequency"]=="按原单位跟踪"]
    if weighted:
        body += sub("分单位跟踪", table(["规格","日销量","点单桌数","点单天数","每点单桌营业额"],
            [[detail_link(r,r["label"],"review"),detail_link(r,unit_label(r,"daily"),"daily"),r.get("orders"),r.get("orderDays"),money(r.get("revenuePerOrder"))] for r in weighted],
            numeric=(1,2,3,4)))
    page(body,f"{sporadic} 个正销量规格日均不足一个销售单位。")

    source = "本轮完整样本的加权替代线" if result["fallback"] else "门店理论毛利率"
    notes.append(f"{source} {pct(ref)}，低于该线 5 个百分点以上为极低毛利。")
    body = ""
    if ref is not None:
        body += distribution(
            "毛利率分布",
            {k: levels[k] for k in ["达标", "低毛利", "极低毛利", "无正营业额", "待核"]},
            count,
        )
    high = [r for r in rows if r["level"] == "极低毛利" and r["frequency"] == scope[3]]
    body += table(
        ["关注点", "结论", "依据与动作"],
        [
            [
                "极低毛利且日销超过 2 份",
                f"{len(high)} 道" if ref is not None else "待核",
                "先核对成本和规格，再测调价，不下架。",
            ],
            ["无正营业额", f"{levels['无正营业额']} 道", "核实在售状态和定价。"],
        ],
    )
    page(body, "高频低毛利产品先保留客流。复核配方与份量后，再讨论价格。")

    complete = sum(
        bool(r["ingredient"] and r["flavor"] and r["band"] and r["section"] != "未分类") for r in rows
    )
    body = note("同板块、同主料、同味型和同价格带同时成立才列入。价格按每 10 元左开右闭分档。")
    overlap = Counter(
        "轻度" if len(g) <= 3 else "中度" if len(g) <= 5 else "重度" for g in groups.values()
    )
    if complete:
        body += bars(
            "同质组数", [(k, overlap[k]) for k in ("轻度", "中度", "重度")], unit=" 组", digits=0
        )
    if groups:
        body += table(
            ["板块", "主料", "味型", "价格带", "规格", "复核动作"],
            [
                [
                    sec,
                    ingredient,
                    flavor,
                    f"({10 * (band - 1)}, {10 * band}] 元" + (f"/{unit}" if unit else ""),
                    "、".join(r["label"] for r in members),
                    "优先核实合并空间" if len(members) >= 4 else "核对功能与客群差异",
                ]
                for (sec, ingredient, flavor, band, unit), members in groups.items()
            ],
        )
    body += sub(
        "结论与动作",
        note("先比较客群和功能差异，再决定同质产品的合并顺序。"),
    )
    page(body, f"逐组核对 {len(groups)} 组相近产品。" if complete else "优先核对主料、味型和用途。")

    removed = [r for r in rows if r["id"] in exits]
    body = note("先保留招牌与保护菜，再核实新品观察期。比较低频、贡献与板块空间，最后确认承接菜。")
    if removed:
        body += bars(
            "拟退出规格的原有贡献",
            [
                ("结构营业额", sum(x["revenue"] for x in removed)),
                ("毛利额", sum(x["profit"] for x in removed)),
            ],
            unit=" 元",
            digits=2,
        )
    for p in plates:
        batch = [r for r in removed if r["section"] == p["name"]]
        if batch:
            body += sub(
                f"{p['name']} · {p['n']} 道，拟退出 {len(batch)} 道，调整后 {p['n'] - len(batch)} 道",
                table(
                    ["拟退出", "日销", "毛利额", "承接菜", "承接销量", "承接毛利额", "退出理由"],
                    [
                        [
                            detail_link(r,r["label"],"review"),
                            detail_link(r,unit_label(r,"daily"),"daily"),
                            money(r["profit"]),
                            exits[r["id"]]["successor"]["label"],
                            unit_label(exits[r["id"]]["successor"]),
                            money(exits[r["id"]]["successor"]["profit"]),
                            exits[r["id"]]["reason"],
                        ]
                        for r in batch
                    ],
                    numeric=(1, 2, 4, 5),
                ),
            )
    if not removed:
        body += note("本轮先保留现有规格，逐一核对承接关系。")
    if review:
        body += sub(
            "复核顺序",
            table(
                ["菜品与规格", "先核对"],
                [[detail_link(r,r["label"],"review"), review[r["id"]]] for r in rows if r["id"] in review],
            ),
        )
    page(body, "按板块列出拟退出产品和承接菜。")

    in_review = [r for r in rows if r["id"] in observing]
    body = (
        detail(in_review)
        if in_review
        else note("登记新品的首售日、观察周期与复评日期。")
    )
    body += sub(
        "复评安排",
        note(
            "观察期先保证陈列、供应和推荐。期满按完整可售天数复评，日销仍不超过 2 份时，复查点击率和配方贡献。"
        ),
    )
    if protected:
        body += sub("本轮保护菜 · 不进入退出或观察", detail([r for r in rows if r["id"] in protected]))
    page(
        body,
        "为新品安排陈列、供应和试吃。",
    )

    body = ""
    if high:
        body += table(
            ["菜品与规格", "日销", "单价", "有效单位成本", "毛利率", "核对事项"],
            [
                [
                    detail_link(r,r["label"],"review"),
                    detail_link(r,unit_label(r,"daily"),"daily"),
                    money(r["price"]),
                    money(r["cost"]),
                    pct(r["margin"]),
                    "查含税成本、加工份数和出品规格，核对后再试价",
                ]
                for r in high
            ],
            numeric=(1, 2, 3, 4),
        )
    else:
        body += note("跟踪主销菜的配方变动与出品份量。")
    for group, title in [(scope[0], "在册零销量"), (scope[1], "零星在售")]:
        batch = [r for r in rows if r["frequency"] == group]
        if batch or (group == scope[0] and known_roster):
            body += sub(title, detail(batch) if batch else note("全期在售产品都有销量。"))
    page(body,"先核高频低毛利规格的成本与份量。")

    body = ""
    if rows:
        removed_by = Counter(r["section"] for r in removed)
        body = bars(
            "板块道数 · 调整前与静态调整后" if exits else "当前板块道数",
            [
                (label, n)
                for p in plates
                for label, n in (
                    [
                        (p["name"] + " · 前", p["n"]),
                        (p["name"] + " · 后", p["n"] - removed_by[p["name"]]),
                    ]
                    if exits
                    else [(p["name"], p["n"])]
                )
            ],
            unit=" 道",
            digits=0,
        )
        body += table(
            ["指标", "调整前", "调整后"],
            [
                [label, fmt(b[key]), fmt(a[key]) if exits else "—"]
                for key, label, fmt in [
                    ("n", "道数", str),
                    ("margin", "加权毛利率", pct),
                    ("cc", "CC 数", lambda n: num(n, 0)),
                    ("extreme", "极低毛利数", lambda n: num(n, 0)),
                    ("coreSales", "帅将营业额占比", pct),
                    ("coreProfit", "帅将毛利额占比", pct),
                ]
            ],
        )
        if result["flags"]:
            body += note("请换组复算。" + "、".join(result["flags"]) + "。", "warn")
    if not exits:
        body += note("请先核实板块空间、保护名单和承接关系。")
    page(body,"复查调整前后的结构与毛利变化。")

    body = ""
    if rows:
        body = table(
            [
                "菜品与规格",
                "板块",
                "主食材",
                "味型",
                "功能",
                "档口",
                "出餐时间（分）",
                "ABC",
                "日销",
                "毛利率",
                "处置",
                "承接菜",
                "为什么退出",
            ],
            [
                [
                    detail_link(r,r["label"],"review"),
                    r["section"],
                    r["ingredient"],
                    r["flavor"],
                    r["function"],
                    r["station"],
                    r["minutes"],
                    detail_link(r,r["abc"] or "待核","grade"),
                    detail_link(r,unit_label(r,"daily"),"daily"),
                    pct(r["margin"]),
                    "保护"
                    if r["id"] in protected
                    else "观察"
                    if r["id"] in observing
                    else "拟退出"
                    if r["id"] in exits
                    else "核对成本"
                    if r in high
                    else "补证"
                    if r["id"] in review
                    else r["frequency"],
                    exits[r["id"]]["successor"]["label"] if r["id"] in exits else "—",
                    exits.get(r["id"], {}).get("reason", "—"),
                ]
                for r in rows
            ],
            numeric=(6, 8, 9),
        )
    body += board()
    page(body,f"逐项复查 {count} 个规格。")
    facts["_decision"]=dict(title="精简、承接与保护",note="结合原单位日销、贡献、可售餐段及承接证据复核。",
        groups=[["拟退出",list(exits)],["保护",sorted(protected)],["观察",sorted(observing)],["需复核",list(review)]],
        reasons={str(i):[r["frequency"],r["level"],review.get(r["id"],""),
                  ("承接菜 "+exits[r["id"]]["successor"]["label"]) if r["id"] in exits else ""] for i,r in enumerate(rows)})
    return document(facts, "菜单 SKU 精简", overview, pages, notes=notes)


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
    except (InvalidOperation, ValueError, TypeError, KeyError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
