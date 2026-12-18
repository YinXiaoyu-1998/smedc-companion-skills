"""Standalone offline reporting primitives. Business text is always passed as text."""

import base64
import hashlib
from html import escape
import json
from pathlib import Path
import re
from decimal import Decimal, ROUND_HALF_UP


def e(value):
    return escape("待核" if value is None else str(value), quote=True)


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
        return f"<{tag}{style}>{e(v)}</{tag}>"

    label = f"<caption>{e(caption)}</caption>" if caption else ""
    head = "".join(cell("th", i, v) for i, v in enumerate(headers))
    content = "".join("<tr>" + "".join(cell("td", i, v) for i, v in enumerate(row)) + "</tr>" for row in rows)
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


def kpis(items):
    return (
        '<div class="kpis">'
        + "".join(
            f"<div><span>{e(t)}</span><strong>{e(v)}</strong><small>{e(rest[0]) if rest else ''}</small></div>"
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


def load_inputs(facts_path, answers_path=None):
    def read(path):
        obj = json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=_invalid)
        if not isinstance(obj, dict):
            raise ValueError("应为 JSON 对象")
        return obj

    f = read(facts_path)
    if f.get("version") != 1 or not all(
        k in f for k in ("summary", "products", "store", "start", "end", "mode")
    ):
        raise ValueError("请重新准备菜单事实 v1")
    manifest = Path(facts_path).with_name("manifest.json")
    if manifest.is_file():
        receipt = read(manifest)
        if (
            receipt.get("fingerprint") != f.get("fingerprint")
            or receipt.get("files", {}).get(Path(facts_path).name)
            != hashlib.file_digest(Path(facts_path).open("rb"), "sha256").hexdigest()
        ):
            raise ValueError("菜单事实与交接清单不一致，停止生成")
    a = read(answers_path) if answers_path else {}
    if a and a.get("testAssumptions") is True:
        f["testAssumptions"] = True
    if any(a[k] != f[k] for k in ("enterprise", "store", "start", "end", "fingerprint") if k in a):
        raise ValueError("经营回答与本次事实范围不同")
    return f, a


def write_report(output, html):
    p = Path(output)
    if p.suffix.lower() != ".html":
        raise ValueError("请指定新的 HTML 文件")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("x", encoding="utf-8") as out:
        out.write(html)


def document(facts, title, subtitle, sections, *, status=""):
    assets = Path(__file__).resolve().parent.parent / "assets"
    css = (assets / "report.css").read_text(encoding="utf-8")
    js = (assets / "report.js").read_text(encoding="utf-8")
    logo = base64.b64encode((assets / "smedc-seahorse.png").read_bytes()).decode()
    digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
    body = "".join(sections)
    anchors = re.findall(r'<section id="(p[0-9]+)"><h2><b>([0-9]+)</b>(.*?)</h2>', body)
    nav = "".join(f'<a href="#{key}"><small>{idx}</small>{text}</a>' for key, idx, text in anchors)
    sim = facts.get("mode") == "simulation"
    basis = (
        ("按 " + str(facts.get("costDate") or "指定日期") + " 门店配方模拟 · 非历史实际毛利")
        if sim
        else ("用户提供的 POS 表格" if facts.get("mode") == "pos" else "按营业日核对历史观测")
    )
    flags = [basis, status]
    if facts.get("testAssumptions") and not any("测试假设" in str(v) for v in flags):
        flags.append("规划参数为测试假设 · 未签批")
    summary = facts["summary"]
    if summary.get("coverage") is not None:
        flags.append("结构营业额成本覆盖 " + pct(summary["coverage"]))
    warnings = "".join(f"<li>{e(x)}</li>" for x in facts.get("warnings", []))
    details = "".join(
        f"<li><div><b>{e(r.get('label'))}</b> · {e(r['reason'])}<br><small>{e(r['impact'])}</small></div>"
        f"<span>{e(r['rows'])} 行 · {num(r.get('qty'))} 份 · {money(r.get('income'))} 元</span></li>"
        for r in facts.get("exclusions", [])
    )
    scope = facts.get("scope", "")
    assumptions = ""
    if facts.get("testAssumptions"):
        assumptions = "<p>本次规划中的目标、角色、保护名单和新品均为测试假设，不构成经营决定或执行授权。</p>"
    if facts.get("missingDays"):
        flags.append("缺少部分营业日 · 不推算完整月")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'">
<title>{e(facts["store"])} · {e(title)}</title><style>{css}</style></head><body>
<div class="frame"><aside><a href="#top" class="brand"><img alt="" src="data:image/png;base64,{logo}">企业智脑 <small>SMEDC</small></a>
<nav aria-label="分析章节">{nav}<a href="#quality">数据覆盖与剔除说明</a></nav></aside>
<main id="top"><header><div class="meta">{e(facts["enterprise"])}　/　{e(facts["store"])}　 ·　{e(facts["start"])} 至 {e(facts["end"])}</div>
<h1>{e(title)}</h1><p class="subtitle">{e(subtitle)}</p><div class="tags">{"".join("<span>" + e(v) + "</span>" for v in flags if v)}</div>
<p class="scope">{e(scope)}</p></header>{body}
<footer id="quality"><details><summary>数据覆盖与剔除说明</summary>
<p>{e(scope)}。{e(basis)}。数量、金额和点单桌数分别核对。毛利为销售结构测算，不能代表库存实耗或净利润。</p>
<p>原始品项 {num(summary.get("rawRows"), 0)} 行 · 单点样本 {num(summary.get("rows"), 0)} 行 · 可核算营业额 {money(summary.get("coveredRevenue"))} 元</p>
{assumptions}<ul>{warnings}</ul><div class="audit"><ul>{details or "<li>本次没有额外剔除记录。</li>"}</ul></div></details>
<p class="muted">企业智脑（SMEDC）　·　菜单经营分析　　 <a href="#top">返回开头 ↑</a></p></footer></main></div>
<script>{js}</script></body></html>"""
