#!/usr/bin/env python3
"""Local single-store quarterly menu review and editable planning worksheet."""

import argparse
from report_ui import linked, detail_link
from collections import Counter

import quarter_charts as chart
from refresh_check import (
    SOURCES,
    amount,
    complete,
    contribution,
    divide,
    menu_plan,
    n,
    number,
    price_review,
    simulation,
    tasting,
)
from report_ui import document, e, kpis, load_inputs, note, num, pct, section, sub, table, write_report, segment_actions, unit_label

STYLE = """<style>
.quarter-plot{overflow:auto;max-width:100%;margin:16px 0;break-inside:avoid}
.quarter-plot svg{min-width:750px;max-width:100%}
.triad{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:14px 0}
.triad article{background:#faf7ef;padding:16px 17px;border-top:3px solid #bf8825;border-radius:4px}
.triad h4{margin:0 0 8px;font-size:16px}
.checkline{display:flex;gap:12px;align-items:baseline;padding:11px 0;border-bottom:1px solid var(--line)}
.checkline input{width:18px;height:18px;accent-color:var(--teal);flex-shrink:0;cursor:pointer}
.checkline:has(input:checked){color:var(--teal);background:#eef6ee}
.scratch{min-width:11rem;min-height:2em;display:block;border-bottom:1px dashed #8e8875}
.scratch:empty::before{content:"点击填写";color:var(--muted)}
@media(max-width:820px){.triad{grid-template-columns:1fr}}
@media print{.quarter-plot{overflow:visible}.quarter-plot svg{min-width:0}.scratch{min-width:0}.scratch:empty::before{content:" "}}
</style>"""


def p(s):
    return f"<p>{e(s)}</p>"


def cardset(items):
    return '<div class="triad">' + "".join(f"<article><h4>{e(h)}</h4>{p(v)}</article>" for h, v in items) + "</div>"


def check(text):
    return '<label class="checkline"><input type="checkbox"><span>' + e(text) + "</span></label>"


def view(title, headers, rows, numeric=()):
    columns = headers.split("|")
    if not rows or any(len(row) != len(columns) for row in rows):
        raise ValueError("季度表格缺少项目或列不一致")
    return table(columns, rows, caption=title, numeric=numeric)


def fill(title, headers, rows, index):
    """Use a plain-text editable cell. A local note never changes approval data."""
    columns = headers.split("|")
    content = []
    for row in rows:
        cells = []
        for i, value in enumerate(row):
            if i == index:
                cells.append(
                    f'<td><span class="scratch" role="textbox" aria-label="{e(row[1])} · {e(columns[i])}" '
                    'contenteditable="plaintext-only" tabindex="0"></span></td>'
                )
            else:
                cells.append(f"<td>{e(value)}</td>")
        content.append("<tr>" + "".join(cells) + "</tr>")
    return (
        '<div class="tab" role="region" tabindex="0" aria-label="'
        + e(title)
        + '"><table><caption>'
        + e(title)
        + "</caption><thead><tr>"
        + "".join("<th>" + e(h) + "</th>" for h in columns)
        + "</tr></thead><tbody>"
        + "".join(content)
        + "</tbody></table></div>"
    )


