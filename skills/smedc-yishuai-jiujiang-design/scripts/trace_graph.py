"""Project only drill-down fields. All indices are local to one verified store-period."""
from collections import defaultdict
from pathlib import Path
from decimal import Decimal
import json
import hashlib
import re

ROOT = Path(__file__).resolve().parents[1]
VERSION = 1


def compact(data, facts):
    """Build an indexed ledger once, without customer names or full receipt numbers."""
    refs, hashes, cards, keys = {}, [], [], {}
    groups = defaultdict(list)
    def ref(value):
        value = str(value or "")
        digest, sep, line = value.partition("#")
        if sep and re.fullmatch("[0-9a-f]{64}", digest):
            if digest not in refs:
                refs[digest] = len(hashes)
                hashes.append(digest)
            return f"{refs[digest]}#{line}"
        return value.split("/")[-1].split(chr(92))[-1]

    def card(r):
        c = r.get("simulationCard" if facts["mode"] == "simulation" else "storeCard")
        if not c:
            return None
        k = (r.get("sku"), c.get("version"), c.get("sourceRow"), c.get("reference"))
        if k not in keys:
            keys[k] = len(cards)
            cards.append({key:c.get(key) for key in ("version","sourceRow","portions","unitCost","outputUnit","configured","ingredients","total","other",
                        "source","sourceRef","day","dataset","observedAt","current","recipe","dishName","spec")})
        return keys[k]

    products = {p["id"]:i for i,p in enumerate(facts["products"])}
    for i,p in enumerate(facts.get("netOnlyProducts", []), len(products)):
        products[p["id"]] = i
    def provenance(r):
        conversion = r.get("unitConversion") or {}
        candidate = (r.get("identityEvidence") or {}).get("menu") or {}
        return dict(candidateName=candidate.get("name"), candidateSpec=candidate.get("spec"),
                    conversion=conversion.get("factor"), evidence=conversion.get("evidence"),
                    fromUnit=conversion.get("from"), toUnit=conversion.get("to"),
                    period=conversion.get("basis")=="period", rejectedCard=r.get("rejectedCard"))
    orders, lines, excluded = [], [], []
    heads = {}
    for o in data["orders"]:
        if o["model"]:
            key = o["day"],o["number"]
            if key in heads:
                raise ValueError("溯源订单身份不唯一")
            heads[key] = len(orders)
            orders.append([o["day"],ref(o.get("ref")),o.get("segment"),o.get("people") if o.get("peopleStatus")=="confirmed" else None,
                           o.get("dishIncome"),o.get("peopleReason"),o.get("originalPeople")])
    for r in data["items"]:
        if not r["model"]:
            excluded.append([r["day"],ref(r.get("ref")),r.get("reason"),r.get("name"),r.get("qty"),
                             r.get("unit"),r.get("sales"),r.get("income"),r.get("sku")])
            if r.get("netEvent"):
                excluded[-1].append(dict(
                    product=products.get(r.get("netProduct")), category=r["netCategory"],
                    order=heads.get((r["day"],r["number"])), orderRef=r.get("orderRef"), event=r["netEvent"],
                    quantity=r["netQuantity"], sales=r.get("netRevenue"), cost=r.get("netExpense"),
                    card=card(r), **provenance(r),
                ))
            continue
        h = heads.get((r["day"],r["number"]))
        if h is None and facts["summary"]["orders"] is not None:
            raise ValueError("溯源记录缺少有效头单")
        i = products[r["product"]]
        groups[i].append(r)
        source = None
        if r.get("nativeV3") and facts["mode"] == "observed":
            source = dict(menu=r["menuSource"], menuDelta=r["menuDelta"], costDelta=r["costDelta"],
                          menuName=r.get("menuName"), **provenance(r),
                          lineCost=r.get("periodLineCost",r["lineCost"]))
        lines.append([i,h,r["day"],ref(r.get("ref")),r["qty"],r["revenue"],r.get("expense"),r.get("income"),
                      card(r),r.get("costReason"),r["name"],r.get("spec"),r.get("cost"),r.get("kind"),r.get("menuRow"),source])
    for i,p in enumerate(facts["products"]):
        for field in ("qty","revenue","expense","coveredRevenue"):
            if field == "coveredRevenue":
                total = sum((r["revenue"] for r in groups[i] if r.get("expense") is not None), Decimal(0))
            else:
                total = sum((r.get(field) or 0 for r in groups[i]), Decimal(0))
            if total != (p.get(field) or 0):
                raise ValueError("规格与溯源明细不一致")
    if facts["summary"]["orders"] is not None and len(orders)!=facts["summary"]["orders"]:
        raise ValueError("有效桌数不一致")
    return dict(version=VERSION,fingerprint=facts["fingerprint"],hashes=hashes,orders=orders,
                lines=lines,excluded=excluded,cards=cards,ids=[p["id"] for p in facts["products"]])


