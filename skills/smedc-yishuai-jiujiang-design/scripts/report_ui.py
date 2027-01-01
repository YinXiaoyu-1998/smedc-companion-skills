"""Standalone offline reporting primitives. Business text is always passed as text."""

import base64
import hashlib
from html import escape
import json
from pathlib import Path
import re
import os
from decimal import Decimal, ROUND_HALF_UP


class TraceValue(str):
    """An explicit reference to a quantity, distinct from its formatted text."""
    def __new__(cls,value,key):
        obj = str.__new__(cls,str(value))
        obj.key = key
        return obj


def linked(value, key):
    if value is None or str(value) in ("—", "", "待确认", "待核"):
        return value
    return TraceValue(value, key)


def detail_link(product, value, field="product"):
    index = product.get("_traceIndex")
    return linked(value, f"{field}:{index}") if index is not None else value


def e(value):
    if isinstance(value, TraceValue):
        return f'<button type="button" data-trace="{escape(value.key,quote=True)}">{escape(str(value))}</button>'
    return escape("—" if value is None else str(value), quote=True)


def num(x, digits=1):
    if x is None or x == "":
        return "—"
    v = Decimal(str(x))
    if not v.is_finite():
        raise ValueError("数值必须有限")
    return f"{v.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP):,.{digits}f}"


def pct(x):
    return num(Decimal(str(x)) * 100) + "%" if x is not None else "—"


def money(x):
    return num(x, 2)


def table(headers, rows, *, caption="", numeric=()):
    def cell(tag, i, v):
        style = ' class="num"' if i in numeric else ""
        if tag == "td" and i in numeric:
            match = re.match(r"^[¥￥]?([+-]?[0-9][0-9,]*(?:[.][0-9]+)?)", str(v))
            if match:
                style += ' data-value="' + match[1].replace(",", "") + '"'
        return f"<{tag}{style}>{e(v)}</{tag}>"

    label = f"<caption>{e(caption)}</caption>" if caption else ""
    head = "".join(cell("th", i, v) for i, v in enumerate(headers))
    def cells(row):
        source=next((x for x in row if isinstance(x,TraceValue) and ":" in x.key),None)
        for i,v in enumerate(row):
            if source and not isinstance(v,TraceValue) and i in numeric:
                kind,index=source.key.split(":",1)
                field={"日销":"daily","销量":"qty","观测销量":"qty","结构营业额":"amount","毛利率":"earn",
                       "毛利额":"earn","点击率":"click","点单桌数":"click","单价":"amount"}.get(headers[i])
                if field and kind in ("product","review","daily","qty","amount","earn","click","grade"):
                    v=linked(v,field+":"+index)
                elif kind in ("group","section","band","team","meal"):
                    v=linked(v,source.key)
            yield cell("td",i,v)
    content = "".join("<tr>" + "".join(cells(row)) + "</tr>" for row in rows)
    empty = f'<tr><td colspan="{len(headers)}">本期没有可展示的记录</td></tr>'
    return (
        f'<div class="tab" role="region" aria-label="{e(caption or headers[0])}" tabindex="0">'
        f"<table>{label}<thead><tr>{head}</tr></thead><tbody>{content or empty}</tbody></table></div>"
    )


def section(index, title, body, *, intro=""):
    lead = f'<p class="lead">{e(intro)}</p>' if intro else ""
    return f'<section id="p{int(index)}"><h2><b>{int(index):02}</b>{e(title)}</h2>{lead}{body}</section>'


def sub(title, body):
    return f"<h3>{e(title)}</h3>{body}"


KPI_LINKS = {
    "有效堂食订单":"orders", "有效桌数":"orders", "结构营业额":"revenue", "菜品营业额":"revenue",
    "配方模拟毛利率":"margin","可核毛利率":"margin","可核毛利额":"profit","配方模拟毛利额":"profit",
    "桌均点菜道数":"avgDishes","人均消费":"perPerson","分析规格":"skuCount","有效规格":"skuCount",
    "认知产品":"recognitionCount","CC 道数":"cc","双 C":"cc","拟退出":"decision",
    "单品达标线":"decision","可释放席位":"decision","拟新增席位":"decision","拟退出席位":"decision",
    "复核候选":"decision","点单最高":"decision"
}


