"""Read-only report projections on the original sales graph. No local matching."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from workforce import require

LABELS = {
    "total": "全部品项", "formal": "正式归属", "candidate": "含本期判断", "verified": "核单后",
    "paired": "配到正工时", "unresolved": "未解", "excluded": "单列费用与排除项",
    "pending": "候选待核单", "unpaired": "未配正工时",
}
ORDERS = {
    "matched": "单头已核", "missing_head": "缺单头", "multiple_heads": "多个单头",
    "refund": "有退款标记，金额为受影响品项销售", "not_completed": "订单未完成",
    "unknown_channel": "渠道不明", "missing_number": "缺单号",
}
RELATIONS = {
    "assigned": "已归属", "unresolved": "缺少确定关系", "name_difference": "名称有差异",
    "conflict": "身份冲突", "excluded": "排除", "revoked": "原关系已撤销", "suppressed": "停止沿用原关系",
}
REASONS = {
    "missing_order_time": "下单时刻缺失", "unknown_meal_period": "餐段待核", "overlapping_meals": "餐段重叠",
    "overlapping_window": "时段重叠", "unknown_hours": "工时未核清", "missing_attendance": "缺考勤",
    "missing_amount": "金额缺失", "pending_sales": "销售待核单", "unassigned_sales": "仍有销售待归属",
    "unverified_order": "订单待核", "unknown_order": "订单不明", "unmatched_delivery": "外卖单头待核",
    "missing_items": "缺销售品项", "incomplete_punches": "打卡不完整", "no_located_activity": "未定位活动",
    "missing_identity": "商品身份不足", "contradictory_evidence": "证据指向不同部门", "missing_evidence": "缺归属证据",
    "missing_corroboration": "缺独立旁证", "identity_conflict": "商品身份待复核", "missing_target": "未找到目标部门记录",
    "not_configured": "未设归属", "missing_code": "缺商品编码", "missing_unit": "缺计量单位", "spec": "规格不符",
    "changed_product": "疑似同码换品", "ambiguous_identity": "商品身份不唯一", "unverified": "未核实",
    "standard": "标准目录", "product": "独立商品关系", "legacy": "已确认目录", "kitchen": "出品档口",
    "mapped_standard": "关联标准目录", "mapped_store": "关联门店商品", "concurrent_standard": "标准关系冲突",
    "unit": "计量单位不符", "name": "名称不符", "sku": "规格编码不符", "spu": "商品编码不符",
    "outside_business_window": "时刻超出营业窗口", "missing_name": "缺商品名称",
    "withheld": "未满足核算条件", "zero_hours": "无正工时", "no_hours": "无正工时",
}


def reason_text(codes):
    return "、".join(dict.fromkeys(REASONS.get(c, ORDERS.get(c, RELATIONS.get(c, "待复核"))) for c in codes))


def sale_notes(line, choice, names):
    """Select only business fields for the local detail drawer."""
    a = line.get("attributionEvidence") or {}
    notes = []
    for label, key in (("商品编码", "code"), ("品项类型", "itemType"), ("出品档口", "sourceDepartment")):
        if line.get(key):
            notes.append(label+" · "+line[key])
    if a:
        notes.append(" · ".join(s for s in (RELATIONS.get(a["relationState"]), ORDERS.get(a["orderState"]),
                                             reason_text(c for c in a["reasonCodes"] if c not in (a["relationState"],a["orderState"]))) if s))
        for key, title in (("relatedName","关联品项"), ("alias","别名"), ("methods","做法"), ("dishType","菜品类型")):
            if a.get(key):
                notes.append(title+" · "+str(a[key]))
        for c in a["candidates"]:
            kind = {"catalog": "目录", "store_menu": "门店菜单", "relation": "部门关系"}[c["kind"]]
            values = [c.get(k) for k in ("name", "alias", "sku", "spec", "unit")]
            notes.append(" · ".join(str(v) for v in [kind, *values, names.get(c["departmentId"]),
                                                      c.get("observedAt"), c["version"], c["ref"]] if v))
    if choice:
        rationale = []
        for title, key in (("判断", "reason"), ("反向核查", "counterexample")):
            if choice.get(key):
                rationale.append(title+" · "+choice[key])
        if choice.get("blockers"):
            rationale.append("未采纳 · "+reason_text(choice["blockers"]))
        notes = rationale+notes
        for e in choice.get("evidence", []):
            method = {"direct":"本品对照", "exact":"同名对照", "similar":"近似品对照",
                      "kitchen":"单向档口"}.get(e.get("method"), "销售对照")
            notes.append(" · ".join(str(v) for v in (method, e.get("label") or e.get("kind"),
                                                      e.get("day"), e.get("version"), e.get("ref")) if v))
    return notes


def _sale_sum(g, key, label, items):
    if items:
        return g.node(key, label, "元", "sum", items)
    return g.node(key, label, "元", "record", value=0, source="已核完整明细，范围内无对应行")


def coverage_graph(g, base, choices, expected=None):
    keys = defaultdict(list)
    for sale, choice in choices.items():
        keys["total"].append(sale)
        if choice.get("formalDepartmentId"):
            keys["formal"].append(sale)
        stage = choice["stage"]
        keys[stage].append(sale)
        if stage in ("paired", "unpaired", "pending"):
            keys["candidate"].append(sale)
        if stage in ("paired", "unpaired"):
            keys["verified"].append(sale)
        value = g.number(sale)
        if value:
            keys["positive" if value>0 else "negative"].append(sale)
    total = base+".total"
    for field, label in LABELS.items():
        key, items = base+"."+field, keys[field]
        _sale_sum(g, key, label, items)
        if expected:
            require(g.number(key) == expected[field]["sales"] and len(items) == expected[field]["rows"],
                    "归属分组与销售原行不符")
        if items:
            g.node(key+".rows", label+"行数", "行", "count", items)
        else:
            g.node(key+".rows", label+"行数", "行", "record", value=0, source="完整明细中无对应行")
        if field != "total" and g.number(total)>0:
            g.node(key+".percent", label+"金额占比", "%", "percent", [key, total])
    balance = [k for k,c in choices.items() if not c.get("formalDepartmentId") and c["stage"] in ("unresolved", "pending")]
    _sale_sum(g, base+".balance", "本期待归属余额", balance)
    _sale_sum(g, total+".positive", "正向销售", keys["positive"])
    _sale_sum(g, total+".negative", "负向冲销", keys["negative"])
    for parent, children in (("total", ("candidate", "unresolved", "excluded")),
                             ("candidate", ("verified", "pending")), ("verified", ("paired", "unpaired"))):
        g.nodes[base+"."+parent]["related"] = [base+"."+field for field in children]


def dimensions(row):
    return tuple(row[k] for k in ("storeId", "departmentId", "day", "bucket"))


def _rate(g, key, label, amount, hours, expected):
    rate = g.node(key, label, g.nodes[amount]["unit"]+"/工时", "divide", [amount, hours])
    require(g.number(rate).quantize(Decimal(".01"), rounding=ROUND_HALF_UP) == expected, "试算比率与原行不符")
    return rate


def trial_graph(g, groups, choices, rows, stores, period, batch, expected):
    """Use exactly the cells approved by the analysis, even when no rate survives."""
    names = {t["departmentId"]:t["departmentName"] for t in groups if t["departmentName"]}
    for t in groups:
        names.setdefault(t["departmentId"], "部门 "+t["departmentId"][-8:])
    review = dict(lines=[], departments=[], stores=[], periods=[])
    g.scope, g.version = period, batch
    coverage_graph(g, "coverage", choices, expected and expected["coverage"])
    store_coverage = {s["storeId"]:s["coverage"] for s in (expected or {}).get("byStore", [])}
    by_store, cell_lines, additions = defaultdict(dict), defaultdict(list), defaultdict(list)
    sources = {(c["metricRef"],c["reference"]):s for s,c in choices.items()}
    for sale, c in choices.items():
        store, dept, day, bucket = dimensions(c)
        by_store[store][sale] = c
        source = c.get("formalDepartmentId")
        cell_lines[store, dept or source, day, bucket].append(sale)
        if not source and dept and c["stage"] in ("paired","unpaired"):
            additions[store, dept, c["groupId"]].append(sale)
        n = g.nodes[sale]
        witnesses = [sources.get((p.get("metricRef"),p.get("reference"))) for p in c["evidence"]]
        linked = list(dict.fromkeys(s for s in witnesses if s and s!=sale))
        if linked:
            n["related"] = linked
        n["review"] = dict(store=store, dept=dept or source, day=day, bucket=bucket,
                           before=names.get(source, "待归属"), after=names.get(dept, "部门 "+dept[-8:] if dept else "—"),
                           formal=bool(source), blocked=bool(c.get("blockers")), state=c["decisionState"], stage=c["stage"], pending=c.get("orderPending", False))
        review["lines"].append(sale)
    review["lines"].sort(key=lambda k:-abs(g.number(k)))
    cells = defaultdict(list)
    for index, t in enumerate(groups):
        dim = dimensions(t)
        store, dept, day, bucket = dim
        source = t["targetRef"]
        key = "trial."+str(index)
        original = "current."+source if source else None
        title = stores.get(store, store)+" · "+names[dept]
        g.scope = " · ".join((title, day, "全天" if bucket=="day" else bucket))
        group = dict(store=store, name=stores.get(store,store), dept=dept, department=names[dept],
                     day=day, bucket=bucket, scope=g.scope, comparable=t["comparable"]["sales"])
        if original and original+".hours" in g.nodes:
            group["hours"] = original+".hours"
        if original and original+".sales" in g.nodes:
            group["before"] = original+".sales"
        selected = cell_lines[dim]
        kept = [k for k in selected if choices[k]["stage"] in ("paired","unpaired")]
        after = t["after"]
        for field, label, items in (
                ("added", "本期新增", [k for k in kept if not choices[k].get("formalDepartmentId")]),
                ("pending", "候选待核单", [k for k in selected if choices[k]["stage"]=="pending"]),
                ("removed", "从正式值单列", [k for k in selected if choices[k]["stage"]=="excluded"]),
                ("after", "核单后试算销售", kept)):
            group[field] = _sale_sum(g, key+"."+field, label, items)
        require(g.number(group["after"]) == after["sales"], "部门核单结果与销售原行不符")
        g.nodes[group["after"]]["related"] = [group[k] for k in ("before", "added", "removed", "pending") if k in group]
        if after["orders"] is not None:
            ids = [k for k in kept if g.nodes[k].get("key")]
            group["orders"] = g.node(key+".orders", "试算涉及订单", "单", "distinct", ids) if ids else g.node(
                key+".orders", "试算涉及订单", "单", "record", value=0, source="完整明细中无可计单头")
            require(g.number(group["orders"]) == after["orders"], "试算单量与去重结果不符")
        for field, label, numerator, output in (("sales", "试算人时销售额", "after", "rate"),
                                                ("orders", "试算人时单量", "orders", "orderRate")):
            if after[field+"PerHour"] is not None:
                group[output] = _rate(g, key+"."+output, label, group[numerator], group["hours"], after[field+"PerHour"])
        if not source:
            group["note"] = "缺同组工时记录，核对实际出品与支援"
        elif not t["seconds"] and kept:
            group["note"] = "没有同组正工时，店长核对支援、日结与实际出品"
        elif not all(t["comparable"].values()):
            group["note"] = " · ".join(("销售" if k=="sales" else "单量")+"不可比，"+(
                reason_text(t["reasons"][k]) or "覆盖不完整") for k in ("sales","orders") if not t["comparable"][k])
        group["unpaired"] = any(choices[k]["stage"]=="unpaired" for k in kept)
        cells[store,dept].append(group)
        review["departments"].append(group)
    all_hours = []
    for index, store in enumerate(sorted({r["storeId"] for r in rows.values()})):
        name, base = stores.get(store,store), "store."+str(index)
        g.scope = name+" · "+period
        coverage_graph(g, base, by_store[store], store_coverage.get(store))
        hours = ["current."+k+".hours" for k,r in rows.items()
                 if r["storeId"]==store and "current."+k+".hours" in g.nodes]
        entry = dict(store=store, name=name, base=base)
        if hours:
            entry["hours"] = g.node(base+".hours", "已核工时", "工时", "hour_sum", hours)
            all_hours.extend(hours)
        review["stores"].append(entry)
    if all_hours:
        g.scope = period
        g.node("coverage.hours", "已核工时", "工时", "hour_sum", all_hours)
    for index, ((store,dept), included) in enumerate(cells.items()):
        g.scope = stores.get(store,store)+" · "+names[dept]+" · "+period
        aggregate = dict(store=store, dept=dept, department=names[dept], name=stores.get(store,store), scope=g.scope)
        base = "period."+str(index)
        for field in ("before","added","removed","pending","after","hours"):
            keys = [row[field] for row in included if field in row]
            if keys:
                node = g.nodes[keys[0]]
                aggregate[field] = g.node(base+"."+field, node["label"], node["unit"],
                                          "hour_sum" if field=="hours" else "sum", keys)
        g.nodes[aggregate["after"]]["related"] = [
            aggregate[k] for k in ("before", "added", "removed", "pending") if k in aggregate]
        if "hours" in aggregate and all(r.get("rate") and r["comparable"] for r in included) and (
                len(included) == len({(r["day"],r["bucket"]) for r in rows.values() if r["storeId"]==store})):
            aggregate["rate"] = g.node(base+".rate", "试算人时销售额", "元/工时", "divide",
                                       [aggregate["after"],aggregate["hours"]])
        review["periods"].append(aggregate)
    if additions:
        # Withdraw one whole accepted product judgement. No change to the scope,
        # denominator, pending lines or hours. Never infer staffing from revenue.
        def net(items):
            return sum(map(g.number, items))
        (store, dept, _), removed = max(additions.items(), key=lambda p:abs(net(p[1])))
        target = next(r for r in review["periods"] if (r["store"],r["dept"]) == (store,dept))
        g.scope = target["scope"]
        effect = g.node("scenario.effect", "撤回的销售", "元", "sum", removed)
        without = g.node("scenario.without", "撤回后试算销售", "元", "subtract", [target["after"],effect])
        withdrawn = set(removed)
        affected = {dimensions(choices[s]) for s in removed if choices[s]["stage"]=="unpaired"}
        remains = any(k not in withdrawn and c["stage"]=="unpaired" and dimensions(c) in affected
                      for k,c in choices.items())
        if affected and not remains:
            action = "撤回后，相关无工时组不再有这类出品。先核商品归属，再决定是否追查支援。"
        elif affected:
            action = "撤回后，相关岗位仍有销售未配到工时。出品和支援记录仍要优先核对。"
        else:
            action = "这组销售都配到了正工时。撤回不改变无工时组的核查范围，不能据此增减班次。"
        review["scenario"] = dict(title=g.scope, product=g.nodes[removed[0]]["label"], effect=effect,
                                  without=without, after=target["after"], action=action)
    return review
