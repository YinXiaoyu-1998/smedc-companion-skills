"""Per-SKU diagnosis. Uses the prepared grades and table denominators unchanged."""

from __future__ import annotations

from collections import Counter, defaultdict
from report_ui import capacity_samples, comparable_serving
from decimal import Decimal, ROUND_CEILING

D = Decimal
UNKNOWN = {"", "--", "未知", "待确认", "待核", "未提供", "未分类", "其他/未知"}


def number(value):
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("数值不能是开关")
    result = D(str(value))
    if not result.is_finite() or abs(result.adjusted()) > 30:
        raise ValueError("存在无效数值")
    return result


def known(x):
    return x.strip() if isinstance(x, str) and x.strip() not in UNKNOWN else None


def ratio(x, y):
    return x / y if x is not None and y is not None and y > 0 else None


def validate_ids(answers, key, ids):
    chosen = answers.get(key, [])
    if not isinstance(chosen, list) or any(not isinstance(i, str) or i not in ids for i in chosen):
        raise ValueError(f"{key} 需要使用本次产品 ID 列表")
    if len(set(chosen)) != len(chosen):
        raise ValueError(f"{key} 有重复项")
    return set(chosen)


def summarize(rows, core):
    """Keep the same ABC boundary and margin reference in a deletion scenario."""
    rev = sum((r["revenue"] for r in rows), D(0))
    covered = sum((r["coveredRevenue"] for r in rows), D(0))
    gp = sum((r["profit"] for r in rows if r["profit"] is not None), D(0))
    members = [r for r in rows if core is not None and r["id"] in core]
    return {
        "n": len(rows),
        "revenue": rev,
        "profit": gp if covered else None,
        "margin": ratio(gp, covered),
        "cc": sum(r["abc"] == "CC" for r in rows) if any(r["abc"] for r in rows) else None,
        "extreme": sum(r["level"] == "极低毛利" for r in rows)
        if any(r["level"] not in {"待核", "无正营业额"} for r in rows)
        else None,
        "coreSales": ratio(sum((r["revenue"] for r in members), D(0)), rev)
        if core is not None
        else None,
        "coreProfit": ratio(sum((r["profit"] for r in members if r["profit"] is not None), D(0)), gp)
        if core is not None and covered == rev
        else None,
    }


def capacity(sections, tables, samples=None):
    eight = next((t for t in tables if t["name"] == "恰好 8 人" and (t.get("orders") or 0) > 0), None)
    measured = (
        {s["name"]: number(s.get("avgDishes")) for s in eight.get("sections", [])} if eight else {}
    )
    result = []
    for name, members in sections.items():
        special = name == "招牌必点"
        points = measured.get(name)
        if samples is not None:
            sample = samples.get(name, {})
            points = number(sample.get("average")) if sample.get("status") == "confirmed" else None
        if not known(name):
            points = None
        if points is not None and points < 0:
            raise ValueError("八人桌点菜数不可为负")
        reference = (
            int((points * 5).to_integral_value(rounding=ROUND_CEILING)) if points is not None else None
        )
        if samples is not None:
            reference = sample.get("recommendation") if points is not None else None
        size = len({m.get("recognitionId") or m["id"] for m in members})
        if samples is not None and sample.get("rosterCount") is not None:
            size = sample["rosterCount"]
        minimum = size if special else reference
        delta = size - minimum if minimum is not None else None
        state = (
            "招牌不压缩"
            if special
            else "待核"
            if delta is None
            else "超配"
            if delta >= 3
            else "不足"
            if delta <= -2
            else "正常"
        )
        result.append(
            dict(
                name=name,
                n=size,
                minimum=minimum,
                reference=reference,
                points=points,
                delta=delta,
                state=state,
            )
        )
    result.sort(key=lambda s: (s["delta"] is None, -(s["delta"] or 0), s["name"]))
    minimum = (
        sum(s["minimum"] for s in result)
        if result and all(s["minimum"] is not None for s in result)
        else None
    )
    return result, minimum, eight["orders"] if eight else None