def kpis(items):
    return (
        '<div class="kpis">'
        + "".join(
            f"<div><span>{e(t)}</span><strong>{e(linked(v,KPI_LINKS[t]) if t in KPI_LINKS else v)}</strong><small>{e(rest[0]) if rest else ''}</small></div>"
            for t, v, *rest in items
        )
        + "</div>"
    )


def note(text, kind="info"):
    color = kind if kind in ("good", "warn", "info") else "info"
    return f'<p class="note {color}">{e(text)}</p>'


def bars(title, items, *, unit="", digits=1):
    items = list(items)
    values = [float(v or 0) for _, v in items]
    low, high = min([0] + values), max([0] + values)
    scale = 325 / (high - low or 1)
    zero = 195 - low * scale
    parts = []
    for i, (label, v) in enumerate(items):
        y = 19 + 31 * i
        x = values[i] * scale
        val = "—" if v is None else num(v, digits) + unit
        parts.append(
            f'<g><title>{e(label)} · {e(val)}</title><text x="4" y="{y}">{e(str(label)[:12])}{"…" if len(str(label)) > 12 else ""}</text>'
            f'<rect x="{min(zero, zero + x):.2f}" y="{y - 12}" width="{abs(x):.2f}" height="14" rx="3" fill="{"#15766b" if x >= 0 else "#b44d37"}"/>'
            f'<text x="656" y="{y}" text-anchor="end">{e(val)}</text></g>'
        )
    return (
        f'<figure><figcaption>{e(title)}</figcaption><div class="plot"><svg viewBox="0 0 660 {max(1, len(items)) * 31 + 4}" '
        f'role="img" aria-label="{e(title)}" xmlns="http://www.w3.org/2000/svg">'
        + ("".join(parts) or '<text x="4" y="20">暂无可比数据</text>')
        + "</svg></div></figure>"
    )


def _invalid(v):
    raise ValueError("非法数字 " + v)


def load_inputs(facts_path, answers_path=None, archive_control=False):
    def read(path):
        obj = json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=_invalid)
        if not isinstance(obj, dict):
            raise ValueError("应为 JSON 对象")
        return obj

    if Path(facts_path).is_symlink():
        raise ValueError("请选择准备程序生成的本地事实")
    f = read(facts_path)
    if f.get("version") != 1 or not all(
        k in f for k in ("summary", "products", "store", "start", "end", "mode")
    ):
        raise ValueError("请重新准备菜单事实 v1")
    manifest = Path(facts_path).with_name("manifest.json")
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("请使用本轮完整交接目录。外部 POS 可在本地重新准备")
    receipt = read(manifest)
    scope = receipt.get("scope")
    fields = ("enterprise", "store", "start", "end", "source")
    with Path(facts_path).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if (
        not isinstance(scope, dict)
        or f.get("source") not in ("smedc", "pos")
        or f.get("rulesVersion") not in {"menu-facts.v2", "menu-facts.v3"}
        or not f.get("fingerprint")
        or any(not f.get(k) or scope.get(k) != f[k] for k in fields)
        or any(receipt.get(k) != f.get(k) for k in (
            "version", "mode", "fingerprint", "source", "rulesVersion", "authorizationScope", "storeScope"
        ))
        or not isinstance(receipt.get("files"), dict)
        or receipt["files"].get(Path(facts_path).name) != digest
    ):
        raise ValueError("菜单事实与交接清单不一致，停止生成")
    comparison = (archive_control and scope.get("legacyControl") is True and f.get("archiveComparison") is True
                  and not any(f.get(k) or scope.get(k) for k in ("authorizationScope","storeScope"))
                  and f.get("traceHash") and f["mode"] == "simulation")
    if archive_control and not comparison:
        raise ValueError("只有明确授权的隔离归档模拟可按旧快照对照")
    if f["source"] == "smedc" and not comparison and any(
        not re.fullmatch("[a-f0-9]{64}", f.get(k) or "") or scope.get(k) != f[k]
        for k in ("authorizationScope", "storeScope")
    ):
        raise ValueError("请重新领取本账号、本门店的关联资料")
    a = read(answers_path) if answers_path else {}
    servings = a.get("comparableServings", {})
    if not isinstance(servings, dict) or not servings.keys() <= {p["id"] for p in f["products"]}:
        raise ValueError("请按本店已确认的规格填写可比份数依据")
    for row in f["products"]:
        if row["id"] in servings:
            evidence = servings[row["id"]]
            unit = row.get("unit")
            if not isinstance(evidence, str) or not evidence.strip() or unit not in ("个", "只", "件", "碗", "盘", "笼", "串", "杯", "块", "套"):
                raise ValueError("仅可按有一件对应一份依据的计件规格比较")
            row["comparableServing"] = True
            f.setdefault("warnings", []).append(f"「{row['label']}」每{unit}对应一份，依据为{evidence}。")
    if a.get("testAssumptions") is True:
        f["testAssumptions"] = True
    for key in ("enterprise","store","start","end","fingerprint"):
        if a and a.get(key) != f.get(key):
            raise ValueError("经营回答须绑定本次企业、门店、期间及事实指纹")
    assessment = a.get("assessment")
    if assessment is not None:
        if not isinstance(assessment,dict) or set(assessment) - {"judgment","action","productIds","basis"}:
            raise ValueError("经营分析请提供判断、动作及本店依据")
        ids = assessment.get("productIds", [])
        known = {p["id"] for p in f["products"]}
        if not isinstance(ids,list) or any(not isinstance(i,str) or i not in known for i in ids):
            raise ValueError("经营判断引用了本次资料以外的产品")
        for key in ("judgment","action","basis"):
            text = assessment.get(key, "")
            if not isinstance(text,str) or len(text)>600:
                raise ValueError("经营判断请使用简明文本")
        f["assessment"] = assessment
    from trace_graph import read_index
    read_index(facts_path,f,receipt)
    if "_trace" in f:
        for i,product in enumerate(f["products"]):
            product["_traceIndex"]=i
        f["_targets"]={label:a[k] for k,label in (("threshold","单品毛利率线（比例）"),("growth","增长率（比例）"),
                       ("growthMetric","增长指标"),("storeMarginGoal","全店目标毛利率（比例）"),("quarter","计划季度"))
                       if k in a}
        if a.get("testAssumptions"):
            f["_targets"]["来源"]="本轮模拟参数"
    return f, a


