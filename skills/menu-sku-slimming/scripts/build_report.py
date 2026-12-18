"""Build the requested SKU review only. No network or state outside this invocation."""

from __future__ import annotations

import argparse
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
    write_report,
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
        return note("没有足够的可比规格，暂不计算分布。", "warn")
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
                r["label"],
                r["section"],
                num(r["qty"]),
                num(r["daily"]),
                money(r["revenue"]),
                money(r["profit"] if r["complete"] else None),
                r["abc"] or "待核",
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
    assumed = answers.get("testAssumptions") is True
    rows, exits = result["rows"], result["exits"]
    plates, minimum = result["plates"], result["minimum"]
    b, a = result["before"], result["adjusted"]
    protected, observing = result["protected"], result["observing"]
    levels, freq = result["levels"], result["frequency"]
    groups, review = result["groups"], result["review"]
    count, ref = len(rows), result["threshold"]
    zero, sporadic = freq["在册零销量"], freq["零星在售"]
    full = number(facts["summary"].get("coverage")) == 1
    window = f"{minimum} 至 {minimum + 15} 道" if minimum is not None else "缺少八人桌板块证据，区间待核"
    protected_known = "protected" in answers
    pages = []

    def page(body, intro):
        pages.append(section(len(pages) + 1, CHAPTERS[len(pages)], body, intro=intro))

    proposed = f"{len(exits)} 道" if protected_known and count else "待确认"
    overview = (
        f"在 {count} 道可核对规格中，先复核 {len(review)} 道，拟退出 {proposed}。"
        if count
        else "未取得可分析的规格。先核对身份、期间和授权。"
    )
    body = kpis(
        [
            ("分析规格", count, "规格分别计数"),
            ("结构营业额", money(b["revenue"]) if count else "—", "元"),
            ("可核算毛利额", money(b["profit"]), "元"),
            ("加权毛利率", pct(b["margin"]), "同一可核算范围"),
            ("CC 道数", num(b["cc"], 0), "仅有效分档"),
            ("拟退出", proposed, "待门店确认"),
        ]
    )
    if assumed:
        body += note(
            "测试假设。保护与观察名单、帅将身份、毛利目标和补充属性只用于试算，未获经营者确认。", "warn"
        )
    if not protected_known:
        body += note("请确认不能调整的菜品。未提供保护名单前，只展示诊断和补证项。", "warn")
    if not full:
        body += note("成本覆盖不完整。毛利和 ABC 仅反映可核算部分，缺少成本的菜仍保留销售事实。", "warn")
    body += sub(
        "五项核心判断",
        table(
            ["维度", "本期判断"],
            [
                ["道数", window],
                ["双维贡献", f"{sum(bool(r['abc']) for r in rows)} 道有有效分档，优先复查双低贡献菜。"],
                ["日销量", f"已证实零销量 {zero} 道，另有 {sporadic} 道零星在售。"],
                [
                    "毛利率",
                    f"有 {levels['极低毛利']} 道落在极低档。" if ref is not None else "未取得可靠基准。",
                ],
                ["同质化", f"核实 {len(groups)} 个重叠组，未核实主料或味型的产品不判重。"],
            ],
        ),
    )
    page(body, "各维度来自同一期间。先看缺口，再看哪些规格具备调整依据。")

    body = ""
    if plates and any(p["delta"] is not None for p in plates):
        body = bars(
            "板块道数差额 · 实际减建议最少",
            [(p["name"], p["delta"]) for p in plates],
            unit=" 道",
            digits=0,
        )
    body += sub(
        "判定标准",
        table(
            ["检查项", "应用规则"],
            [
                ["选择空间", "恰好八人桌每桌平均点菜道数乘 5，逐板块向上取整。"],
                ["招牌必点", "按实际道数保留，不压缩。"],
                ["差额", "多 3 道起为超配，少 2 道起为不足，其余正常。"],
            ],
        ),
    )
    if plates:
        body += table(
            ["板块", "实际", "八人桌均道数", "建议最少", "差额", "判断", "复核次序"],
            [
                [
                    p["name"],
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
            else "缺少完整八人桌依据，不能用七人以上桌代替。"
        ),
    )

    abc = Counter(r["abc"] or "未分档" for r in rows)
    body = note("第一位看营业额，第二位看毛利额。只复用本次有效的双维分档。")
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
        "结论与动作", note("把 CC 与低日销交叉核对。未分档产品先查成本和双维阈值，不推定低贡献。")
    )
    page(body, f"未分档 {abc['未分档']} 道。只对同范围的营业额和毛利额作结构判断。")

    scope = ("在册零销量", "零星在售", "日销 1 至 2 份", "日销超过 2 份", "不判定")
    body = distribution("按实际营业天数计算", {k: freq[k] for k in scope}, count)
    body += table(
        ["关注点", "结论", "依据与动作"],
        [
            [
                "日销不足 1 份",
                f"{zero + sporadic} 道，占 {pct(ratio(Decimal(zero + sporadic), count))}",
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
    page(body, f"已证实 {zero} 道在册零销量。{sporadic} 道虽不足每天一份，仍有真实需求。")

    source = "本轮完整样本的加权替代线" if result["fallback"] else "门店理论毛利率"
    body = note(
        f"{source}为 {pct(ref)}，低于 {pct(ref - Decimal('.05'))} 为极低毛利，等于该线仍在低毛利档。"
        if ref is not None
        else "基准待确认。部分成本样本不代替全菜单理论线。",
        "info" if ref is not None else "warn",
    )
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
            ["无正营业额", f"{levels['无正营业额']} 道", "不计算毛利率，不补零。"],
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
                    f"({10 * (band - 1)}, {10 * band}] 元",
                    "、".join(r["label"] for r in members),
                    "优先核实合并空间" if len(members) >= 4 else "核对功能与客群差异",
                ]
                for (sec, ingredient, flavor, band), members in groups.items()
            ],
        )
    body += sub(
        "结论与动作",
        note("2–3 道为轻度，4–5 道为中度，6 道起为重度。先看功能差异，单凭食材不能认定重复。"),
    )
    page(body, f"{complete} 道具备比对属性，{count - complete} 道至少缺一项。没有证据的规格不参与判重。")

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
                            r["label"],
                            num(r["daily"]),
                            money(r["profit"]),
                            exits[r["id"]]["successor"]["label"],
                            num(exits[r["id"]]["successor"]["qty"]),
                            money(exits[r["id"]]["successor"]["profit"]),
                            exits[r["id"]]["reason"],
                        ]
                        for r in batch
                    ],
                    numeric=(1, 2, 4, 5),
                ),
            )
    if not removed:
        body += note("本轮没有形成可核对的退出组合，不执行调整。")
    if review:
        body += sub(
            "证据不足，暂不拟退出",
            table(
                ["菜品与规格", "先核对"],
                [[r["label"], review[r["id"]]] for r in rows if r["id"] in review],
            ),
        )
    page(body, "拟退出品原有收入与毛利属于历史贡献暴露，不代表节约成本或未来利润增长。")

    in_review = [r for r in rows if r["id"] in observing]
    body = (
        detail(in_review)
        if in_review
        else note(
            ("假设无观察项。" if assumed else "已确认无观察项。")
            if "observe" in answers
            else "未提供观察名单，不从菜名猜测上新时间。"
        )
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
        ("按测试名单演示保护。" if assumed else "按本轮提供的名单执行保护。") + "保护期未满不触发退出。",
    )

    body = ""
    if high:
        body += table(
            ["菜品与规格", "日销", "单价", "有效单位成本", "毛利率", "核对事项"],
            [
                [
                    r["label"],
                    num(r["daily"]),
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
        body += note("本轮未识别到证据齐全的高频极低毛利产品。")
    for group, title in [(scope[0], "在册零销量"), (scope[1], "零星在售")]:
        batch = [r for r in rows if r["frequency"] == group]
        body += sub(title, detail(batch) if batch else note("没有可列明的记录。"))
    page(body, "零销量先核实实际可售和套餐去向。有销量的菜不并入零销量清单。")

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
        body += note("按原分档固定比较，未假设承接销量。帅将名单不全时不报相关占比。")
        if result["flags"]:
            body += note("请换组复算。" + "、".join(result["flags"]) + "。", "warn")
    if not exits:
        body += note("没有满足条件的候选，不生成调整后数字。请先核实板块空间、保护名单和承接关系。")
    page(body, "仅模拟静态移除，不预测转单、涨价收益或需求变化。")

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
                    r["label"],
                    r["section"],
                    r["ingredient"],
                    r["flavor"],
                    r["function"],
                    r["station"],
                    r["minutes"],
                    r["abc"] or "待核",
                    num(r["daily"]),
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
    body += board() + note(
        f"本期按 {facts['days']} 天计算日销。按规格比较标价结构和同期成本，属性仅用本轮已核资料。经营者确认前不执行改价或下架。"
    )
    page(body, f"逐项复查 {count} 道规格。未提供的主料、味型、功能、档口和工时保留待核。")
    status = (
        "待确认预览"
        if not protected_known or not full or minimum is None or not count
        else "精简候选 · 待门店确认"
    )
    if assumed:
        status = "测试假设 · 非经营者确认"
    overview = ("按本轮测试参数试算。" if assumed else "") + overview
    return document(facts, "菜单 SKU 精简", overview, pages, status=status)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--facts", required=True)
    cli.add_argument("--answers")
    cli.add_argument("--output", required=True)
    args = cli.parse_args()
    try:
        facts, answers = load_inputs(args.facts, args.answers)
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