def build(f, a):
    plan = menu_plan(f, a)
    s, rows = f["summary"], list(plan["products"].values())
    by_id = plan["products"]
    threshold = plan["threshold"]
    exits, locked = plan["exits"], plan["locked"]
    pool = plan["pool"]
    entries = plan["candidates"]
    n_in = plan["planned"]
    n_out = plan["proposedSeats"] if "exits" in a else None
    seats = len(plan["releasedSeats"])
    notes = [
        "补录与勾选仅保留在本次打开期间，正式签核以经营者和厨政记录为准。",
        "汰换复核分按点击率、毛利额和毛利率的弱势排名加权，权重分别为 40%、30%、30%。静态移除固定原分档，未计顾客转点或新品销量。",
        "自然价格带按本店上界划分。极低毛利线按全店毛利率的七成作情景比较。",
        *plan["issues"],
    ]
    quarter = plan["quarter"] or "计划季度待确认"
    launch = plan["launch"]

    def when(offset):
        return chart.timing(launch, offset)

    time = f"观测期 {f['start']} 至 {f['end']} · 计划期 {quarter} · T0 {when(0)}"
    margin_name = "配方模拟毛利率" if f["mode"]=="simulation" else "可核毛利率"
    facts = f"本期有 {n(s['skuCount'])} 个规格、{n(s['orders'])} 桌，结构营业额 {amount(s['revenue'])}。"
    slots = f"拟进 {n(n_in)} 道，拟出 {n(n_out)} 道，已核实可释放 {seats} 席。" if n_in is not None and n_out is not None else "先核实可腾出的席位，再排上新顺序。"
    sections = sorted((dict(sec) for sec in f["sections"]), key=lambda r: -number(r["revenue"]))
    for sec in sections:
        members = [r for r in rows if r.get("section") == sec["name"]]
        if members:
            sec["skuCount"] = len({r.get("recognitionId") or r["id"] for r in members})
    major = (
        f"「{sections[0]['name']}」有 {sections[0]['skuCount']} 道，贡献 "
        f"{amount(sections[0]['revenue'])}，占 {pct(divide(sections[0]['revenue'], s['revenue']))}。"
        if sections
        else "尚无可比板块。"
    )
    full = complete(s) and all(complete(r) for r in rows)
    graded = [r for r in rows if r.get("abc")]
    cc = [r for r in graded if r["abc"] == "CC"]
    qtext = f"已分档 {len(graded)} 道，其中 CC {len(cc)} 道。" if graded else "先按点单桌数与销售额梳理主推产品。"
    clicks = [r for r in rows if r.get("penetration") is not None]
    candidates = [by_id[x] for x in exits]
    later = [r for r in pool if r["id"] not in exits]
    board = plan["board"]
    minimum = plan["minimum"]
    gaps = {r["name"]: r["skuCount"] - minimum[r["name"]] for r in sections if r["name"] in minimum}
    deficit = sorted([(d, k) for k, d in gaps.items() if d < 0])
    gap_label = (
        f"按八人桌参考值，「{deficit[0][1]}」差 {-deficit[0][0]} 道。"
        if deficit
        else "没有低于已核板块参考值的项目。"
        if gaps
        else "按餐段复查点单需求和可售选择。"
    )

    def count_known(field):
        return sum(bool(r.get(field)) for r in rows)

    cards_known = sum(complete(r) for r in rows)

    def names(items):
        return "、".join(r["label"] for r in items) if items else "未筛出"

    pages = []
    body = kpis(
        [
            ("拟退出席位", n(n_out), "道"),
            ("拟新增席位", n(n_in), "道"),
            ("可释放席位", str(seats), "道"),
            (margin_name, pct(s.get("margin")), ""),
            ("复核候选", str(len(pool)), "道"),
        ]
    )
    body += sub(
        "本季先核对三件事",
        cardset(
            [
                ("产品结构", major + gap_label),
                ("一进一出", slots),
                ("建议顺序", "先定承接菜和档口，再核采购批量与试菜进度。"),
            ]
        ),
    )
    body += segment_actions(f)
    pages.append(section(1, "本季关键看板", body, intro=time + "。" + facts))
    body = sub(
        "三句话结论", p(major) + p(qtext + f" 在未列保护的菜品中，有 {len(pool)} 道满足至少一条复核条件。") + p(slots)
    )
    if plan["issues"]:
        body += note("先由店长逐项核实承接产品，再由厨政核对高峰工时，采购按试菜用量询价。")
    pages.append(section(2, "执行摘要", body))

    def coverage(count):
        return f"{count}/{len(rows)} 道"

    data = [
        ["成本", n(len(rows)-cards_known)+" 个规格需复查", "财务核对成本卡与计量单位"],
        ["点单", n(s["orders"])+" 桌", "前厅比较各餐段的热门搭配"],
        ["双维贡献", qtext, "运营挑选低贡献规格"],
        ["主食材", n(count_known("ingredient"))+" 个规格有记录","厨政核对可共用的备料"],
        ["味型", n(count_known("flavor"))+" 个规格有记录","复查相近菜的顾客用途"],
        ["同桌选择", gap_label, "按餐段检查菜单容量"],
        ["档口工时", f"已核实 {seats} 个席位", "复核峰段和出餐节拍"],
        ["本店价格带", n(len(plan["price_bands"]))+" 档" if plan["price_bands"] else "—","对齐同渠道价格"],
        ["保护产品", f"{len(locked)} 个规格","先锁定保护与观察清单"],
    ]
    body = sub("本季准备", view("经营检查表", "项目|当前值|行动", data))
    pages.append(section(3,"第零步 · 经营检查",body))
    market = a.get("insights", {})
    inputs = ["商圈客群", "竞品同渠道价格", "季节与供货", "消费场景", "餐段变化"]
    body = sub(
        "市场洞察",
        view(
            "本次主动提供的市场资料",
            "洞察维度|本店判断|状态与依据",
            [[k, market.get(k) or "待补充", "本轮提供，待核来源" if market.get(k) else "见附件 B"] for k in inputs],
        ),
    )
    baseline = plan["baseline"]
    metric = plan["metric"]

    def display(x):
        return num(x) if metric == "桌均道数" else amount(x)

    if plan["target"] is not None:
        target = f"季度{metric}目标 {display(plan['target'])}，增长 {pct(plan['growth'])}。"
    elif plan["comparison"] is not None:
        target = f"{plan['comparisonPeriod']}{metric}参考 {display(plan['comparison'])}，增长 {pct(plan['growth'])}。"
    else:
        target = "先选定增长指标和可比基期。"
    quarter_target = f"{metric} {display(plan['target'])}" if plan["target"] is not None else "—"
    body += sub(
        "经营问题三要素",
        view(
            "定题依据",
            "要素|内容",
            [
                ["指标", metric or "经营者待定"],
                ["当前值", display(baseline) if metric else "待确定可比指标"],
                ["差距方向", target],
            ],
        ),
    )
    body += sub("本季任务书", p(f"季度目标 {quarter_target}。全店毛利率目标 {pct(plan['storeMarginGoal'])}，单品达标线 {pct(threshold)}。" + slots))
    pages.append(section(4, "第一步 · 季度定题", body))
    body = sub(
        "两套尺子的判据",
        view(
            "贡献分层与经营复核分开",
            "口径|方法|判出|名单",
            [
                [
                    "共同 ABC",
                    "营业额与毛利额各自求线，AA 头部，CC 尾部",
                    n(len(cc)) + " 道 CC" if graded else "不可判",
                    names(cc) if graded else "阈值不足",
                ],
                ["经营复核", "点击、日销、毛利贡献和确认的保护条件", n(len(pool)) + " 道待复核", names(pool)],
            ],
        ),
    )
    low = [r for r in clicks if r["id"] not in locked and r["penetration"] < 0.03]
    thin = [r for r in rows if r["id"] not in locked and complete(r) and full and r["margin"] < s["margin"]]
    sparse = [r for r in rows if r["id"] not in locked and "日销不足一份" in plan["flags"][r["id"]]]
    body += sub(
        "五维判定结果",
        view(
            "各维可能交叠，不相加",
            "维度|视角|本店结果|判出",
            [
                ["点单", "点击率小于 3% 的筛查假设", coverage(len(clicks)), names(low) if clicks else "缺桌数"],
                ["毛利", "低于可比全店毛利率", pct(s.get("margin")), names(thin) if full else "—"],
                [
                    "销量",
                    "正日销不足一份",
                    f"{len(sparse)} 道" if all(r.get("daily") is not None for r in rows) else "—",
                    names(sparse) if sparse or all(r.get("daily") is not None for r in rows) else "核对销售日期",
                ],
                ["连续下降", "两个周期分别下降至少 20%", "需要连续三期", "单期不判"],
                [
                    "同质与承接",
                    "同板块、主料、味型及价格带",
                    coverage(count_known("flavor")) + " 有味型",
                    "须人工核对实际替代关系",
                ],
            ],
        ),
    )
    body += note("先锁定招牌、情感资产和场景用菜，再与厨政核对释放工时。")
    pages.append(section(5, "第二步 · 存量清算与两套尺子对账", body))

    def exit_rows(items, empty):
        data = []
        for r in items:
            rid = r["id"]
            codes = plan["flags"][rid]
            record = a.get("releases", {}).get(rid, {})
            data.append(
                [
                    detail_link(r,r["label"],"review"),
                    r.get("section"),
                    detail_link(r,pct(r.get("penetration")),"click"),
                    detail_link(r,pct(r.get("margin")),"earn"),
                    detail_link(r,unit_label(r),"qty"),
                    contribution(r, s),
                    "、".join(codes) or "本次指定复核",
                    by_id.get(record.get("successor"),{}).get("label") or "—",
                    f"同店营业额 {amount(r['revenue'])}，复核分 {pct(plan['scores'].get(rid))}。"
                    + (
                        "工时已核" if rid in plan["confirmed"] else "核对档口及承接"
                    ),
                ]
            )
        return data or [[empty, "—", "—", "—", "—", "—", "尚无合格名单", "待核", "先核对单品证据与人工意见"]]

    retirement_headers = "菜名|板块|点击率|毛利率|观测销量|毛利额|命中判据|承接菜|退出理由"
    body = sub(
        "汰换优先级排序",
        chart.ranking(plan),
    )
    body += sub(
        "本季拟退出清单",
        view("本轮提出的退出席位", retirement_headers, exit_rows(candidates, "本季暂无已提名菜品")),
    )
    body += sub("后续季度备选", view("按优先级复核", retirement_headers, exit_rows(later, "没有其他候选")))
    body += check("经营者已核对战略与保护属性") + check("厨政已逐菜核实可释放的档口与工时")
    pages.append(section(6, "第二步 · 汰换名单与分批执行", body))

    alternatives = {r["id"] for r in pool}
    samples = [
        simulation(rows, set(), full),
        simulation(rows, set(exits), full) if exits else None,
        simulation(rows, alternatives, full) if alternatives else None,
    ]
    body = sub("调整前后对比", chart.comparison(samples))
    compare = []
    for i, (name, fmt, hint) in enumerate(
        [
            ("产品道数", n, "腾位后须等量补回"),
            ("原 CC 规格数", n, "保留原分类，不重划"),
            ("毛利率", pct, "同范围检查下降风险"),
        ]
    ):
        compare.append([name, *[fmt(v[i]) if v else "未测算" for v in samples], hint])
    body += view("只剔除原有菜品的静态测试", "指标|调整前|本季拟出|全池压力测试|向好方向", compare, [1, 2, 3])
    alarm = "先核实承接菜，再比较调整前后的营业额和毛利额。"
    if samples[1] and samples[1][2] is not None and samples[0][2] is not None:
        change = (samples[1][2] - samples[0][2]) * 100
        alarm = f"静态毛利率变化 {num(change)} 个百分点。" + (
            "比率下降，需回头核对承接。" if change < 0 else "比率未下降，仍需复查流失金额。"
        )
    body += "<h4>报警核验结果</h4>" + p(alarm)
    guard = []
    for rid in sorted(locked):
        r = by_id[rid]
        reason = "现有帅" if rid == plan["champion"] else plan["exemptions"].get(rid, "保护菜")
        guard.append([reason, r["label"], f"点击率 {pct(r.get('penetration'))}", "本次明确保护，不纳入复核或压力测试"])
    guard.extend(
        [
            ["情感资产", "经营者补录", "不得按销量推断", "品牌记忆须经营者本人核对"],
            ["礼节与引流", "特殊角色待核", "核实宴请与引流价值", "核对宴请用途和人群入口"],
            ["配方复核", n(len(rows)-cards_known), "核卡", "先核对销量高的规格"],
        ]
    )
    body += sub("保护清单与豁免项", view("保护名单和人工边界", "类别|菜品|数据|保护依据", guard))
    body += sub(
        "上限与分批原因",
        cardset(
            [
                ("上新排期", "优先安排可共用设备和备料的产品。"),
                ("释放条件", f"拟撤 {n(n_out)} 道，已核实 {seats} 个席位。"),
                ("后续复查", f"{len(later)} 道保留复核证据，未分派未来季度。"),
            ]
        ),
    )
    pages.append(section(7, "第二步 · 静态复算与保护清单", body))
    body = sub(
        "板块实际道数和建议最少道数",
        chart.sections(sections, minimum),
    )
    proposed = Counter(c.get("section") for c in entries)
    retained = {r.get("recognitionId") or r["id"] for r in rows if r["id"] not in exits}
    removed = {r.get("recognitionId") or r["id"]: r.get("section") for r in candidates}
    leaving = Counter(sec for rid, sec in removed.items() if rid not in retained)
    board_rows = []
    for sec in sections:
        name = sec["name"]
        members = [r for r in rows if r.get("section") == name]
        tail_count = sum(r.get("abc") == "CC" for r in members)
        low_margin = sum(number(r["margin"]) < number(s["margin"]) * number(".7") for r in members) if full else None
        diff = gaps.get(name)
        desired = (
            sec["skuCount"] + proposed[name] - leaving[name]
            if n_out is not None and len(entries) == n_in and all(c.get("section") for c in entries)
            else None
        )
        board_rows.append(
            [
                name,
                sec["skuCount"],
                num(board.get(name)),
                n(minimum.get(name)),
                n(diff),
                "待核" if diff is None else "低于参考" if diff < 0 else "达到参考",
                pct(sec.get("margin")),
                pct(divide(sec["revenue"], s["revenue"])),
                n(tail_count) if all(r.get("abc") for r in members) else "未分全",
                n(low_margin),
                n(desired),
            ]
        )
    body += sub(
        "板块结构全表",
        view(
            "板块选择与贡献",
            "板块|实际道数|八人桌点菜数|建议最少|差额|道数判断|毛利率|营业额占比|CC|极低毛利|调整后目标",
            board_rows or [["无分类", "—", "—", "—", "—", "待核", "—", "—", "—", "—", "—"]],
            [1, 2, 3, 4, 6, 7, 8, 9, 10],
        ),
    )
    bands = plan["price_bands"]
    price_rows = [
        [
            label,
            len(group),
            pct(divide(len(group), len(rows))),
            "承载上限待确认",
            "当前无匹配正价" if not group else "核对用途",
            names(group[:3]),
        ]
        for label, group in bands
    ]
    price_note = (
        f"本轮提供 {len(bands)} 个自然价格带，其中 {sum(not group for _, group in bands)} 档未见匹配正价。"
        if bands
        else "本店自然价格带待确认，不使用诊断的十元分档。"
    )
    body += sub("结构复核", cardset([("主要贡献", major), ("板块容量", gap_label), ("价格分布", price_note)]))
    body += sub(
        "价格带重校准",
        view(
            "本店自然分档，未设价和零价另核",
            "价格带|道数|占比|重校准上限|判定|代表菜",
            price_rows or [["待提供本店边界", "—", "—", "未设", "—", "请经营者按实际价格区间分档"]],
            [1, 2],
        ),
    )
    body += note("先核客群与点菜证据，再讨论板块扩充。")
    pages.append(section(8, "第二步 · 板块收支与结构目标", body))
    unlock = []
    seats_out = []
    for rid in removed:
        if rid in retained:
            continue
        group = [v for v in candidates if (v.get("recognitionId") or v["id"]) == rid]
        seats_out.append(dict(
            label="、".join(x["label"] for x in group),
            section=group[0].get("section"),
            revenue=sum(number(x["revenue"]) for x in group),
            profit=sum(number(x["profit"]) for x in group) if all(complete(x) for x in group) else None,
            released=rid in plan["releasedSeats"],
        ))
    for i in range(max(len(seats_out), len(entries), n_in or 0)):
        old = seats_out[i] if i < len(seats_out) else {}
        new = entries[i] if i < len(entries) else {}
        unlock.append(
            [
                i + 1,
                old.get("label", "退出待定"),
                old.get("section"),
                amount(old.get("revenue")),
                amount(old.get("profit")),
                "→",
                "补 1 道" if new and old.get("released") else "拟补 1 道，先核席位" if new else "待配对",
                new.get("section"),
                "店长提议，经营者批准",
            ]
        )
    body = e(linked("核对本轮席位、工时和确认依据","decision")) + sub(
        "席位守恒表",
        view(
            "填入侧只列板块方向与道数",
            "序号|拟放出|原板块|让出营业额|让出毛利额|方向|拟填入|落位板块|主责与批准",
            unlock or [["待定", "先确认退出范围", "待核", "—", "—", "→", "待确认数量", "待定", "店长与经营者"]],
        ),
    )
    body += sub(
        "后续分工",
        view(
            "后续任务",
            "内容|归属步骤|原因",
            [
                ["具体菜名与口味", "候选择菜", "先核本季需求"],
                ["最终定价", "试菜定价", "须核三锚"],
                ["供应商与备货量", "上线备产", "先核采购承诺"],
            ],
        ),
    )
    body += sub(
        "时点与责任",
        view(
            "交接节点",
            "时点|动作|责任人|批准",
            [
                [when(-35), "逐道确认退出及承接", "店长、厨政", "经营者"],
                [when(-28), "核定档口与可用席位", "厨政", "经营者"],
                [when(-21), "提交方向与替补清单", "菜单负责人", "经营者"],
            ],
        ),
    )
    body += note(slots)
    pages.append(section(9, "存量清算 → 本季上新交接单", body))
    foods = Counter(r.get("ingredient") for r in rows if r.get("ingredient"))
    flavors = Counter(r.get("flavor") for r in rows if r.get("flavor"))
    qualified = [
        r
        for r in rows
        if complete(r)
        and threshold is not None
        and r.get("penetration") is not None
        and number(r["penetration"]) > number(".1")
        and number(r["margin"]) > threshold
    ]
    qualified_secs = {r.get("section") for r in qualified}
    areas = "、".join(section_name for section_name in proposed if section_name) or "待确认"
    body = sub(
        "五类空缺倒推",
        view(
            "补齐代表菜的主料记录",
            "缺口类别|现状|需补证据|拟补道数|角色定位|拟落板块",
            [
                [
                    "主食材",
                    f"有依据的原料类别 {len(foods)} 类，{coverage(count_known('ingredient'))} 有标记",
                    "核对原料替代和全素覆盖",
                    n(sum(bool(c.get("ingredient")) for c in entries)) if entries else "待定",
                    "用料差异",
                    areas,
                ],
                ["自然价格带", price_note, "确认门店边界与各档上限", "待定", "价位承接", areas],
                [
                    "板块",
                    gap_label,
                    f"有 {len(qualified_secs)} 个板块出现达标菜"
                    if threshold is not None and clicks and full
                    else "缺全量点击或目标线",
                    n(n_in),
                    "板块补位",
                    areas,
                ],
                [
                    "味型",
                    f"{coverage(count_known('flavor'))} 有标记，{len(flavors)} 类",
                    "核对主料、口味与做法",
                    "待定",
                    "味型补充",
                    areas,
                ],
                [
                    "功能",
                    "不从售价反推引流或利润角色",
                    "核对入门、利润、宴请和配菜功能",
                    "待定",
                    "新菜默认不占帅将位",
                    areas,
                ],
            ],
        ),
    )
    stations = sorted(set(plan["hours"]) | set(plan["required"]))
    workloads = []
    for station, peak in stations:
        old, new = plan["hours"].get((station,peak)), plan["required"].get((station,peak))
        flag = "缺同档口记录" if old is None or new is None else "工时不足" if new > old else "工时可覆盖"
        workloads.append([f"{station} · {peak}",flag,f"释放 {num(old)} 分钟，新增 {num(new)} 分钟","核峰值与设备"])
    workloads.extend(
        plan["stationChecks"] or [["高峰产能", "待核", "按本店校准档口道数和高峰出品时长上限", "压力测试后再排班"]]
    )
    workloads.extend(
        [
            ["设备与盛具", "待核", "确认到货和同时出餐能力", "准备替代盛具或调整 T0"],
            ["提前备料", "待核", "登记前置天数与责任人", "未核对不提前订货"],
        ]
    )
    body += sub("档口产能与工时", view("同一档口才可抵扣工时", "校验项|状态|说明|替代动作", workloads))
    body += cardset(
        [
                ("高工时风险", "记录高峰时长增幅与本店上限。"),
                ("可释放工时", f"已核实 {num(sum(plan['hours'].values()))} 分钟。"),
            ("跨季分批", f"待复核 {len(later)} 道，保留原名单依据，逐期复评。"),
        ]
    )
    body += note("按档口安排峰段试做，记录出餐时长。")
    pages.append(section(10, "第三步 · 从缺口确定需求", body))
    body = sub(
        "来源优先级",
        view(
            "先查存量，再提新品",
            "优先级|来源路径|本季对应|落地风险",
            [
                [
                    i + 1,
                    key,
                    "、".join(c["name"] for c in entries if c.get("source") == key) or "未指定",
                    ("试验版位占用", "复核新规格与成本", "复核回归条件", "预测高度不确定")[i],
                ]
                for i, key in enumerate(SOURCES)
            ],
        ),
    )
    shortlist, locations, seasons, supply, price_rows, pitches = [], [], [], [], [], []
    pitch_counts = Counter(c.get("pitchType") for c in entries if c.get("pitchType"))
    for c in entries:
        name = c["name"]
        sec = c.get("section")
        price, cost = number(c.get("price")), number(c.get("cost"))
        ratio = (1 - cost / price) if cost and price else None
        location = "板块未核实" if sec not in gaps else "低于参考，可讨论" if gaps[sec] < 0 else "先核同板块替代"
        shortlist.append(
            [c.get("source"), name, sec, amount(price), c.get("season"), c.get("seasonEnd"), pct(ratio), location]
        )
        locations.append(
            [name, sec, n(gaps.get(sec)) + " 道差额" if sec in gaps else "未判", location, "核对档口和原料后再试菜"]
        )
        seasons.append([c.get("ingredient"), c.get("season") or "窗口待确认", c.get("seasonEnd") or "补充窗口末期处置"])
        moq, forecast = number(c.get("minimumOrder")), number(c.get("forecastQty"))
        compare = (
            "缺同单位销量预测"
            if not forecast or moq is None or not c.get("orderUnit") or c.get("orderUnit")!=c.get("forecastUnit")
            else ("超过预测量一半" if moq > forecast / 2 else "未超半量参考线")
        )
        supply.append(
            [
                name,
                c.get("lock") or "采购待核",
                f"{num(moq)} · {compare}",
                c.get("substitute") or "需说明替代与成本影响",
                c.get("reuse") or "供应商与冷链待核",
            ]
        )
        floor, market_range, review = price_review(c, threshold)
        anchor = "至".join(amount(x) for x in market_range) if market_range else "缺同渠道、带日期的三家样本"
        price_rows.append(
            [
                name,
                amount(floor),
                anchor,
                amount(c.get("valuePrice")) + " · " + review,
                c.get("priceEnding") or "本店尾数惯例待核",
            ]
        )
        pitches.append(
            [
                name,
                c.get("pitch") or "从已核实卖点拟写",
                c.get("pitchType"),
                tasting(c)
                + "。"
                + ("同类型卖点超过两道。" if pitch_counts[c.get("pitchType")] > 2 else "")
                + ("超过 20 字，需精简" if len(c.get("pitch") or "") > 20 else "原料、工艺与承诺待验证"),
            ]
        )
    body += sub(
        "候选产品预估",
        view(
            "新品价格与落位",
            "方向|参考菜与规格|落位板块|预估售价|时令窗口|窗口收官处置|预估毛利率|落位校验",
            shortlist or [["按缺口征集", "未提供具体候选", areas, "—", "采购核实", "待定", "—", gap_label]],
        ),
    )
    body += sub(
        "逐道落位校验",
        view(
            "候选与现有结构",
            "候选|原落位|板块状态|校验结论|动作",
            locations or [["待提名", areas, major, "未做落位判断", "先确认缺口及价格带"]],
        ),
    )
    body += sub(
        "时令窗口与收官",
        view(
            "区域上市时间须由采购核实",
            "食材|核验结果|说明与处置",
            seasons or [["尚无具体食材", "不可核验", "补充本地供应月份、持续周数和窗口结束后的替换方案"]],
        ),
    )
    body += sub(
        "供应承诺三栏",
        view(
            "起订量比较仅在相同单位下成立",
            "候选|锁量能力|最低起订量|断供替代方案|供应链复用度",
            supply or [["待提名", "须采购确认", "须填数量与单位", "列成本和卖点影响", "核供应商、工艺和冷链"]],
        ),
    )
    body += note("采购确认锁量、起订批次和断供替代。")
    pages.append(section(11, "第四步 · 候选择菜", body))
    trials = [
        ("标准试做", "记录出品份量、单位成本、损耗与制作时间", "厨政"),
        ("跨岗盲评", "至少五人，口味、卖相、分量、记忆点与独特性分别打分", "店长"),
        ("成本卡复算", "复查单位成本、时长、标准作业步骤与损耗", "财务、厨政"),
        ("三锚核价", "统一渠道，成本下限与市场区间和价值取位须有交集", "财务、经营者"),
        ("定版复核", "核设备、盛具、话术、供应和多渠道价格关系", "经营者"),
    ]
    body = sub(
        "五步试菜流程",
        view("逐项补证", "步|动作|标准与判据|责任人", [[i, *record] for i, record in enumerate(trials, 1)]),
    )
    body += sub(
        "三锚定价预演",
        view(
            "候选价格比较",
            "候选|成本锚下限|市场锚区间|价值锚取位|尾数风格",
            price_rows or [["候选未定", "缺单份成本或目标", "补同渠道三家可比样本", "顾客价值待核", "观察现有菜单"]],
        ),
    )
    body += p("若成本底线超出市场区间，先调整配方或规格。")
    body += sub(
        "卖点话术与试评",
        view(
            "原料、工艺、份量、场景、故事、视觉、限定中选择可核实的一项",
            "候选|话术初稿|类型|可验证性核验点",
            pitches or [["候选未定", "从试吃记录提炼卖点", "待定", "盲测与证明材料待提交"]],
        ),
    )
    body += note(
        "定版条件 · 盲测参考均分至少 3.5 且各项均值大于 2。未达标或替补换菜时重新核结构。"
        "同类型卖点最多两道，试菜、供应、成本和签核均需逐项留证。"
    )
    pages.append(section(12, "第五步 · 试菜定价", body))
    checklist = [
        ("版面", "落实新品位置和退出席位"),
        ("设计", "核对实物与图文、价格和规格"),
        ("培训", "核原料、工艺与适用场景话术"),
        ("备货", "以销量预测和保质期核量，第二周按实际动销回调"),
        ("系统", "核对收银、扫码、外卖、会员及私域价格"),
        ("退场", "核对旧菜停售时点、库存与替代推荐"),
        ("预热", "核对物料时点和渠道承诺"),
        ("合规与资质", "逐项完成下方复核"),
    ]
    body = p("店长逐项登记责任人、截止日期和复核证据。")
    body += "".join(check(k + " · " + v) for k, v in checklist)
    body += sub(
        "合规红线",
        "".join(
            check(v)
            for v in [
                "核对过敏原标识、供应商资质与采购追溯材料",
                "核对食品安全作业步骤和出品设备到位情况",
                "核对收银、菜单与线上标价一致性",
            ]
        ),
    )
    body += sub(
        "延期机制",
        view(
            "发生任一红线问题先暂停",
            "情形|处置|批准",
            [
                ["原料或设备未到", "核对替补、复试及供货安排", "厨政复核，经营者批准延期"],
                ["资质或标识未核", "暂停上线并复查合规材料", "店长登记，经营者批准延期"],
                ["系统与实物不一致", "核对全部渠道并复测", "运营复核，经营者批准延期"],
            ],
        ),
    )
    body += note("店长验收实物、培训、供应和合规记录后再排上线。")
    pages.append(section(13, "第六步 · 上线备产", body, intro=f"建议从 {when(-7)} 起逐项验收。"))
    body = sub(
        "留、调、撤的复评条件",
        view(
            "上市后复评",
            "处置|判据|动作|本周新增动作",
            [
                ["留", "点击率高于 10% 且毛利率超过目标", "持续跟踪，复查退菜与客诉", "待取得复评窗口数据"],
                ["调", "仅一项达标", "只改一个变量并观察四周", "记录最后调整日期"],
                ["撤", "两项均未达或出现质量风险", "提请运营与经营者双签，同时准备补位", "未经批准不执行"],
            ],
        ),
    )
    body += cardset(
        [
            ("追踪指标", "核点击、毛利、退菜、客诉和剩菜。退菜超过 2%、客诉超过 0.5%、剩菜超过 20% 为待校准提醒。"),
            ("复盘记录", "分别留存菜品结果和规则修订意见，核对时令收官处置。"),
            ("责任追溯", "运营负责人记录原因、动作和复评日。未具名不计完成。"),
        ]
    )
    body += sub(
        "八个关键时点",
        chart.timeline(launch) + p("首周仅查执行。T+8 至 T+28 复评，改价、变更版位或话术后从最后一次调整重新起算四周。"),
    )
    roles = [
        ("体检表", "数据分析", "财务", "项目负责人"),
        ("任务书", "项目负责人", "采购与厨政", "经营者"),
        ("汰换名单", "数据分析", "厨政与财务", "店长"),
        ("需求单", "项目负责人", "厨政", "经营者"),
        ("候选清单", "菜单负责人", "采购", "项目负责人"),
        ("定版单", "厨政", "财务与前厅", "经营者"),
        ("备产清单", "店长", "运营", "经营者"),
        ("复盘报告", "运营", "数据分析", "撤菜由运营与经营者双签"),
    ]
    body += view(
        "项目推进表",
        "时点|动作|交付物|主责与批准",
        [
            [f"T{d} · {when(d)}" if d else f"T0 · {when(0)}", action, task, r + " → " + approval]
            for (d, action), (task, r, _, approval) in zip(chart.STEPS, roles)
        ],
    )
    body += sub("责任矩阵", view("建议分工，需落实到人", "交付物|执行|复核|批准", roles))
    body += sub(
        "待决策事项",
        view(
            "负责人签核表",
            "序号|事项|建议|依据|决策人|已拍板",
            [
                [1, "任务口径", "先核同口径基数", target, "经营者", "待签核"],
                [2, "席位配对", "核对承接和释放记录", slots, "经营者与厨政", "待签核"],
                [3, "档口与供应", "完成压力测试和三栏承诺", f"拟议候选 {len(entries)} 道", "厨政与采购", "待签核"],
                [4, "上市日期", "核对真实到货与验收时间", when(0), "经营者", "待签核"],
            ],
        ),
    )
    pages.append(section(14, "第七步 · 追踪迭代与项目总控", body))
    body = sub(
        "A · 数据补录",
        fill(
            "按实际记录填写",
            "序号|事项|补完后可核对|填写内容|责任人与截止",
            [
                [1, "成本版本与缺项", f"{len(rows) - cards_known} 道成本不全，核对适用日和单位", "", "财务 · T−49"],
                [2, "主料、味型与功能", "结构同质与替代关系", "", "厨政 · T−35"],
                [3, "档口及工时", "逐档口释放和新增分钟数", "", "厨政 · T−28"],
                [4, "供应与时令", "锁量、起订、断供替代、窗口收官", "", "采购 · T−21"],
                [5, "试评记录", "盲测人数、岗位、评分与复试", "", "店长 · T−14"],
            ],
            3,
        ),
    )
    body += "".join(
        check(v) for v in ["已核对销售、点菜和毛利的分母", "已核对成本适用期与模拟边界", "已核对本轮分档与历史口径差异"]
    )
    body += sub(
        "B · 市场洞察补充",
        fill(
            "填写渠道、日期与证据",
            "序号|事项|填写内容|责任人",
            [[i, k, "", "运营与采购"] for i, k in enumerate(inputs, 1)],
            2,
        ),
    )
    body += sub(
        "C · 口径与目标确认",
        fill(
            "正式签字另行留档",
            "序号|事项|确认内容|签字与日期",
            [
                [1, "结构检查范围", "全菜单或核心层须单独校准", ""],
                [2, "本店价格分档", price_note, ""],
                [3, "进出数量", slots, ""],
                [4, "增长与毛利目标", target + f" 单品线 {pct(threshold)}，全店目标 {pct(plan['storeMarginGoal'])}。", ""],
                [5, "T0 和验收安排", time, ""],
            ],
            3,
        ),
    )
    body += p("补录完成后可打印留存。")
    pages.append(section(15, "附件 · 人工判断与补录单", body))
    fields=[("观测基数",plan["baseline"]),("可比季度目标",plan["target"]),("拟退出席位",n_out),("已确认释放席位",seats)]
    for shift in sorted(set(plan["hours"])|set(plan["required"])):
        fields.append((" · ".join(shift)+" 释放 / 新增（分钟）",str(plan["hours"].get(shift,0))+" / "+str(plan["required"].get(shift,0))))
    for item in entries:
        fields.append((item["name"]+" 起订 / 预测", str(item.get("minimumOrder","—"))+str(item.get("orderUnit",""))+" / "+str(item.get("forecastQty","—"))+str(item.get("forecastUnit",""))))
    for rid,item in a.get("releases",{}).items():
        if isinstance(item,dict):
            fields.append((by_id[rid]["label"]+" · 申请释放", str(item.get("minutes","—"))+" 分钟 · "+("已核" if rid in plan["confirmed"] else "待核")))
            for field,role in (("operator","经营者"),("kitchen","厨政")):
                proof=item.get(field)
                if isinstance(proof,dict):
                    fields.append((role+"凭据",str(proof.get("evidence","—"))))
    f["_decision"]=dict(title="季度目标、席位与工时",fields=fields,note="。".join(plan["issues"]),
        groups=[["本轮复核池",[v["id"] for v in pool]],["已核实释放",plan["confirmed"]],["保护和观察",sorted(locked)],["拟退出规格",exits]],
        reasons={str(i):plan["flags"][r["id"]] for i,r in enumerate(rows)})
    doc = document(f, "菜单季度上新调改方案", time, pages, notes=notes)
    return doc.replace("</head>", STYLE + "</head>", 1)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--facts", required=True)
    cli.add_argument("--answers")
    cli.add_argument("--output", required=True)
    cli.add_argument("--archive-control", action="store_true", help="仅本次已授权的离线旧档模拟")
    args = cli.parse_args()
    try:
        f, a = load_inputs(args.facts, args.answers,args.archive_control)
        write_report(args.output, build(f, a))
    except (KeyError, TypeError, AttributeError, ArithmeticError, OSError, ValueError) as error:
        cli.exit(2, f"无法生成季度方案，请核对本次事实和计划。{error}\n")


if __name__ == "__main__":
    main()