def write_report(output, html):
    p = Path(output)
    if p.suffix.lower() != ".html":
        raise ValueError("请指定新的 HTML 文件")
    p.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        out.write(html)


def unit_label(row, key="qty"):
    if row.get(key) is None:
        return "—"
    return f"{num(row[key])} {row.get('unit') or '单位'}"


def unit_price(row):
    if row.get("price") is None:
        return "—"
    return money(row["price"]) + " 元" + ("/" + row["unit"] if row.get("unit") else "")


def comparable_serving(row):
    """Only count portions or explicitly normalized piece units as servings."""
    return row.get("unit") in ("份", "1份") or row.get("comparableServing") is True


def capacity_samples(facts):
    # Do not invent a global eight-person opportunity for a daypart-only menu.
    if "sectionSamples" not in facts:
        return None
    result = {}
    for row in facts["sectionSamples"]:
        # Empty dayparts outside a verified roster give no evidence of availability.
        if not row.get("available") and row.get("demandOrders") == 0:
            continue
        name = row["name"]
        if name in result:
            result[name] = {"status":"mixed"}
        else:
            result[name] = row
    return result


def segment_actions(facts):
    samples = [row for row in facts.get("sectionSamples", []) if row.get("segment") and row.get("orders")]
    if not samples:
        return ""
    leaders = {}
    for r in sorted(samples, key=lambda x: -(x.get("demandOrders") or 0)):
        if r.get("demandOrders"):
            leaders.setdefault(r["segment"], r)
    if not leaders:
        return ""
    return note("".join(
        f"{k}优先保障「{r['name']}」，{r['demandOrders']:,} 桌点过，点击率 {num(Decimal(str(r['penetration']))*100,2)}%。"
        for k, r in leaders.items() if r.get("penetration") is not None
    ))