def prepare_row(product, attributes, threshold):
    r = dict(product)
    for k in ("price", "profit", "qty", "revenue", "coveredRevenue", "margin", "daily", "cost"):
        r[k] = number(product.get(k))
    if r["qty"] is None or r["revenue"] is None or r["coveredRevenue"] is None:
        raise ValueError("缺少销售或成本覆盖分母")
    if r["coveredRevenue"] > 0 and r["profit"] is None:
        raise ValueError("有已核算营业额却无毛利，请核对来源")
    for k in ("ingredient", "flavor", "function", "station", "minutes"):
        value = attributes.get(k, r.get(k))
        r[k] = known(str(value)) if value is not None else None
    r["section"] = known(r.get("section")) or "未分类"
    r["band"] = (
        int((r["price"] / 10).to_integral_value(rounding=ROUND_CEILING))
        if (r["price"] or 0) > 0
        else None
    )
    state = r.get("saleState")
    sold = r["qty"] > 0 and state not in {"仅套餐", "仅套餐售出", "停售", "未覆盖"}
    zero = state == "全期在售" and r["qty"] == 0
    daily = r["daily"]
    r["frequency"] = (
        "在册零销量"
        if zero
        else "不判定"
        if not sold or daily is None or daily <= 0
        else "按原单位跟踪"
        if not comparable_serving(r)
        else "零星在售"
        if daily < 1
        else "日销 1 至 2 份"
        if daily <= 2
        else "日销超过 2 份"
    )
    r["complete"] = (
        r["revenue"] == r["coveredRevenue"]
        and r["profit"] is not None
        and (product.get("coveredQty") is None or number(product["coveredQty"]) == r["qty"])
    )
    if r.get("abc") not in {None, "AA", "AB", "AC", "BA", "BB", "BC", "CA", "CB", "CC"}:
        raise ValueError("产品分档应为双维字母或留空")
    if not r["complete"] or not sold:
        r["margin"] = r["abc"] = None
    gm = r["margin"]
    r["level"] = (
        "无正营业额"
        if r["revenue"] <= 0
        else "待核"
        if gm is None or threshold is None
        else "极低毛利"
        if gm < threshold - D(".05")
        else "低毛利"
        if gm < threshold
        else "达标"
    )
    return r


