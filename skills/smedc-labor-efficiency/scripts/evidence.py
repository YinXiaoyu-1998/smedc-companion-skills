"""Build a closed calculation graph from a single authorized, versioned result."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from pathlib import Path
import re

from analyze import analyze
from review import sale_notes, trial_graph, reason_text
from workforce import (cell_ref, decode, digest, eligible, metric_eligibility, order_key, payload,
                       read_contributions, read_pages, require)


def calculate(op, args, inputs):
    if op == "sum":
        return sum(args, Decimal(0))
    if op == "count":
        return Decimal(len(inputs))
    if op == "percent":
        return args[0] * 100 / args[1]
    if op == "distinct":
        return Decimal(len({x["key"] for x in inputs}))
    if op == "hour_sum":
        return sum(Decimal(c["seconds"]) for c in inputs) / 3600
    if op == "hours":
        return args[0] / 3600
    if op == "divide":
        return args[0] / args[1]
    if op == "multiply":
        return args[0] * args[1]
    if op == "subtract":
        return args[0] - args[1]
    if op == "round":
        return args[0].quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    raise ValueError("未知运算")


def validate(graph):
    nodes = graph["nodes"]
    visiting, done = set(), {}

    def visit(key):
        require(key in nodes and key not in visiting, f"引用缺失或循环 {key}")
        if key in done:
            return done[key]
        visiting.add(key)
        node = nodes[key]
        inputs = node["inputs"]
        require(all(k in nodes for k in node.get("related", [])), "相关证据缺失")
        require(len(set(inputs)) == len(inputs), f"重复贡献 {key}")
        values = [visit(k) for k in inputs]
        value = Decimal(node["value"])
        if node["op"] in ("record", "parameter"):
            require(node["source"] and (not inputs or node["op"] == "parameter"), f"缺少原始依据 {key}")
        else:
            require(inputs and value == calculate(node["op"], values, [nodes[k] for k in inputs]),
                    f"复算不符 {key}")
        if node["op"] == "hours":
            require(values[0] == Decimal(node["seconds"]), f"秒数不符 {key}")
        require(value.is_finite(), f"数值无效 {key}")
        visiting.remove(key)
        done[key] = value
        return value

    for key in nodes:
        visit(key)
    for key in graph["highlights"] + [key for row in graph["rows"] for key in row["metrics"]]:
        visit(key)


class Graph:
    def __init__(self):
        self.nodes, self.rows, self.aliases = {}, [], {}
        self.scope = self.version = ""
        self.gaps = set()
        self.review = None

    def node(self, key, label, unit, op, inputs=(), *, value=None, source="", **fields):
        children = [self.nodes[k] for k in inputs]
        if value is None:
            value = calculate(op, [Decimal(c["value"]) for c in children], children)
        node = dict(label=label, unit=unit, value=str(value), scope=self.scope, version=self.version,
                    op=op, inputs=list(inputs), source=source, **fields)
        require(node == self.nodes.setdefault(key, node), f"计算项版本冲突 {key}")
        return key

    def number(self, key):
        return Decimal(self.nodes[key]["value"])

    def total(self, key, label, unit, group, value, source):
        if not group:
            return self.node(key, label, unit, "record", value=value, source=source)
        raw = self.node(key + ".raw", label, unit, "sum", group)
        if self.number(raw) != value:
            result = self.node(key, label, unit, "round", [raw])
            require(self.number(result) == value, f"服务合计不符 {key}")
        else:
            self.nodes[key] = self.nodes.pop(raw)
        return key


def read_costs(block, q, rows, gaps):
    """Join the verified preparation receipt on store binding and original line hash."""
    costs = {}
    if not block.get("menus") or block.get("offline", {}).get("costs") is not True:
        return costs
    require(block["offline"].get("sales") is True and q.get("version") == 2)
    version = payload(block["pages"][0]["response"])["resultRef"]
    visible = {r["storeId"] for r in rows}
    for entry in block["menus"]:
        store = entry["storeId"]
        require(store in visible and entry["resultRef"] == version)
        base = Path(entry["directory"])
        receipt = base / "manifest.json"
        require(not receipt.is_symlink())
        manifest = decode(receipt.read_text(encoding="utf-8"))
        scope = entry["storeScope"]
        require(scope and entry["authorizationScope"] and manifest["storeScope"] == scope
                and manifest["authorizationScope"] == entry["authorizationScope"]
                and manifest["fingerprint"] == entry["fingerprint"] and manifest["mode"] == "observed"
                and manifest["source"] == "smedc" and manifest["asOf"] == entry["asOf"]
                and {s["rules"] for s in manifest["sources"] if s["kind"] == "menuAnalysis"} == {"menu-relations.v3"},
                "菜单门店、授权或版本变更")
        if manifest.get("rulesVersion") != "menu-facts.v3":
            gaps.add("配方交接清单需要按当前规则重新清洗，已保留销售和工时。")
            continue
        partitions = set()
        for source in manifest["sources"]:
            if source["kind"] == "item_sales":
                require((source["enterpriseKey"], source["directoryStoreId"], source["storeScope"])
                        == (q["enterpriseKey"], store, scope), "配方所属企业或正式门店不符")
                partitions.add((source["day"], source["hash"]))
        path = base / "items.jsonl"
        require(not path.is_symlink())
        checksum = sha256()
        with path.open("rb") as stream:
            for line in stream:
                checksum.update(line)
                item = decode(line)
                if item.get("orderReconciliationGap"):
                    gaps.add("部分订单尚未对平，相关毛利待核。")
                    continue
                if not item.get("nativeV3") or item.get("lineCost") is None:
                    continue
                checksum_ref, _, row = item["ref"].partition("#")
                require((item["day"], checksum_ref) in partitions and row.isdecimal(), "销售记录不属于本次来源")
                key = (store, item["day"], item["ref"])
                require(key not in costs, "菜单资料重复")
                costs[key] = item
        require(checksum.hexdigest() == manifest["files"]["items.jsonl"], "菜单明细摘要变化")
    return costs


def matches_recipe(line, item):
    """Only the service can bind the current attribution, source and recipe."""
    evidence = line.get("menuEvidence") or {}
    binding = item.get("attribution") or {}
    order = item.get("orderMatch") or {}
    if not (line["status"] == "assigned" and line.get("orderRef")
            and evidence.get("costRef") and evidence.get("sku") and evidence.get("conversion")):
        return False
    return (line["orderRef"] == item.get("orderRef") == order.get("reference")
            and order.get("status") == "matched" and line["channel"] == order.get("channel")
            and line["departmentId"] == binding.get("departmentId") and binding.get("status") == "assigned"
            and binding.get("basis") == evidence.get("basis")
            and binding.get("version") == evidence.get("version")
            and all(item.get(k) == evidence.get(k) for k in ("spu", "sku", "conversion"))
            and (item.get("menuSource") or {}).get("reference") == evidence.get("menuRef")
            and (item.get("storeCard") or {}).get("reference") == evidence["costRef"]
            and item.get("unit") == line["unit"] and item.get("netQuantity") is not None
            and Decimal(item["netQuantity"]) == Decimal(line["quantity"]))


def recipe(g, key, row, item):
    card = item["storeCard"]
    caption = " · ".join(str(v) for v in (card["source"], card.get("day") or "当前", card["version"], card["sourceRef"]))
    if item.get("costDelta"):
        caption += f' · 邻近配方估计，观测日相对销售日 {item["costDelta"]:+d} 天'
    ingredients = [" · ".join(filter(None, (i["name"], f'{i["quantity"]} {i["unit"]}' if i["quantity"] else "",
                    f'原行 {i["sourceRow"]}' if i["sourceRow"] else ""))) for i in card["ingredients"]]
    def leaf(field, name, unit, value):
        return g.node(key + field, name, unit, "record", source=caption, value=value)
    total = g.node(key + ".tax", "原卡含税合计", "元", "record", value=card["total"], source=caption,
                   records=ingredients)
    portions = leaf(".batch", "加工份数", "份", card["portions"])
    unit = g.node(key + ".unit", "每份配方成本", "元", "divide", [total, portions])
    qty = leaf(".qty", "实售数量", row["unit"] or "", row["quantity"])
    factor = leaf(".factor", "销售换算", "倍", item["conversion"])
    actual = g.node(key + ".actual", "配方份数", "份", "multiply", [qty, factor])
    expense = g.node(key + ".expense", "行成本", "元", "multiply", [unit, actual], source=row["reference"])
    require(abs(g.number(expense) - Decimal(item["lineCost"])) <= Decimal("1e-18") *
            max(1, abs(g.number(expense))), "配方与本行数量换算不符")
    return expense


def period_graph(g, block, analysis, prefix, focus):
    q, rows, _, _ = read_pages(block["pages"])
    details = read_contributions(block)
    costs = read_costs(block, q, rows, g.gaps)
    batch = payload(block["pages"][0]["response"]).get("resultRef")
    grants = block.get("offline", {})
    stores = block.get("storeNames", {})
    local = analysis.get("local", {})
    if "bucket" in focus:
        rows = [r for r in rows if r["bucket"] == focus["bucket"]]
    can_review = (prefix == "current." and q["byDepartment"] and grants.get("sales") is True
                  and local.get("complete") and local.get("lines"))
    trial = [t for t in local["trialGroups"] if t["bucket"] == focus.get("bucket", t["bucket"])] if can_review else []
    names = {t["departmentId"]: t["departmentName"] for t in trial if t["departmentName"]}
    selected = {(c["metricRef"],c["reference"]):c for c in local["lines"]
                if c["bucket"] == focus.get("bucket",c["bucket"])} if can_review else {}
    choices = {}
    groups = defaultdict(list)
    versions = {}
    order_tokens = {}
    order_sources = defaultdict(list)
    output_units = defaultdict(set)
    blocked_profit, returns = set(), set()
    if grants.get("sales") is True:
        for r in rows:
            for line in details.get(r.get("metricRef"), []):
                if line["kind"] == "sale" and line["unit"]:
                    output_units[r["storeId"], r["departmentId"]].add(line["unit"])
    for r in rows:
        store, dept, day, bucket = (r[k] for k in ("storeId", "departmentId", "day", "bucket"))
        department = "待归属" if r["unassigned"] else r["departmentName"] or ("部门小计" if q["byDepartment"] else "整店")
        name = stores.get(store, store) + " · " + department
        g.scope = f'{name} · {day} · {"全天" if bucket == "day" else bucket}'
        ref = cell_ref(r)
        key = prefix + ref
        g.version = r["source"] + " · " + r["version"]
        versions[key] = g.version
        source = "服务汇总 · " + ref
        lines = details.get(ref, [])
        money, time, orders, covered, expenses = [], [], [], [], []
        chargebacks, return_costs = [], []
        quantities = defaultdict(list)
        if grants.get("hours") is True:
            for line in lines:
                if line["kind"] != "hours" or line["seconds"] is None:
                    continue
                worker = g.aliases.setdefault((batch, line["workerRef"]), len(g.aliases) + 1)
                def local_clock(slot, field):
                    dt = datetime.fromisoformat(slot[field].replace("Z", "+00:00"))
                    return dt.astimezone(timezone(timedelta(hours=8))).strftime("%m-%d %H:%M:%S")
                intervals = [f'{local_clock(t,"start")} 至 {local_clock(t,"end")}' for t in line["intervals"]]
                label = "日结" if bucket == "day" else "时段交集"
                time.append(g.node(key + ".worker." + line["reference"], f"员工 {worker} · {label}", "秒",
                                   "record", value=line["seconds"], source=line["reference"], records=intervals))
        if grants.get("sales") is True:
            for line in lines:
                if line["kind"] == "hours":
                    continue
                reference = line["reference"]
                sale_id = prefix[0]+str(len(g.nodes))
                if line["kind"] == "business":
                    if line["amount"] is not None:
                        money.append(g.node(sale_id, "营业分组原行", "元", "record", value=line["amount"], source=reference))
                    if line["orders"] is not None:
                        orders.append(g.node(sale_id+".orders", "有效订单", "单", "record", value=line["orders"], source=reference))
                    continue
                label = " · ".join(v for v in (line["item"], line["spec"], line["channel"]) if v)
                states = {"assigned":"已归属", "unresolved":"待归属", "pending":"待核单", "excluded":"单列",
                          "conflict":"归属冲突"}
                choice = selected.get((ref, reference))
                note = [states[line["status"]], *sale_notes(line, choice, names)]
                if not line.get("attributionEvidence"):
                    note.append("可计订单" if order_key(line) else "本行不计订单")
                if line.get("menuEvidence"):
                    identity = line["menuEvidence"]
                    note.append(" · ".join(str(v) for v in ("归属依据", reason_text([identity["basis"]]),
                                                             identity.get("version"), identity.get("sku")) if v))
                sale = g.node(sale_id, label or "品项", "元", "record", value=line["amount"], source=reference, records=note)
                if choice:
                    choices[sale] = choice
                    for field in ("code","channel","sourceDepartment"):
                        if line.get(field):
                            g.nodes[sale][field] = line[field]
                money.append(sale)
                if order_key(line):
                    token = digest([store, day, *order_key(line)])
                    order_tokens[sale] = token
                    g.nodes[sale]["key"] = token
                    orders.append(sale)
                    if not r["unassigned"]:
                        order_sources[store, day].append(sale)
                item = costs.get((store, day, reference))
                counted = bool(item and line["unit"] and line.get("quantity") not in (None, "--", "")
                               and line.get("income") not in (None, "", "--") and matches_recipe(line, item))
                negative = (Decimal(line.get("income") or "0") < 0 or Decimal(line["amount"]) < 0
                            or (line["quantity"] not in (None, "", "--") and Decimal(line["quantity"]) < 0))
                if negative and not counted and block.get("menus") and grants.get("costs") is True:
                    chargebacks.append(g.node(sale_id+".unmatched", label+" · 冲销待核", "元", "record",
                        value=line["income"] if line.get("income") is not None else line["amount"],
                        source=reference, records=["品项收入" if line.get("income") is not None else "销售额", *note]))
                    blocked_profit.update(((store, dept), ("combined", dept)))
                if line["unit"] and line["quantity"] not in (None, "--", ""):
                    qty = g.node(sale_id+".quantity", label, line["unit"], "record", value=line["quantity"], source=reference)
                    quantities[line["unit"]].append(qty)
                    units = Decimal(line["quantity"])
                    note.append(f'{units} {line["unit"]}')
                    if units:
                        mean = Decimal(line["amount"]) / units
                        note.append(f'本行平均单价 · {units} × {mean} 元')
                    if item and not counted:
                        note.append("单头、归属、配方或换算未核齐，仅保留销售")
                    elif counted:
                        expenses.append(recipe(g, sale_id, line, item))
                        if units < 0:
                            returns.update(((store, dept), ("combined", dept)))
                            return_costs.append(expenses[-1])
                        # Income is the signed item receipt. Sales amount stays
                        # on the independent productivity chain above.
                        covered.append(g.node(sale_id+".income", label+" · 品项收入", "元", "record",
                                              value=line["income"], source=reference,
                                              records=[states[line["status"]]]))
        fields = {}
        if r["sales"] is not None:
            fields["sales"] = g.total(key+".sales", "营业额" if not q["byDepartment"] and bucket=="day" else "品项销售额",
                                      "元", money, r["sales"], source)
        if r["seconds"] is not None:
            seconds = g.total(key+".seconds", "核实秒数", "秒", time, r["seconds"], source)
            fields["hours"] = g.node(key+".hours", "实际投入", "工时", "hours", [seconds], seconds=r["seconds"])
        if r["orders"] is not None:
            if orders and orders[0] in order_tokens:
                for sale in orders:
                    g.nodes[sale]["key"] = order_tokens[sale]
                fields["orders"] = g.node(key+".orders", "涉及订单", "单", "distinct", orders)
                require(g.number(fields["orders"]) == r["orders"])
            else:
                fields["orders"] = g.total(key+".orders", "有效订单", "单", orders, r["orders"], source)
        if covered and not chargebacks:
            revenue = g.node(key+".covered", "有配方成本的品项收入", "元", "sum", covered)
            expense = g.node(key+".cost", "配方成本", "元", "sum", expenses)
            fields["profit"] = g.node(key+".profit", "配方毛利（退菜冲减成本）" if return_costs else "可计配方毛利",
                                      "元", "subtract", [revenue, expense])
            if return_costs:
                credit = g.node(key+".credit", "退菜对应的负成本", "元", "sum", return_costs)
                kept = g.node(key+".kept", "已耗料成本", "元", "subtract", [expense, credit])
                fields["retained"] = g.node(key+".retained", "配方毛利（已耗料）", "元", "subtract", [revenue, kept])
        # An empty, fully retrieved contribution page is evidence of zero.
        # Missing detail or an unknown unit/quantity is not.
        known_output = ref in details and all(
            line["kind"] == "hours" or (line["kind"] == "sale" and line["unit"]
                                       and line["quantity"] not in (None, "", "--")) for line in lines)
        if known_output:
            for unit in sorted(output_units[store, dept]):
                fields["output."+unit] = g.total(key+".qty."+unit, "净出品", unit, quantities[unit],
                                                 sum(map(g.number, quantities[unit])), "已核全部销售明细 · "+ref)
        metrics = list(fields.values()) + chargebacks
        bar = None
        for field, label, unit in (("sales","销售额","元"),("orders","单量","单")):
            status = r.get("metricCoverage", {}).get(field)
            if not status or status["unlocated"] in (None,0):
                continue
            timed = "missing_order_time" in status["reasons"]
            if timed and field in fields:
                g.nodes[fields[field]]["label"] = "已定位"+label
            metrics.append(g.node(key+"."+field+".gap", ("待定位" if timed else "待核")+label, unit,
                                  "record", source=source, value=status["unlocated"],
                                  records=["同一单可能涉及多个时段，待定位数不可相加。"] if timed else []))
        for field, node in fields.items():
            rate_key = "ordersPerHour" if field == "orders" else "salesPerHour"
            if field == "hours" or not eligible(r, rate_key):
                continue
            value = r.get(field+"PerHour")
            label = {"sales":"人时销售额", "orders":"人时单量", "profit":"人时配方毛利",
                     "adjusted":"判断后人时销售额"}.get(field, "人时出品")
            if field == "profit" and return_costs:
                label = "人时配方毛利（退菜冲减成本）"
            if field == "retained":
                label = "人时配方毛利（已耗料）"
            if field == "sales" and not q["byDepartment"] and bucket == "day":
                label = "人时营业额"
            unit = g.nodes[node]["unit"]+"/工时"
            rate = g.node(node+".rate", label, unit, "divide", [node, fields["hours"]])
            if value is not None:
                require(g.number(rate).quantize(Decimal(".01"), rounding=ROUND_HALF_UP) == value,
                        "服务比率与原始数值不符，复核版本或精度")
            metrics.append(rate)
            if field == "sales" and metric_eligibility(r, field)["comparable"]:
                bar = rate
            groups[store, dept, field].append((rate, fields["hours"], node, name, r))
        warnings = [] if r["unassigned"] else metric_eligibility(r, "sales")["reasons"]
        g.rows.append(dict(period=prefix, day=day, scope=g.scope, metrics=metrics, bar=bar, store=store, dept=dept,
                           name=stores.get(store,store), department=department, bucket=bucket,
                           note=reason_text(warnings), partial=r["coverage"] != "complete" or bool(warnings)))
    if q["byDepartment"] and grants.get("sales") is True:
        for (store, day), sales_ids in order_sources.items():
            if len({order_tokens[sale] for sale in sales_ids}) == len(sales_ids):
                continue
            g.scope = f'{stores.get(store, store)} · {day} · 已核部门'
            g.version = batch
            unique = g.node(prefix+digest([store, day, "orders"]), "跨部门去重单量", "单", "distinct", sales_ids)
            g.rows.append(dict(period=prefix, day=day, scope=g.scope, metrics=[unique], store=store,
                               name=stores.get(store,store), partial=True))
    if can_review:
        require(len(choices)==len(selected), "报告缺少销售原行")
        by_ref = {r["metricRef"]:r for r in rows}
        interval = focus.get("bucket", "全天" if q["grain"]=="day" else "全部时段")
        window = ("所选部门 · " if q.get("departmentIds") else "")+q["startDate"]+" 至 "+q["endDate"]+" · "+interval
        g.review = trial_graph(g, trial, choices, by_ref, stores, window, batch, None if "bucket" in focus else local)
        if "bucket" not in focus:
            require(g.number("coverage.balance") == sum(b["after"] for b in local["balances"]), "待归属余额与原行不符")
        # Use trial eligibility for every affected department, including its unchanged days.
        changed = {t["departmentId"] for t in trial if t["after"] != t["before"]}
        for t, cell in zip(trial, g.review["departments"]):
            if t["departmentId"] not in changed or not cell.get("rate"):
                continue
            store, dept = t["storeId"], t["departmentId"]
            groups[store,dept,"adjusted"].append((cell["rate"], cell["hours"], cell["after"],
                cell["name"]+" · "+cell["department"], by_ref[t["targetRef"]]))
    # Store each metric's actual cells, not just the scope of the query.
    # A combined rate must also carry partial and omitted cells forward.
    scope_rows = defaultdict(list)
    stores_in_result = set(analysis["versions"])
    for r in rows:
        if not r["unassigned"]:
            scope_rows[r["storeId"], r["departmentId"]].append(r)
            scope_rows["combined", r["departmentId"]].append(r)
    if len(stores_in_result) > 1:
        for (store, dept, field), entries in list(groups.items()):
            groups["combined", dept, field].extend(entries)
    for store, dept in returns:
        # Non-return cells contribute identically to both scenarios.
        retained = {cell_ref(e[4]):e for e in groups.get((store,dept,"retained"), [])}
        pooled = [retained.get(cell_ref(e[4]),e) for e in groups.get((store,dept,"profit"), [])]
        if pooled:
            groups[store,dept,"retained"] = pooled
    periods = {}
    batch_version = batch or digest(versions)
    dates = q["startDate"] if q["startDate"] == q["endDate"] else q["startDate"]+" 至 "+q["endDate"]
    window = focus.get("bucket", "全天" if q["grain"] == "day" else "全部时段")
    if window == "day":
        window = "全天"
    for key, entries in groups.items():
        store, dept, field = key
        if field in ("profit","retained") and (store,dept) in blocked_profit:
            continue
        if field.startswith("output.") and len(entries) != len(groups[store, dept, "sales"]):
            continue
        name = entries[0][3]
        if store == "combined":
            department = entries[0][4]["departmentName"] or dept or "整店"
            name = "同批授权门店 · " + department
        scope = f"{name} · {dates} · {window}"
        if q.get("version", 1) == 1:
            scope += " · 兼容版汇总"
        cells = {cell_ref(entry[4]):entry for entry in entries}
        visible_scope = stores_in_result if store == "combined" else {store}
        observed = {(r["storeId"], r["day"]) for r in scope_rows[store, dept]}
        missing_days = any((s, day) not in observed for s in visible_scope for day in analysis["versions"][s])
        partial = (missing_days or field in ("profit","retained") or len(cells) < len(scope_rows[store, dept])
                   or any(e[4]["coverage"] != "complete" or not metric_eligibility(e[4], field)["comparable"] for e in entries))
        periods[key] = dict(has_returns=(store,dept) in returns, cells=cells, scope=scope, partial=partial, version=batch_version,
                            stores={s: stores.get(s, s) for s in sorted(visible_scope)},
                            base=prefix + digest([*key, window]))
    return periods


def summarize(g, period, field, common=None):
    cells = period["cells"]
    entries = list(cells.values()) if common is None else [cells[key] for key in common["refs"]]
    g.scope = period["scope"]
    base = period["base"]
    included = {e[4]["storeId"] for e in entries}
    omitted = [name for store, name in period["stores"].items() if store not in included]
    records = ["未纳入本项的门店 · " + "、".join(omitted)] if omitted else []
    if common is not None:
        base += ".matched"
        g.scope += f" · 同期可比 {len(included)} 店 · {len(entries)} 个店日时段"
    elif period["partial"]:
        g.scope += " · 已核实小计"
    g.version = period["version"]
    numerator = [e[2] for e in entries]
    if field == "orders" and entries[0][4]["bucket"] != "day":
        # Different store-days are disjoint. Within a store-day, a single
        # positive cell needs no keys; multiple positive cells must be deduped.
        by_day = defaultdict(list)
        for _, _, node, _, row in entries:
            by_day[row["storeId"], row["day"]].append(node)
        numerator = []
        for key, nodes in by_day.items():
            positive = [n for n in nodes if g.number(n)]
            if len(positive) < 2:
                numerator.extend(nodes)
                continue
            if not all(g.nodes[n]["op"] == "distinct" for n in positive):
                return None
            sales = [sale for n in positive for sale in g.nodes[n]["inputs"]]
            numerator.append(g.node(base+"."+digest(key), "去重订单", "单", "distinct", sales))
    sample = g.nodes[numerator[0]]
    label = "本期判断后销售" if field == "adjusted" else sample["label"]
    total = g.node(base+".sum", label, sample["unit"], "sum", numerator)
    hours = g.node(base+".hours", "实际投入", "工时", "hour_sum", [e[1] for e in entries])
    if common is not None:
        require(g.number(total) == common["numerator"] and g.number(hours) == Decimal(common["seconds"])/3600,
                "人效比较的纳入金额、单量或秒数与分析不一致")
    rate = g.nodes[entries[0][0]]
    label = "判断后人时销售额" if field == "adjusted" else rate["label"]
    if period["has_returns"] and field in ("profit","retained"):
        label = "人时配方毛利（退菜冲减成本）" if field == "profit" else "人时配方毛利（已耗料）"
    return g.node(base+".rate", label, rate["unit"], "divide", [total, hours], records=records)


def build_evidence(facts: dict, analysis: dict) -> dict:
    require(analyze(facts) == analysis, "资料或判断变化，请重新分析")
    g = Graph()
    brief = facts.get("brief", {})
    focus = brief.get("focus", {})
    require(isinstance(focus, dict) and set(focus) <= {"storeId", "departmentId", "bucket"}
            and (not focus or focus.get("storeId"))
            and ("bucket" not in focus or isinstance(focus["bucket"], str) and focus["bucket"].strip()),
            "请核对门店、部门和时段筛选")
    current = period_graph(g, facts["current"], analysis["current"], "current.", focus)
    prior = period_graph(g, facts["baseline"], analysis["baseline"], "baseline.", focus) if "baseline" in facts else {}
    comparisons = {(c["storeId"], c["departmentId"]): c for c in analysis.get("comparisons", []) if c["bucket"] is None}
    summaries = {}
    for key, period in current.items():
        field = key[2]
        alias = field + "_per_hour"
        result = summarize(g, period, field)
        if result:
            summaries[(*key[:2], alias)] = result
        # A paired subset can have a provable count even when multiple
        # positive dayparts prevent deduplication across the full period.
        selection = comparisons.get(key[:2], {}).get(field)
        if key not in prior or not selection or selection["growth"] is None:
            continue
        new = summarize(g, period, field, selection["current"])
        old = summarize(g, prior[key], field, selection["baseline"])
        if not new or not old or g.number(old) <= 0:
            continue
        g.scope = g.nodes[new]["scope"]
        g.version = digest([g.nodes[new]["version"], g.nodes[old]["version"]])
        base = result or new
        diff = g.node(base+".difference", "较对照期变化", g.nodes[new]["unit"], "subtract", [new, old])
        growth = g.node(base+".growth", g.nodes[new]["label"]+"增幅", "倍", "divide", [diff, old],
                        growth=True, records=g.nodes[new]["records"])
        summaries[(*key[:2], alias+".growth")] = growth
    highlights = []
    scopes = {k[:2] for k in summaries}
    for (store, dept, alias), result in summaries.items():
        if focus and (store != focus["storeId"] or dept != focus.get("departmentId")):
            continue
        if not focus and len(scopes) > 1:
            continue
        g.nodes[alias] = g.nodes[result]
        highlights.append(alias)
    if focus and not highlights:
        # Keep the authorized raw inputs visible when this scope has no ratio.
        _, rows, _, _ = read_pages(facts["current"]["pages"])
        visible = {r["storeId"] for r in rows}
        require(any(not r["unassigned"] and r["departmentId"] == focus.get("departmentId")
                    and (r["storeId"] == focus["storeId"] or (focus["storeId"] == "combined" and len(visible)>1))
                    and r["bucket"] == focus.get("bucket", r["bucket"]) for r in rows),
                "选择的门店、部门或时段没有可用记录")
    for i, plan in enumerate(brief.get("parameters", [])):
        require(plan["basis"] and plan["reason"] and plan["author"] and all(ref in g.nodes for ref in plan["basis"]))
        g.scope = g.nodes[plan["basis"][0]]["scope"]
        g.version = digest(plan)
        highlights.append(g.node("plan."+str(i), "建议 · "+plan["label"], plan["unit"], "parameter",
                                 plan["basis"], value=plan["value"], source=plan["author"], records=[plan["reason"]]))
    copy = {k: brief[k] for k in ("title", "action", "check", "facts", "gaps") if k in brief}
    if g.gaps:
        copy["gaps"] = [*copy.get("gaps", []), *sorted(g.gaps)]
    # A withheld comparison is a local writing gap. Keep all other evidence
    # available for review and tell the author which sentence needs replacing.
    def withheld(ref):
        return ref not in g.nodes and re.fullmatch(r"(sales|orders|profit|retained|adjusted)_per_hour(\.growth)?", ref)
    if "facts" in copy:
        copy["facts"] = [ref for ref in copy["facts"] if not withheld(ref)]
        require(all(ref in g.nodes for ref in copy["facts"]), "判断缺少计算项")
    for name, fallback in (("title", "先核对本期投入和产出"), ("action", "核对销售和工时记录"), ("check", "按相同范围复查")):
        if name not in copy:
            continue
        missing = [ref for ref in re.findall(r"\{\{([^{}]+)\}\}", copy[name]) if withheld(ref)]
        if missing:
            copy.setdefault("rewrite", {})[name] = missing
            copy[name] = fallback
    graph = dict(version=1, analysis=digest(analysis), nodes=g.nodes, rows=g.rows, highlights=highlights, brief=copy)
    if g.review:
        graph["review"] = g.review
    validate(graph)
    return graph
