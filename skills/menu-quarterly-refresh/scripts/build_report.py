#!/usr/bin/env python3
"""Local single-store quarterly menu review and editable planning worksheet."""

import argparse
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
from report_ui import document, e, kpis, load_inputs, note, num, pct, section, sub, table, write_report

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
    s, rows = f["summary"], f["products"]
    by_id = plan["products"]
    threshold = plan["threshold"]
    exits, locked = plan["exits"], plan["locked"]
    pool = plan["pool"]
    entries = plan["candidates"]
    n_in = plan["planned"]
    n_out = len(exits) if "exits" in a else None
    simulated = a.get("testAssumptions") is True or f["mode"] == "simulation"
    draft = "测试假设 · 模拟方案，未签批" if simulated else "规划草案 · 未签批"
    quarter = plan["quarter"] or "计划季度待确认"
    launch = plan["launch"]

    def when(offset):
        return chart.timing(launch, offset)

    time = f"观测期 {f['start']} 至 {f['end']} · 计划期 {quarter} · T0 {when(0)}"
    cost_label = "配方模拟" if f["mode"] == "simulation" else "全量" if complete(s) else "可核子集"
    if s["profit"] is None:
        cost_label = "成本未覆盖"
    facts = (
        f"观测期 {s['skuCount']} 道，{n(s['orders'])} 桌、{n(s['people'])} 人。"
        f"结构营业额 {amount(s['revenue'])}，{cost_label}毛利额 {amount(s['profit'])}，毛利率 {pct(s['margin'])}。"
    )
    slots = (
        f"拟进 {n(n_in)} 道，拟出 {n(n_out)} 道。"
        if n_in is not None and n_out is not None
        else "一进一出的数量尚未确认。"
    )
    if n_in is not None and n_out is not None:
        slots += "数量相等，仍须核对档口与工时。" if n_in == n_out else "席位不守恒，先退回存量清算。"
    if simulated:
        slots = "模拟候选，非审批名单。" + slots
    issues = "、".join(plan["issues"]) or "仍须采购、厨政、财务和经营者逐项签核"
    sections = sorted(f["sections"], key=lambda r: -number(r["revenue"]))
    major = (
        f"「{sections[0]['name']}」有 {sections[0]['skuCount']} 道，贡献 "
        f"{amount(sections[0]['revenue'])}，占 {pct(divide(sections[0]['revenue'], s['revenue']))}。"
        if sections
        else "尚无可比板块。"
    )
    full = complete(s) and all(complete(r) for r in rows)
    graded = [r for r in rows if r.get("abc")]
    cc = [r for r in graded if r["abc"] == "CC"]
    qtext = f"已分档 {len(graded)} 道，其中 CC {len(cc)} 道。" if graded else "没有可用双维 ABC，不据此推断尾部规模。"
    clicks = [r for r in rows if r.get("penetration") is not None]
    candidates = [by_id[x] for x in exits]
    later = [r for r in pool if r["id"] not in exits]
    eight = plan["eight"]
    board = plan["board"]
    minimum = plan["minimum"]
    gaps = {r["name"]: r["skuCount"] - minimum[r["name"]] for r in sections if r["name"] in minimum}
    deficit = sorted([(d, k) for k, d in gaps.items() if d < 0])
    gap_label = (
        f"按八人桌参考值，「{deficit[0][1]}」差 {-deficit[0][0]} 道。"
        if deficit
        else "没有低于已核板块参考值的项目。"
        if gaps
        else "恰好八人桌的板块证据不足，不给缺口道数。"
    )

    def count_known(field):
        return sum(bool(r.get(field)) for r in rows)

    cards_known = sum(complete(r) for r in rows)

    def names(items):
        return "、".join(r["label"] for r in items) if items else "未筛出"

    pages = []
    body = kpis(
        [
            ("拟退出席位", n(n_out), "需逐道双确认"),
            ("拟新增席位", n(n_in), "计划数"),
            ("当前产品数", n(s["skuCount"]), "按规格分别计"),
            ("观测毛利率", pct(s.get("margin")), cost_label),
            ("复核候选", str(len(pool)), "已排除保护项"),
        ]
    )
    body += sub(
        "本季先核对三件事",
        cardset(
            [
                ("产品结构", major + gap_label),
                ("一进一出", slots),
                ("可核成本", f"{cards_known} 道可完整核算，收入覆盖 {pct(s['coverage'])}。"),
            ]
        ),
    )
    body += note("本文件用于本轮讨论。填写或勾选只改变本地视图，不构成批准，不保存到企业系统。", "warn")
    pages.append(section(1, "本季关键看板", body, intro=time + "。" + facts))
    body = sub(
        "三句话结论", p(major) + p(qtext + f" 在未列保护的菜品中，有 {len(pool)} 道满足至少一条复核条件。") + p(slots)
    )
    body += note(f"已计算范围 · {facts} 可核毛利以 {amount(s['coveredRevenue'])} 的收入为分母。")
    body += note("尚待人工核实 · " + issues + "。", "warn")
    pages.append(section(2, "执行摘要", body))

    def coverage(count):
        return f"{count}/{len(rows)} 道"

    data = [
        ["销售与成本", coverage(cards_known), f"计入 {n(s['rows'])} 行。缺成本仅保留销售，不能当作零成本。"],
        ["去重点击率", coverage(len(clicks)), f"以 {n(s['orders'])} 桌为分母，同桌多份只计一次。"],
        ["营业额 × 毛利额 ABC", coverage(len(graded)), qtext + " 统一采用共用事实的双维分档。"],
        ["主食材", coverage(count_known("ingredient")), "缺项由厨政确认，不按名称猜测。"],
        ["味型", coverage(count_known("flavor")), "同主料不能证明同味型。"],
        ["恰好八人桌", n(eight.get("orders")) + " 桌", gap_label],
        ["档口与工时", f"{len(plan['confirmed'])} 项提供释放记录", "只在同档口内对照，未知不算释放。"],
        ["本店价格带", "已提供分档" if plan["price_bands"] else "待确认", "诊断的十元档不直接用于季度判断。"],
        ["保护边界", f"{len(locked)} 道已锁定", "帅、经营者保护和特殊角色均从复核池移除。"],
    ]
    body = sub("判据可算性", view("数据体检", "判据|可算性|说明与处置", data))
    body += note("先补附件 A 的成本、工时与经营角色，再在附件 C 核对范围、价格带和进出道数。")
    pages.append(section(3, "第零步 · 数据体检", body))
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

    target = (
        f"{metric}由 {display(baseline)} 按 {pct(plan['growth'])} 测算至 {display(plan['target'])}。"
        if plan["target"] is not None
        else "缺同口径基数或目标，不以零增长代替。"
    )
    if simulated:
        target = "测试假设 · " + target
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
    body += sub("本季任务书", p(target + f" 毛利目标 {pct(threshold)}。" + slots))
    body += note("判停检查 · " + issues + "。不能单用大小桌绝对道数差证明上新需求。", "warn")
    pages.append(section(4, "第一步 · 季度定题", body, intro="市场判断、目标和上市时间只使用本次提供的信息。"))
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
    sparse = [r for r in rows if r["id"] not in locked and r.get("daily") is not None and 0 < r["daily"] < 1]
    body += sub(
        "五维判定结果",
        view(
            "各维可能交叠，不相加",
            "维度|视角|本店结果|判出",
            [
                ["点单", "点击率小于 3% 的筛查假设", coverage(len(clicks)), names(low) if clicks else "缺桌数"],
                ["毛利", "低于可比全店毛利率", pct(s.get("margin")), names(thin) if full else "全店成本不全"],
                [
                    "销量",
                    "正日销不足一份",
                    f"{len(sparse)} 道" if all(r.get("daily") is not None for r in rows) else "日销覆盖不全",
                    names(sparse) if sparse or all(r.get("daily") is not None for r in rows) else "缺少完整营业日",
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
    body += note("筛查结果不等于退出决定。先锁定招牌、情感资产和场景用菜，再与厨政核对释放工时。")
    pages.append(section(5, "第二步 · 存量清算与两套尺子对账", body))

    def exit_rows(items, empty):
        data = []
        for r in items:
            rid = r["id"]
            codes = plan["flags"][rid]
            record = a.get("releases", {}).get(rid, {})
            data.append(
                [
                    r["label"],
                    r.get("section"),
                    pct(r.get("penetration")),
                    pct(r.get("margin")),
                    num(r["qty"]),
                    contribution(r, s),
                    "、".join(codes) or "本次指定复核",
                    record.get("successor") or "承接待核",
                    f"同店营业额 {amount(r['revenue'])}，复核分 {pct(plan['scores'].get(rid))}。"
                    + (
                        "模拟释放，未签核"
                        if simulated and rid in plan["confirmed"]
                        else "已提供释放记录，待签核"
                        if rid in plan["confirmed"]
                        else "未核定释放工时"
                    ),
                ]
            )
        return data or [[empty, "—", "—", "—", "—", "—", "尚无合格名单", "待核", "先核对单品证据与人工意见"]]

    retirement_headers = "菜名|板块|点击率|毛利率|观测销量|毛利额|命中判据|承接菜|退出理由"
    body = sub(
        "汰换优先级排序",
        chart.ranking(plan)
        + p("按点击率、毛利额、毛利率的弱势排名分别取 40%、30%、30%。分数越高越先复核。权重是试算假设，缺数据不打分。"),
    )
    body += sub(
        "本季执行名单 · 待双确认",
        view("本轮提出的退出席位", retirement_headers, exit_rows(candidates, "本季暂无已提名菜品")),
    )
    body += sub("后续季度备选", view("按优先级复核，不视为已批准", retirement_headers, exit_rows(later, "没有其他候选")))
    body += check("经营者已核对战略与保护属性") + check("厨政已逐菜核实可释放的档口与工时")
    pages.append(section(6, "第二步 · 汰换名单与分批执行", body))

    alternatives = {r["id"] for r in pool}
    samples = [
        simulation(rows, set(), full),
        simulation(rows, set(exits), full) if exits else None,
        simulation(rows, alternatives, full) if alternatives else None,
    ]
    body = sub("复算闸门对比", chart.comparison(samples))
    compare = []
    for i, (name, fmt, hint) in enumerate(
        [
            ("产品道数", n, "腾位后须等量补回"),
            ("原 CC 道数", n, "保留原分类，不重划"),
            ("毛利率", pct, "同范围检查下降风险"),
        ]
    ):
        compare.append([name, *[fmt(v[i]) if v else "未测算" for v in samples], hint])
    body += view("只剔除原有菜品的静态测试", "指标|调整前|本季拟出|全池压力测试|向好方向", compare, [1, 2, 3])
    alarm = "缺退出名单或完整毛利依据，无法核对比率变化。"
    if samples[1] and samples[1][2] is not None and samples[0][2] is not None:
        change = (samples[1][2] - samples[0][2]) * 100
        alarm = f"静态毛利率变化 {num(change)} 个百分点。" + (
            "比率下降，需回头核对承接。" if change < 0 else "比率未下降，仍需复查流失金额。"
        )
    body += "<h4>报警核验结果</h4>" + p(alarm + "未计新菜销量与顾客转点，不代表节省额。负值见表，图中不画负长度。")
    guard = []
    for rid in sorted(locked):
        r = by_id[rid]
        reason = "现有帅" if rid == plan["champion"] else plan["exemptions"].get(rid, "保护菜")
        guard.append([reason, r["label"], f"点击率 {pct(r.get('penetration'))}", "本次明确保护，不纳入复核或压力测试"])
    guard.extend(
        [
            ["情感资产", "经营者补录", "不得按销量推断", "品牌记忆须经营者本人核对"],
            ["礼节与引流", "特殊角色待核", "单维低值不能定性", "核对宴请用途和人群入口"],
            ["成本不全", coverage(len(rows) - cards_known), "剔除毛利评分", "不凭子集毛利作撤菜决定"],
        ]
    )
    body += sub("不可动清单与豁免项", view("保护名单和人工边界", "类别|菜品|数据|保护依据", guard))
    body += sub(
        "上限与分批原因",
        cardset(
            [
                ("可承受上限", "每季 3 道，大于 60 个 SKU 时 5 道，仅为讨论假设，须由本店校准。"),
                ("释放条件", f"提出 {n(n_out)} 道，{len(plan['confirmed'])} 道有经营者及厨政记录。"),
                ("后续复查", f"{len(later)} 道保留复核证据，未分派未来季度。"),
            ]
        ),
    )
    pages.append(section(7, "第二步 · 静态复算与不可动清单", body))
    body = sub(
        "板块实际道数和建议最少道数",
        chart.sections(sections, minimum)
        + p(f"样本为恰好八人的 {n(eight.get('orders'))} 桌。以各板块桌均道数乘 5 向上取整，仅作结构参考。缺样本不外推。"),
    )
    proposed = Counter(c.get("section") for c in entries)
    leaving = Counter(r.get("section") for r in candidates)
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
            "极低毛利按全店毛利率的七成作试算，缺全量成本时不判",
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
            price_rows or [["待提供本店边界", "—", "—", "未设", "不能判定空带", "请经营者按实际价格区间分档"]],
            [1, 2],
        ),
    )
    body += note("板块差额和价格空档用于提出问题。先核客群与点菜证据，不按缺口数直接开发菜品。")
    pages.append(section(8, "第二步 · 板块收支与结构目标", body))
    unlock = []
    for i in range(max(len(candidates), len(entries), n_in or 0)):
        old = candidates[i] if i < len(candidates) else {}
        new = entries[i] if i < len(entries) else {}
        unlock.append(
            [
                i + 1,
                old.get("label", "退出待定"),
                old.get("section"),
                amount(old.get("revenue")),
                amount(old.get("profit")),
                "→",
                "补 1 道" if new else "待配对",
                new.get("section"),
                "店长提议，经营者批准",
            ]
        )
    body = sub(
        "席位守恒表",
        view(
            "填入侧只列板块方向与道数",
            "序号|拟放出|原板块|让出营业额|让出毛利额|方向|拟填入|落位板块|主责与批准",
            unlock or [["待定", "先确认退出范围", "待核", "—", "—", "→", "待确认数量", "待定", "店长与经营者"]],
        ),
    )
    body += sub(
        "步骤纪律",
        view(
            "本页暂不决定",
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
    body += note(slots + "填入方向仅是占位。未拿到确认前不执行菜单变更。", "warn")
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
            "不要把未识别当成缺少",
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
                    "核对同质度，不能按菜名补全",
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
    for station in stations:
        old, new = plan["hours"].get(station), plan["required"].get(station)
        flag = "缺同档口记录" if old is None or new is None else "工时不足" if new > old else "分钟数可覆盖，仍需厨政核实"
        workloads.append([station, flag, f"释放 {num(old)} 分钟，新增 {num(new)} 分钟", "核峰值与设备，不能跨档口冲抵"])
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
            ("高工时风险", "高峰时长增幅 15% 只作试算提醒，需本店实测。"),
            ("可释放工时", f"收到 {len(plan['hours'])} 个档口的释放记录，不代表已签批。"),
            ("跨季分批", f"待复核 {len(later)} 道，保留原名单依据，逐期复评。"),
        ]
    )
    body += note("判停检查 · 工时、设备或高峰承载未证实时，候选保留为方向，不提前排产。", "warn")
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
        name = ("模拟 · " if simulated else "") + c["name"]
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
            if not forecast or moq is None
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
        "候选方向 · 模拟预估" if simulated else "候选方向 · 预估",
        view(
            "仅讨论方向，全新菜为高不确定性预估",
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
    body += note("判停检查 · 缺供应三栏、时令或结构核验时不能定版。全新菜超过一半时先复查改版与回归。", "warn")
    pages.append(section(11, "第四步 · 候选择菜", body, intro="未列入拟上新清单的方向不补造菜名、毛利或时令。"))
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
            "价格测算不代表已批准售价",
            "候选|成本锚下限|市场锚区间|价值锚取位|尾数风格",
            price_rows or [["候选未定", "缺单份成本或目标", "补同渠道三家可比样本", "顾客价值待核", "观察现有菜单"]],
        ),
    )
    body += p(
        f"成本锚下限按单份成本除以（1 − 目标毛利率）计算。目标 {pct(threshold)}。"
        "若成本底线超出市场区间，回到配方、份量或原料环节，不硬定价。"
    )
    body += sub(
        "卖点话术与试评",
        view(
            "原料、工艺、份量、场景、故事、视觉、限定中选择可核实的一项",
            "候选|话术初稿|类型|可验证性核验点",
            pitches or [["候选未定", "不编造卖点", "待定", "盲测与证明材料待提交"]],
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
    body = p("每项由店长登记责任人、截止日期和复核证据。复选框仅供本地核查，未签批不表示已经完成。")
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
    body += note("当前只形成备产核对清单。未完成实物、培训、供应和合规记录前，不建议执行上线。", "warn")
    pages.append(section(13, "第六步 · 上线备产", body, intro=f"建议从 {when(-7)} 起逐项验收。"))
    body = sub(
        "留、调、撤的复评条件",
        view(
            "上线后再核，以下没有计划季度实测值",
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
            "仅列建议，不预先代签",
            "序号|事项|建议|依据|决策人|已拍板",
            [
                [1, "任务口径", "先核同口径基数", target, "经营者", "待签核"],
                [2, "席位配对", "核对承接和释放记录", slots, "经营者与厨政", "待签核"],
                [3, "档口与供应", "完成压力测试和三栏承诺", f"拟议候选 {len(entries)} 道", "厨政与采购", "待签核"],
                [4, "上市日期", "核对真实到货与验收时间", when(0), "经营者", "待签核"],
            ],
        ),
    )
    body += note("经营者负责最终价格、延期和菜单去留。分析只提供证据与模拟，不代替签字或执行。")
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
                [4, "增长与毛利目标", target + f" 毛利率 {pct(threshold)}。", ""],
                [5, "T0 和验收安排", time, ""],
            ],
            3,
        ),
    )
    body += p("同一事项只在本页补录一次。输入与勾选仅在当前页面保留，关闭前可打印留存。正式签核以经营者原始记录为准。")
    pages.append(section(15, "附件 · 人工判断与补录单", body))
    doc = document(f, "菜单季度上新调改方案", time, pages, status=draft)
    return doc.replace("</head>", STYLE + "</head>", 1)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--facts", required=True)
    cli.add_argument("--answers")
    cli.add_argument("--output", required=True)
    args = cli.parse_args()
    try:
        f, a = load_inputs(args.facts, args.answers)
        write_report(args.output, build(f, a))
    except (KeyError, TypeError, AttributeError, ArithmeticError, OSError, ValueError) as error:
        cli.exit(2, f"无法生成季度方案，请核对本次事实和计划。{error}\n")


if __name__ == "__main__":
    main()