def diagnose(facts, answers):
    if facts.get("version") != 1 or not isinstance(answers, dict):
        raise ValueError("需要第一版事实文件及有效的本轮输入")
    if "testAssumptions" in answers and type(answers["testAssumptions"]) is not bool:
        raise ValueError("请明确是否使用测试假设")
    if type(facts.get("days")) is not int or facts["days"] <= 0:
        raise ValueError("营业天数应为正整数")
    ids = {r["id"] for r in facts["products"]}
    if len(ids) != len(facts["products"]):
        raise ValueError("规格 ID 重复，先核对来源")
    protected = validate_ids(answers, "protected", ids)
    observing = validate_ids(answers, "observe", ids)
    if protected & observing:
        raise ValueError("保护菜不能进入观察名单")
    champion = answers.get("champion")
    generals = validate_ids(answers, "generals", ids)
    if (champion is None and generals) or (
        champion is not None and (champion not in ids or champion in generals)
    ):
        raise ValueError("帅的 ID 未匹配或与将重复")
    core = (generals | {champion}) if champion and "generals" in answers else None
    if champion is not None:
        protected.add(champion)
    identity = {p["id"]: p.get("recognitionId") or p["id"] for p in facts["products"]}
    protected_groups = {identity[k] for k in protected}
    protected.update(k for k, group in identity.items() if group in protected_groups)
    if protected & observing:
        raise ValueError("现帅或保护菜不能进入观察名单")
    threshold = number(answers.get("threshold"))
    if threshold is not None and not 0 < threshold < 1:
        raise ValueError("理论毛利率必须用 0 与 1 之间的小数")
    summary = facts["summary"]
    fallback = threshold is None
    if fallback and number(summary.get("coverage")) == 1:
        threshold = number(summary.get("margin"))
        if threshold is not None and not 0 < threshold < 1:
            threshold = None
    attrs = answers.get("attributes", {})
    if not isinstance(attrs, dict) or any(
        k not in ids or not isinstance(a, dict) for k, a in attrs.items()
    ):
        raise ValueError("属性核实记录需要使用本次产品 ID")
    rows = [prepare_row(p, attrs.get(p["id"], {}), threshold) for p in facts["products"]]
    sections = defaultdict(list)
    duplicates = defaultdict(list)
    for r in rows:
        sections[r["section"]].append(r)
        # Exclude unobserved, combo-only, and retired products from similarity claims.
        if (
            r["frequency"] != "不判定"
            and known(r["section"])
            and r["ingredient"]
            and r["flavor"]
            and r["band"] is not None
        ):
            duplicates[(r["section"], r["ingredient"], r["flavor"], r["band"], r.get("unit"))].append(r)
    groups = {key: members for key, members in duplicates.items() if len(members) > 1}
    heavy = {r["id"] for members in groups.values() if len(members) >= 4 for r in members}
    samples = capacity_samples(facts)
    plates, minimum, eight = capacity(sections, facts.get("tables", []), samples)
    # Never let a removal consume a later substitute or cut below the measured floor.
    exits, retained, review = {}, set(), {}
    for plate in plates:
        name = plate["name"]
        members = sections[name]
        low = [r for r in members if r["frequency"] in ("零星在售", "日销 1 至 2 份")]
        low.sort(
            key=lambda x: (x["abc"] != "CC", x["daily"], x["margin"] is None, x["margin"] or 0, x["id"])
        )
        for x in low:
            ident = x["id"]
            if ident in protected or ident in observing or ident in retained or name == "招牌必点":
                continue
            if not x["complete"] or x["margin"] is None:
                review[ident] = "补齐同期成本后再比较"
                continue
            if x["abc"] != "CC" and x["level"] != "极低毛利":
                continue
            if plate["state"] != "超配" and ident not in heavy:
                review[ident] = "缺少板块超配或中重度同质证据"
                continue
            if "protected" not in answers:
                review[ident] = "先确认保护名单"
                continue
            if not known(name) or not x["ingredient"] or not x["function"]:
                review[ident] = "缺少承接所需的主料或功能证据"
                continue
            if (
                plate["minimum"] is None
                or len({identity[m["id"]] for m in members if m["id"] not in exits and m["id"] != ident}) < plate["minimum"]
            ):
                review[ident] = "未核实选择空间或已到板块下限"
                continue
            matches = [
                r
                for r in members
                if r["id"] not in exits
                and r["id"] not in observing
                and r["ingredient"] == x["ingredient"]
                and r["function"] == x["function"]
                and r["complete"]
                and r.get("unit") == x.get("unit")
                and r["qty"] > x["qty"]
                and r["profit"] >= x["profit"]
                and r["frequency"] not in ("不判定", "在册零销量")
            ]
            if not matches:
                review[ident] = "缺少销量更高且毛利额不低的承接菜"
                continue
            best = max(matches, key=lambda r: (r["qty"], r["profit"], r["id"]))
            retained.add(best["id"])
            evidence = "板块超配" if plate["state"] == "超配" else "中重度同质"
            reason = "CC" if x["abc"] == "CC" else "极低毛利"
            exits[ident] = {
                "section": name,
                "reason": f"{evidence}、日销不超过 2 份、{reason}",
                "successor": best,
            }
    after = [r for r in rows if r["id"] not in exits]
    before, adjusted = summarize(rows, core), summarize(after, core)
    flags = []
    if exits:
        for k, label in (
            ("margin", "加权毛利率"),
            ("coreSales", "帅将营业额占比"),
            ("coreProfit", "帅将毛利额占比"),
        ):
            if adjusted[k] is not None and before[k] is not None and adjusted[k] < before[k]:
                flags.append(label + "下降")
        if adjusted["cc"] is not None and adjusted["cc"] == before["cc"]:
            flags.append("CC 数未减少")
    if not (
        set(exits).isdisjoint(protected | observing | retained)
        and before["n"] == adjusted["n"] + len(exits)
    ):
        raise ValueError("候选与保护、观察、承接关系或调整后道数不一致")
    return dict(
        rows=rows,
        groups=groups,
        plates=plates,
        minimum=minimum,
        eight=eight,
        protected=protected,
        observing=observing,
        threshold=threshold,
        fallback=fallback,
        review=review,
        exits=exits,
        before=before,
        adjusted=adjusted,
        flags=flags,
        frequency=Counter(x["frequency"] for x in rows),
        levels=Counter(x["level"] for x in rows),
    )
