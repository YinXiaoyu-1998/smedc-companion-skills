"""Write a self-contained, local-only labor report. No network or persistent browser data."""
import argparse
import base64
from hashlib import sha256
from html import escape
import json
import re
import sys
from pathlib import Path

from analyze import analyze
from evidence import build_evidence, digest, validate
from workforce import InputError, decode, require


ASSETS = Path(__file__).resolve().parents[1] / "assets"


def render_report(evidence: dict, analysis: dict, output: Path) -> None:
    require(evidence["version"] == 1 and evidence["analysis"] == digest(analysis), "分析版本不符")
    validate(evidence)
    brief = evidence["brief"]
    if brief.get("rewrite"):
        fields = {"title": "标题", "action": "行动建议", "check": "验证方式"}
        names = "、".join(fields[k] for k in brief["rewrite"])
        print(f"{names}缺少可核实的计算项，请改写后重新生成报告。其余计算结果已保留。", file=sys.stderr)
    for key in ("title", "action", "check"):
        require(isinstance(brief.get(key), str) and brief[key].strip(), "补充经营判断、负责人行动和验证方式")
    gaps = list(dict.fromkeys(brief.get("gaps", [])))
    drawer = ""
    if gaps:
        drawer = "<details><summary>待核事实</summary><ul>"+"".join(f"<li>{escape(g)}</li>" for g in gaps)+"</ul></details>"
    data = {k: evidence[k] for k in ("nodes", "rows", "highlights")}
    data["facts"] = brief.get("facts", [])
    require(all(k in data["nodes"] for k in data["facts"]))
    def prose(value):
        parts = re.split(r"(\{\{[^{}]+\}\})", value)
        output = []
        for part in parts:
            if not part.startswith("{{"):
                require(not re.search(r"\d", part), "正文数字须使用计算项引用")
                output.append(escape(part))
                continue
            key = part[2:-2]
            require(key in data["nodes"], "正文引用无对应计算项")
            output.append(f'<button class="inline" data-key="{escape(key)}"></button>')
        return "".join(output)
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    body = body.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    script = "const graph="+body+";\n"+(ASSETS / "report.js").read_text(encoding="utf-8")
    style = (ASSETS / "report.css").read_text(encoding="utf-8")
    checksum = base64.b64encode(sha256(script.encode()).digest()).decode()
    mark = base64.b64encode((ASSETS / "smedc-seahorse.png").read_bytes()).decode()
    current = analysis["current"]
    page = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="smedc-local-only" content="labor-efficiency">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';img-src data:;script-src 'sha256-{checksum}';base-uri 'none';form-action 'none'">
<title>人效分析 · 企业智脑</title><style>{style}</style></head><body>
<header><img alt="" src="data:image/png;base64,{mark}"><b>企业智脑</b><span>人效分析 · 仅本地查看</span></header>
<main><article><small>{current["from"]} 至 {current["to"]}</small>
<h1>{prose(brief["title"])}</h1><p>{prose(brief["action"])}</p>
<div class="metrics" id="summary"></div><p class="check">{prose(brief["check"])}</p></article>
<section><h2>投入与产出</h2>
<div class="tools"><input type="search" id="filter" aria-label="筛选门店、部门、日期或时段" placeholder="查找门店、部门、日期或时段">
<select aria-label="排序方式" id="sort"><option value="">按营业日</option><option value="scope">按门店与部门</option></select></div>
<div id="rows"></div><div id="pages"></div></section>{drawer}</main>
<dialog aria-labelledby="heading"><nav><button id="back">‹ 上一级</button><button id="close">回到报告 ×</button></nav>
<div id="detail"></div></dialog><script>{script}</script></body></html>"""
    output.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="企业智脑人效报告 · 仅本地查看")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        bundle = decode(args.input.read_text(encoding="utf-8"))
        result = analyze(bundle)
        render_report(build_evidence(bundle, result), result, args.output)
    except (ValueError, TypeError, KeyError, ArithmeticError, OSError, AttributeError) as exc:
        reason = str(exc) if isinstance(exc, InputError) else "请检查授权范围、输入和输出路径"
        parser.exit(2, f"无法生成报告，{reason}\n")