def read_index(path, facts, receipt):
    if facts.get("source") == "smedc" and facts.get("storeScope"):
        for source in receipt.get("sources", []):
            if source["kind"] in ("item_sales", "menuAnalysis") and source.get("store") != facts["store"]:
                raise ValueError("报表店名与正式门店来源不符，请重新清洗")
    if not facts.get("traceHash"):
        return
    src = Path(path).with_name("trace.json")
    if src.is_symlink() or not src.is_file():
        raise ValueError("本轮溯源文件缺失")
    raw = src.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != facts["traceHash"] or receipt["files"].get(src.name) != digest:
        raise ValueError("溯源明细与交接清单不一致")
    index = json.loads(raw)
    if (index["version"]!=VERSION or index["fingerprint"]!=facts["fingerprint"]
            or index["ids"] != [p["id"] for p in facts["products"]]
            or len(index["lines"]) != facts["summary"]["rows"]):
        raise ValueError("溯源明细与本次规格或范围不符")
    if facts.get("menuAnalysisVersion")==3 and facts.get("rulesVersion")!="menu-facts.v3":
        # Old receipts did not classify every return or isolate rejected recipes.
        for record in [facts["summary"], *facts["products"]]:
            record.pop("netIncome", None)
        for product in facts["products"]:
            product["ingredient"] = None
        facts.setdefault("warnings", []).append("旧清洗结果仅供查看原结构。净额与主料须重新清洗。")
    facts["_trace"] = index


def assets(facts):
    if "_trace" not in facts:
        return "", "", ""
    folder=ROOT/"assets"
    projection = {k:facts.get(k) for k in ("store","start","end","costDate","mode","summary","products","abc",
                                          "sectionSamples","bands","sections","_trace","_decision","_targets","unreconciledOrders","netOnlyProducts")}
    projection["products"]=[{k:v for k,v in p.items() if k not in ("roleEvidence","unitConversion")} for p in facts["products"]]
    payload=json.dumps(projection,ensure_ascii=False,separators=(",",":"),allow_nan=False,
                       default=lambda v:float(v) if isinstance(v,Decimal) else str(v))
    payload=payload.replace("<",r"\u003c").replace(">",r"\u003e").replace("&",r"\u0026")
    js=";(()=>{const data="+payload+";\n"+(folder/"trace.js").read_text()+"\n})();"
    panel="""<div class="drill-tools"><button type="button" data-trace="index">查看计算与原始记录 ↗</button></div>
<dialog id="trace-panel" aria-label="数字溯源"><div class="trace-bar"><button type="button" id="trace-back">‹ 返回</button><b>数字溯源</b><button type="button" id="trace-close">关闭 ×</button></div><div id="trace-view"></div></dialog>"""
    s = facts["summary"]
    if "netIncome" in s and facts.get("rulesVersion")=="menu-facts.v3":
        from html import escape
        values = [("净销量", "netQty", s.get("netUnit") or ""), ("净收入","netIncome","元"),
                  ("退菜冲减成本时贡献","netProfit","元"), ("退菜不退料时贡献","retainedProfit","元")]
        text = "　".join(f"{label} {s[k]:,.2f} {u}" for label,k,u in values
                        if s.get(k) is not None and (k != "retainedProfit" or s[k] != s.get("netProfit")))
        if s.get("netIncome") is None:
            text = "没有已核菜品净收入"
        panel = (f'<p>菜单结构按正价堂食单点分析，退赠另计。</p>'
                 f'<button type="button" data-trace="net">{escape(text)}　查看调节明细 ↗</button>') + panel
    return (folder/"trace.css").read_text(),js,panel


def standalone(facts,index,dest):
    from html import escape
    css,js,panel=assets(dict(facts,_trace=index))
    import base64
    sha=base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
    title=escape(facts["store"])+" · 菜单数据核对"
    buttons="".join(f'<button data-trace="{k}"><small>{label}</small><strong>{v:,}</strong></button>'
                    for k,label in (("orders","有效桌数"),("revenue","结构营业额（元）"),("rows","入选行"),("skuCount","规格数"),
                                    ("excluded","排除行"),("unknown","人数待核桌数"))
                    if (v:=len(index["excluded"]) if k=="excluded" else facts["summary"].get("unverifiedPeopleOrders" if k=="unknown" else k)) is not None)
    html=f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'sha256-{sha}';base-uri 'none';form-action 'none'">
<title>{title}</title><style>{css}</style></head><body class="trace-home"><main><p>企业智脑（SMEDC）　/　{facts["start"]} 至 {facts["end"]}</p>
<h1>{title}</h1><div class="trace-tiles">{buttons}</div>{panel}
<details><summary>数据口径与排除范围</summary><p>{escape(str(facts.get('scope') or ''))}</p><p>配方观测日 {escape(str(facts.get('costDate') or '按各行来源'))}。点击排除行按首个原因核对，单独缺成本的销售保留在入选行中。</p></details>
</main><script>{js}</script></body></html>"""
    dest.write_text(html,encoding="utf-8")