def audit_card(facts, notes):
    s = facts["summary"]
    desc = (f"按 {facts.get('costDate') or '指定日期'} 的门店配方模拟历史销售" if facts.get("mode")=="simulation"
            else "本轮 POS 资料" if facts.get("mode")=="pos"
            else "按行分别选取最近的菜单和适用配方" if facts.get("menuAnalysisVersion")==3
            else "按营业日选取历史观测")
    info = [
        facts.get("scope"), desc,
        f"原始品项 {num(s.get('rawRows'),0)} 行，入选 {num(s.get('rows'),0)} 行。"
        f"折前结构营业额 {money(s.get('revenue'))} 元，可核算营业额 {money(s.get('coveredRevenue'))} 元，收入覆盖率 {pct(s.get('coverage'))}。",
        f"头单菜品收入 {money(s.get('orderIncome'))} 元，入选行品项收入 {money(s.get('itemIncome'))} 元。" if s.get("orderIncome") is not None else "",
        "点击率按同范围去重桌数计算。毛利按可核算销售额减对应配方成本计算，双维 ABC 只使用成本完整的规格。",
    ]
    if s.get("orders") is not None:
        empty = s.get("emptyOrders", sum(not row for row in facts.get("baskets") or []))
        info.append(f"有效 {num(s['orders'],0)} 桌，其中无入选品项 {empty} 桌，套餐属性待核 {num(s.get('unverifiedPackages'),0)} 桌。")
    if "peopleOrders" in s:
        info.append(f"人数可核 {num(s['peopleOrders'],0)} 桌，共 {num(s.get('people'),0)} 人，对应收入 {money(s.get('peopleIncome'))} 元。")
    if s.get("unverifiedPeopleOrders"):
        info.append(f"人均剔除 {s['unverifiedPeopleOrders']} 桌，原记 {num(s.get('unverifiedPeopleOriginal'),0)} 人，对应菜品收入 {money(s.get('unverifiedPeopleIncome'))} 元。桌数与销售保留。")
    if s.get("coveredRevenue") is not None:
        info.append(f"仅缺成本的折前结构额 {money(Decimal(str(s['revenue']))-Decimal(str(s['coveredRevenue'])))} 元。")
    if s.get("coveredIncome") is not None and s.get("itemIncome") is not None:
        info.append(f"仅缺成本的品项收入 {money(Decimal(str(s['itemIncome']))-Decimal(str(s['coveredIncome'])))} 元。")
    for row in facts.get("recognitionProducts",[]):
        if len(row.get("members",[])) > 1:
            info.append(f"认知菜「{row['label']}」按订单并集统计，规格 { '、'.join(row['memberSkus']) }。")
    roles = {}
    for row in facts["products"]:
        source = []
        if row.get("ingredient"):
            source.append("主料 " + str(row["ingredient"]))
        if row.get("preparationTime"):
            source.append("菜单制作时间 " + str(row["preparationTime"]))
        if row.get("unitConversion"):
            conversion = row["unitConversion"]
            source.append(f"1 {conversion['from']} = {conversion['factor']} {conversion['to']}（{conversion['evidence']}）")
        if source:
            info.append(f"「{row['label']}」 · SKU {row.get('sku') or row['id']} · " + "，".join(source))
        if row.get("roleBasis"):
            basis = "经营者指定" if row["roleBasis"] == "operator" else "Agent 判断"
            roles.setdefault((basis, row.get("roleEvidence")), []).append(row["label"])
    for (basis, reason), labels in roles.items():
        info.append(f"{basis}纳入核心产品 · {'、'.join(labels)}。{reason or ''}")
    if facts.get("testAssumptions"):
        info.append("测试假设涉及本轮输入的目标、角色或计划参数。")
    info.extend([facts.get("assessment",{}).get("basis"),*notes,*facts.get("warnings",[])])
    info.extend(f"{x['name']} · {x.get('segment') or '全天'}：{num(x.get('demandOrders'),0)} / {num(x.get('orders'),0)} 桌，八人样本 {num(x.get('eightOrders'),0)} 桌，"
        + {"unknown":"可点范围待核","unstable":"移除单桌后结论有变化","confirmed":"样本适用"}.get(x.get("status"),"分餐段复核")
        for x in facts.get("sectionSamples",[]) if x.get("demandOrders") or x.get("available"))
    lines = "".join(f"<li>{e(v)}</li>" for v in dict.fromkeys(info) if v)
    details = "".join(
        f"<li><div><b>{e(r.get('label'))}</b> · {e(r['reason'])}<br><small>{e(r['impact'])}"
        f" · SKU {e(r.get('sku'))}</small></div>"
        f"<span>{e(r['rows'])} 行 · {e(unit_label(r))}<br>折前 {money(r.get('sales'))} 元（{pct(r.get('salesShare'))}）"
        f" · 品项收入 {money(r.get('income'))} 元（{pct(r.get('incomeShare'))}）</span></li>"
        for r in facts.get("exclusions",[])
    )
    return ('<details><summary>数据口径与排除范围</summary><ul>' + lines + '</ul>'
        + ('<div class="audit"><ul>' + details + '</ul></div>' if details else "") + '</details>')


def narrative(text,facts):
    """Render declared metric references. Literal dates and product names stay text."""
    out=[]
    start=0
    allowed={"revenue","orders","margin","profit","perPerson","coverage","rows","skuCount","avgDishes"}
    for match in re.finditer(r"\[\[([a-zA-Z]+)(?:[.]([a-zA-Z0-9_-]+))?\]\]",text):
        out.append(e(text[start:match.start()]))
        field,pid=match.groups()
        if field in ("teamLink","teamOrders") and pid and pid.isdecimal():
            teams=facts.get("_decision",{}).get("teams",[])
            if int(pid)>=len(teams):
                raise ValueError("引用了未知帅将组合")
            t=teams[int(pid)]
            out.append(e(linked(pct(t["link"]) if field=="teamLink" else num(t["both"],0),"team:"+pid)))
            start=match.end()
            continue
        if pid:
            p=next((r for r in facts["products"] if r["id"]==pid),None)
            if not p or field not in {"qty","orders","revenue","margin","profit","daily","penetration","cost"}:
                raise ValueError("正文引用的指标或规格无效")
            value=p.get(field)
            key={"qty":"qty","orders":"click","revenue":"amount","margin":"earn","profit":"earn","daily":"daily","penetration":"click","cost":"cost"}[field]
        else:
            if field not in allowed:
                raise ValueError("正文引用的汇总指标无效")
            value=facts["summary"].get(field)
        if value is None:
            raise ValueError("正文所需的指标暂无可用值")
        txt= pct(value) if field in ("margin","penetration","coverage") else money(value) if field in ("revenue","profit","perPerson","cost") else num(value,0 if field in ("orders","rows","skuCount") else 2)
        out.append(e(detail_link(p,txt,key) if pid else linked(txt,field)))
        start=match.end()
    if "[[" in text[start:] or "]]" in text[start:]:
        raise ValueError("正文数字引用格式无效")
    out.append(e(text[start:]))
    return "".join(out)


def document(facts, title, subtitle, sections, *, notes=()):
    assets = Path(__file__).resolve().parent.parent / "assets"
    css = (assets / "report.css").read_text(encoding="utf-8")
    js = (assets / "report.js").read_text(encoding="utf-8")
    logo = base64.b64encode((assets / "smedc-seahorse.png").read_bytes()).decode()
    from trace_graph import assets as trace_assets
    extra_css,extra_js,panel=trace_assets(facts)
    css+=extra_css
    js+=extra_js
    digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
    body = "".join(sections)
    anchors = re.findall(r'<section id="(p[0-9]+)"><h2><b>([0-9]+)</b>(.*?)</h2>', body)
    nav = "".join(f'<a href="#{key}"><small>{idx}</small>{text}</a>' for key, idx, text in anchors)
    assessment = facts.get("assessment",{})
    judgment = assessment.get("judgment") or subtitle
    action = '<div class="note good">'+narrative(assessment["action"],facts)+'</div>' if assessment.get("action") else ""
    judgment_html=narrative(judgment,facts) if assessment.get("judgment") else e(judgment)
    if not panel:
        judgment_html=escape(str(judgment))
        action=note(assessment["action"], "good") if assessment.get("action") else ""
        body=re.sub(r'<button type="button" data-trace="[^"]*">([^<]*)</button>',r"\1",body)
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'">
<title>{e(facts["store"])} · {e(title)}</title><style>{css}</style></head><body>
<div class="frame"><aside><a href="#top" class="brand"><img alt="" src="data:image/png;base64,{logo}">企业智脑 <small>SMEDC</small></a>
<nav aria-label="分析章节">{nav}<a href="#quality">数据口径与排除范围</a></nav></aside>
<main id="top"><header><div class="meta">{e(facts["enterprise"])}　/　{e(facts["store"])}　 ·　{e(facts["start"])} 至 {e(facts["end"])}</div>
<h1>{e(title)}</h1><p class="subtitle">{judgment_html}</p>{action}</header>{panel}{body}
<footer id="quality">{audit_card(facts,notes)}
<p class="muted">企业智脑（SMEDC）　·　菜单经营分析　　 <a href="#top">返回开头 ↑</a></p></footer></main></div>
<script>{js}</script></body></html>"""
