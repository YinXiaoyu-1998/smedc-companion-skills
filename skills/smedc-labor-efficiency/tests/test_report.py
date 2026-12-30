from copy import deepcopy
from decimal import Decimal
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from analyze import analyze
from evidence import build_evidence
from report import render_report
from test_analysis import row, HOT, STORE, DAY
from test_decisions import v2, sale, example


def lunch(personal=True):
    rows, details = [], {}
    for i, (sales, workers, count) in enumerate([(440, "ab", 8), (950, "abc", 25)]):
        bucket = ["10:00–12:00", "12:00–14:00"][i]
        rows.append(row(sales=sales, orders=2, hours=len(workers)*2, departmentId=HOT,
                        departmentName="面档", bucket=bucket, people=len(workers)))
        lines = [sale(f"{i}-A", 200, f"A{i}", qty="10"),
                 sale(f"{i}-B", count*30, f"B{i}", qty=str(count))]
        if personal:
            for person in workers:
                lines.append(dict(kind="hours", workerRef=person*64, reference=f"p{i}-{person}",
                                  seconds=7200, departmentId=HOT, source="lecai",
                                  intervals=[dict(start=f"{DAY}T0{2+i*2}:00:00Z", end=f"{DAY}T0{4+i*2}:00:00Z")]))
        details[f"group-{i}"] = lines
    data = v2(rows, details, personal, "hour")
    data.update(storeNames={STORE:"示例店"}, offline=dict(hours=personal, sales=True))
    return dict(current=data, brief=dict(title="面档午市先保留高峰支援", action="店长下次开餐前确认备料交接",
                                         check="对照同星期等餐时长，积单时恢复原岗", facts=["sales_per_hour"]))


def recompute(graph, key):
    node = graph["nodes"][key]
    values = [recompute(graph, child) for child in node["inputs"]]
    if node["op"] == "sum":
        return sum(values)
    if node["op"] == "divide":
        return values[0] / values[1]
    if node["op"] == "multiply":
        return values[0] * values[1]
    return Decimal(node["value"])


class ReportTests(unittest.TestCase):
    def render(self, evidence, analysis):
        with TemporaryDirectory() as root:
            output = Path(root) / "local.html"
            render_report(evidence, analysis, output)
            return output.read_text(encoding="utf-8")

    def test_recursive_139(self):
        facts = lunch()
        analysis = analyze(facts)
        graph = build_evidence(facts, analysis)
        self.assertEqual(recompute(graph, "sales_per_hour"), 139)
        money, hours = graph["nodes"]["sales_per_hour"]["inputs"]
        self.assertEqual(recompute(graph, money), 1390)
        self.assertEqual(recompute(graph, hours), 10)
        for key, expected in [(money, [440, 950]), (hours, [4, 6])]:
            parts = graph["nodes"][key]["inputs"]
            self.assertEqual([recompute(graph, k) for k in parts], expected)
        html = self.render(graph, analysis)
        self.assertIn("7200", html)
        self.assertIn("面档午市先保留", html)
        self.assertNotIn("http://", html)
        for mode in ["missing", "cycle", "tamper"]:
            bad = deepcopy(graph)
            if mode == "missing":
                del bad["nodes"][money]
            elif mode == "cycle":
                bad["nodes"][money]["inputs"].append("sales_per_hour")
            else:
                bad["nodes"][money]["value"] = "42"
            with self.assertRaisesRegex(ValueError, f"{money}|sales_per_hour"):
                self.render(bad, analysis)

    def test_no_hidden_personal_rows(self):
        data = lunch()
        data["current"]["offline"]["hours"] = False
        data["current"]["pages"][0]["response"]["rows"][0]["privateName"] = "PRIVATE"
        for sample in (data, lunch(False)):
            analysis = analyze(sample)
            html = self.render(build_evidence(sample, analysis), analysis)
            for forbidden in ("PRIVATE", "p0-a", "workerRef", "02:00:00Z", "a"*64):
                self.assertNotIn(forbidden, html)
            self.assertIn("139", html)

    def test_one_collapsed_gap_drawer(self):
        data = lunch()
        data["brief"]["gaps"] = ["缺少等餐记录", "缺少等餐记录"]
        analysis = analyze(data)
        html = self.render(build_evidence(data, analysis), analysis)
        self.assertEqual(html.count("<details"), 1)
        self.assertNotIn("<details open", html)
        self.assertEqual(html.count("缺少等餐记录"), 1)

    def test_local_period_and_parameter(self):
        block, decision = example()
        block.update(decisions=[decision], offline=dict(sales=True))
        data = dict(current=block, brief=dict(title="核对出品", action="值班经理午市核对", check="比较出餐时间",
                    facts=["sales_per_hour"], parameters=[dict(label="试调", unit="分钟", value="30",
                    reason="沿用班次分段", author="店长", basis=["sales_per_hour"])]))
        analysis = analyze(data)
        graph = build_evidence(data, analysis)
        html = self.render(graph, analysis)
        self.assertIn("核对同店菜单及工位", html)
        self.assertIn("沿用班次分段", html)
        data["current"]["pages"][0]["response"]["rows"][0]["version"] = "stale"
        with self.assertRaises(ValueError):
            build_evidence(data, analysis)

    def test_501_across_pages_deduplicates_orders(self):
        facts = lunch(False)
        block = facts["current"]
        r = block["pages"][0]["response"]["rows"][0]
        r.update(sales=501, orders=1, salesPerHour=Decimal("125.25"), ordersPerHour=Decimal(".25"))
        p = block["contributions"][0]
        p["response"].update(rows=[sale(f"row-{j}", 1, "order") for j in range(500)], nextCursor="next",
                             total=dict(sales=501,orders=1,seconds=14400), subtotal=dict(sales=500,orders=1,seconds=None))
        last = deepcopy(p)
        last["request"]["cursor"] = "next"
        last["response"].update(nextCursor=None, subtotal=dict(sales=1,orders=1,seconds=None),rows=[sale("last",1,"order")])
        block["contributions"].append(last)
        graph = build_evidence(facts, analyze(facts))
        self.assertEqual(Decimal(graph["nodes"]["orders_per_hour"]["value"]), Decimal("0.3"))
        last["response"]["rows"][0]["reference"] = "row-0"
        with self.assertRaises(ValueError):
            analyze(facts)

    def test_recipe_and_coverage_match_one_sale(self):
        from hashlib import sha256
        import json
        from test_decisions import BATCH
        reference = "b"*64+"#4"
        identity = dict(sku="01", spu="001", menuRef="m"*64, costRef="c"*64,
                        basis="standard", version="v"*64, conversion="1")
        sale_row = dict(sale(reference,100,"A",qty="10"), income="80", menuEvidence=identity)
        current = v2([row(departmentId=HOT,sales=100,orders=1,hours=1)], {"group-0":[sale_row]})
        current["pages"][0]["request"]["includeRecipeRefs"] = True
        current["contributions"][0]["request"]["includeRecipeRefs"] = True
        current["offline"] = dict(sales=True, costs=True)
        facts = dict(current=current, brief=lunch()["brief"])
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            current["menus"] = [dict(storeScope="scope",storeId=STORE,resultRef=BATCH,directory=tmp,
                                     fingerprint="fingerprint",authorizationScope="auth",asOf=DAY)]
            card = dict(reference="c"*64,source="store",day=DAY,version="cost-v1",sourceRef="cost#1",total="6",portions="2",
                        ingredients=[dict(sourceRow=2,name="原料甲",quantity="35",unit="克")])
            item = dict(day=DAY, ref=reference, nativeV3=True, storeCard=card, unit="份", netQuantity="10",
                        lineCost="30", conversion="1", orderRef="A", sku="01", spu="001",
                        orderMatch=dict(reference="A",channel="dine",status="matched"),
                        menuSource=dict(reference="m"*64),
                        attribution=dict(departmentId=HOT, status="assigned", basis="standard",version="v"*64))
            original = json.dumps(item).encode()
            (folder/"items.jsonl").write_bytes(original)
            manifest = dict(rulesVersion="menu-facts.v3",storeScope="scope", authorizationScope="auth",
                            mode="observed",source="smedc",fingerprint="fingerprint",asOf=DAY,
                            sources=[dict(kind="menuAnalysis",rules="menu-relations.v3"),
                                     dict(kind="item_sales",directoryStoreId=STORE,storeScope="scope",enterpriseKey="demo",
                                          day=DAY,hash="b"*64)],
                            files={"items.jsonl":sha256(original).hexdigest()})
            (folder/"manifest.json").write_text(json.dumps(manifest))
            graph = build_evidence(facts, analyze(facts))
            self.assertEqual(Decimal(graph["nodes"]["profit_per_hour"]["value"]),Decimal("50"))
            self.assertEqual(Decimal(graph["nodes"]["sales_per_hour"]["value"]),Decimal("100"))
            self.assertIn("原料甲",self.render(graph,analyze(facts)))
            for field, value in (("directoryStoreId", "other-store"), ("enterpriseKey", "other-enterprise"),
                                 ("hash", "c"*64)):
                invalid = deepcopy(manifest)
                invalid["sources"][1][field] = value
                (folder/"manifest.json").write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    build_evidence(facts, analyze(facts))
            (folder/"manifest.json").write_text(json.dumps(manifest))
            (folder/"manifest.json").write_text(json.dumps(dict(manifest,rulesVersion="menu-facts.v2")))
            legacy = build_evidence(facts,analyze(facts))
            self.assertNotIn("profit_per_hour",legacy["nodes"])
            self.assertEqual(Decimal(legacy["nodes"]["sales_per_hour"]["value"]),100)
            self.assertIn("重新清洗",legacy["brief"]["gaps"][0])
            (folder/"manifest.json").write_text(json.dumps(manifest))
            line = current["contributions"][0]["response"]["rows"][0]
            for update in (dict(orderRef="old"),dict(sku="02"),dict(spu="002"),
                           dict(netQuantity="9"),dict(conversion="10"),
                           dict(storeCard={**card,"reference":"x"*64}),
                           dict(menuSource=dict(reference="x"*64)),
                           dict(attribution={**item["attribution"],"version":"x"*64}),
                           dict(attribution={**item["attribution"],"departmentId":"old"})):
                stale = json.dumps({**item,**update}).encode()
                (folder/"items.jsonl").write_bytes(stale)
                changed=deepcopy(manifest)
                changed["files"]["items.jsonl"]=sha256(stale).hexdigest()
                (folder/"manifest.json").write_text(json.dumps(changed))
                checked = build_evidence(facts,analyze(facts))
                self.assertNotIn("profit_per_hour", checked["nodes"],update)
                self.assertEqual(Decimal(checked["nodes"]["sales_per_hour"]["value"]),100)
            (folder/"manifest.json").write_text(json.dumps(manifest))
            (folder/"items.jsonl").write_bytes(original)
            for unit in ("份", None):
                negative = deepcopy(facts)
                batch = negative["current"]
                cr = batch["contributions"][0]["response"]
                cr["rows"].append(dict(sale("b"*64+"#5",-20,"A",qty="-2"), income="-20",unit=unit))
                cr["subtotal"]["sales"] = cr["total"]["sales"] = 80
                batch["pages"][0]["response"]["rows"][0].update(sales=80,salesPerHour=80)
                graph=build_evidence(negative,analyze(negative))
                self.assertEqual(Decimal(graph["nodes"]["sales_per_hour"]["value"]),80)
                self.assertNotIn("profit_per_hour",graph["nodes"])
                self.assertTrue(any(n["value"]=="-20" and "冲销待核" in n["label"] for n in graph["nodes"].values()))
            line["income"] = None
            graph = build_evidence(facts, analyze(facts))
            self.assertNotIn("profit_per_hour", graph["nodes"])
            self.assertEqual(Decimal(graph["nodes"]["sales_per_hour"]["value"]), Decimal("100"))
            line["income"] = "0"
            self.assertEqual(Decimal(build_evidence(facts,analyze(facts))["nodes"]["profit_per_hour"]["value"]), -30)
            (folder/"items.jsonl").write_bytes(original+b" ")
            with self.assertRaises(ValueError):
                build_evidence(facts,analyze(facts))
            current["offline"]["costs"] = False
            self.assertNotIn("原料甲",self.render(build_evidence(facts,analyze(facts)),analyze(facts)))

    def test_same_order_across_departments_and_no_private_columns(self):
        from test_analysis import COLD
        rows = [row(departmentId=d,sales=40,orders=1,hours=2) for d in (HOT,COLD)]
        block = v2(rows, {"group-0":[sale("a",40,"A")], "group-1":[sale("b",40,"A",COLD)]})
        block.update(offline={"sales":True})
        facts = dict(current=block)
        graph = build_evidence(facts,analyze(facts))
        unique = [node for node in graph["nodes"].values() if node["label"] == "跨部门去重单量"]
        self.assertEqual([node["value"] for node in unique],["1"])

    def test_comparison_reuses_unrounded_amounts_and_hours(self):
        from test_analysis import block
        import json
        from workforce import decode
        facts = decode(json.dumps(dict(current=block([row()]), baseline=block([row("2026-12-15",1200,24)]))))
        graph = build_evidence(facts, analyze(facts))
        changes = [key for key in graph["highlights"] if key.endswith(".growth")]
        self.assertEqual(Decimal(graph["nodes"][changes[0]]["value"]), Decimal("-.1"))

    def test_prose_has_no_unverified_numbers(self):
        data = lunch(False)
        for title in ("人时销售 888 元", "销售 {{unknown}}"):
            data["brief"]["title"] = title
            result = analyze(data)
            with self.assertRaises(ValueError):
                self.render(build_evidence(data, result), result)
        data["brief"]["title"] = "午市 {{sales_per_hour}}，先维持峰时支援"
        result = analyze(data)
        self.assertIn('class="inline" data-key="sales_per_hour"', self.render(build_evidence(data, result), result))

    def test_period_trial_keeps_unchanged_group_days(self):
        from test_decisions import BATCH
        rows = [row(day="2026-12-21", departmentId=HOT, sales=800, orders=1, hours=8, ordersPerHour=0.13),
                row(day=DAY, departmentId=HOT, sales=60, orders=1, hours=2),
                row(day=DAY, unassigned=True, sales=40, orders=1, hours=1)]
        block = v2(rows, {"group-0":[sale("prior",800,"old")],"group-1":[sale("current",60,"A")],
                          "group-2":[sale("today",40,"A",None)]})
        _, target, source = block["pages"][0]["response"]["rows"]
        block["decisions"] = [dict(resultRef=BATCH, metricRef=source["metricRef"], reference="today",
                              targetRef=target["metricRef"], basis=["current"], reason="同店档口未变",
                              counterexample="核对营业品类", match="department")]
        block["offline"] = {"sales":True}
        facts = dict(current=block)
        graph = build_evidence(facts, analyze(facts))
        self.assertEqual(Decimal(graph["nodes"]["sales_per_hour"]["value"]),86)
        self.assertEqual(Decimal(graph["nodes"]["adjusted_per_hour"]["value"]),90)

    def test_comparison_matches_stores_days_buckets_and_sources(self):
        from test_analysis import OTHER
        stores = [STORE, OTHER, "00000000-0000-4000-8000-000000000005"]
        def period(day, sales, missing=False):
            rows = [row(day, n, 1, 1, storeId=s, departmentId=HOT) for s, n in zip(stores, sales)]
            if missing:
                rows[-1].update(coverage="unavailable", seconds=None, people=None,
                                warnings=["missing_attendance"], salesPerHour=None, ordersPerHour=None)
            data = v2(rows, {})
            page = data["pages"][0]
            page["request"]["storeIds"] = stores
            page["response"]["totals"].update(storeDays=3, availableStoreDays=3-missing)
            return data

        for low_or_high in (30, 900):
            amounts = [300, 300, low_or_high]
            facts = dict(current=period(DAY, amounts, True), baseline=period("2026-12-15", amounts),
                         brief=dict(focus=dict(storeId="combined", departmentId=HOT)))
            graph = build_evidence(facts, analyze(facts))
            nodes = graph["nodes"]
            self.assertEqual(recompute(graph, "sales_per_hour"), 300)
            growth = [nodes[k] for k in graph["highlights"] if k.endswith(".growth")]
            self.assertEqual(len(growth), 2)
            for n in growth:
                self.assertEqual(Decimal(n["value"]), 0)
                self.assertIn("2 店", n["scope"])
            self.assertIn("已核实小计", nodes["sales_per_hour"]["scope"])
            for r in facts["baseline"]["pages"][0]["response"]["rows"]:
                r.update(source="native")
            self.assertFalse(any(k.endswith(".growth") for k in build_evidence(facts, analyze(facts))["nodes"]))

    def test_growth_pairs_each_metric_on_same_weekday_and_bucket(self):
        def period(day, second, missing_orders=False):
            records = [row(day, 100, 1, 1, departmentId=HOT, bucket="午市"),
                       row(day, second, 4, 1, departmentId=HOT, bucket="晚市")]
            if missing_orders:
                records[-1].update(coverage="partial", ordersPerHour=None, warnings=["unverified_order"])
            return v2(records, {}, grain="meal")
        facts = dict(current=period(DAY, 300, True), baseline=period("2026-12-15", 100))
        nodes = build_evidence(facts, analyze(facts))["nodes"]
        self.assertEqual(Decimal(nodes["sales_per_hour.growth"]["value"]), 1)
        self.assertEqual(Decimal(nodes["orders_per_hour.growth"]["value"]), 0)
        facts["baseline"] = period("2026-12-14", 100)
        self.assertFalse(any(k.endswith(".growth") for k in build_evidence(facts, analyze(facts))["nodes"]))
        page = facts["baseline"]["pages"][0]
        page["request"].pop("version")
        page["response"].pop("version")
        with self.assertRaisesRegex(ValueError, "版本"):
            analyze(facts)

    def test_focus_selects_real_meal_and_rejects_unknown_scope(self):
        data = v2([row(sales=n, orders=10, hours=2, bucket=b, departmentId=HOT, departmentName="面档")
                   for n,b in [(200,"午市"), (600,"晚市")]], {}, grain="meal")
        facts = dict(current=data, brief=lunch()["brief"])
        for focus, value in [({"bucket":"午市"},100), ({"bucket":"晚市"},300), ({},200)]:
            facts["brief"]["focus"] = dict(storeId=STORE, departmentId=HOT, **focus)
            graph = build_evidence(facts, analyze(facts))
            self.assertEqual(recompute(graph, "sales_per_hour"), value)
            if focus:
                self.assertIn(focus["bucket"], graph["nodes"]["sales_per_hour"]["scope"])
                self.assertTrue(all(focus["bucket"] in r["scope"] for r in graph["rows"]))
        for bad in ({"bucket":"早餐"}, {"meal":"午市"}, {"bucket":""}):
            facts["brief"]["focus"] = dict(storeId=STORE, departmentId=HOT, **bad)
            with self.assertRaises(ValueError):
                build_evidence(facts, analyze(facts))

    def test_verified_idle_time_and_unavailable_quantities(self):
        rows = [row(sales=n, orders=int(n>0), hours=1, departmentId=HOT, bucket=b)
                for n,b in [(100,"10:00–11:00"), (0,"11:00–12:00")]]
        data = v2(rows, {"group-0":[sale("a",100,"o1",qty="10")], "group-1":[]}, grain="hour")
        data["offline"] = {"sales":True}
        facts = dict(current=data)
        graph = build_evidence(facts, analyze(facts))
        self.assertEqual(recompute(graph, "sales_per_hour"), 50)
        self.assertEqual(recompute(graph, "orders_per_hour"), Decimal("0.5"))
        self.assertEqual(recompute(graph, "output.份_per_hour"), 5)
        data["contributions"].pop()
        graph = build_evidence(facts, analyze(facts))
        self.assertNotIn("output.份_per_hour", graph["nodes"])
        self.assertEqual(recompute(graph, "sales_per_hour"), 50)

    def test_trial_cannot_reopen_overlapping_window(self):
        data, decision = example()
        for record in data["pages"][0]["response"]["rows"]:
            record.update(coverage="partial", warnings=["overlapping_window"], salesPerHour=None, ordersPerHour=None)
        data.update(decisions=[decision], offline={"sales":True})
        facts = dict(current=data)
        result = analyze(facts)
        after = result["current"]["local"]["groups"][0]["after"]
        self.assertEqual(after["sales"], 80)
        self.assertIsNone(after["salesPerHour"])
        self.assertIsNone(after["ordersPerHour"])
        graph = build_evidence(facts, result)
        self.assertFalse(graph["highlights"])

    def test_meal_gap_retains_raw_hours_and_amounts_without_projecting_growth(self):
        def meal(day, sales, orders, **patch):
            return v2([row(day, sales, orders, 2, bucket="午市", departmentId=HOT, **patch)], {}, grain="meal")
        for old in (True, False):
            current = meal(DAY, 100, 1, coverage="partial", warnings=["missing_order_time"], missingTimeOrders=1)
            r = current["pages"][0]["response"]["rows"][0]
            if not old:
                r.update(salesPerHour=None, ordersPerHour=None, metricCoverage={
                    k:dict(state="partial", reasons=["missing_order_time"], unlocated=n)
                    for k,n in [("sales",500),("orders",1)]})
            facts = dict(current=current, baseline=meal("2026-12-15",600,2),
                         brief=dict(title="午市变化 {{sales_per_hour.growth}}", action="复核时刻",
                                    check="按同星期再查", focus=dict(storeId=STORE, departmentId=HOT, bucket="午市")))
            result = analyze(facts)
            graph = build_evidence(facts, result)
            self.assertFalse(any(k.endswith(".growth") for k in graph["nodes"]))
            values = {graph["nodes"][k]["label"]:Decimal(graph["nodes"][k]["value"]) for k in graph["rows"][0]["metrics"]}
            self.assertEqual(values["实际投入"], 2)
            self.assertIn(100, values.values())
            if not old:
                self.assertEqual(values["待定位销售额"], 500)
                self.assertEqual(values["待定位单量"], 1)
            html = self.render(graph, result)
            self.assertNotIn("午市变化", html)
            self.assertIn("复核时刻", html)
            self.assertIn("title",graph["brief"]["rewrite"])

    def test_mixed_sources_and_cross_period_order_keys(self):
        def period(day):
            rows = [row(day, 100, 1, 1, departmentId=HOT, bucket=b) for b in ("午市","晚市")]
            data = v2(rows, {f"group-{i}":[sale(f"item-{i}",100,"shared")] for i in (0,1)}, grain="meal")
            data["offline"] = {"sales":True}
            return data
        facts = dict(current=period(DAY), baseline=period("2026-12-15"))
        result = analyze(facts)
        selection = next(c for c in result["comparisons"] if c["bucket"] is None)
        self.assertEqual(selection["orders"]["current"]["numerator"], 1)
        self.assertEqual(selection["orders"]["current"]["seconds"], 7200)
        self.assertEqual(recompute(build_evidence(facts, result),"orders_per_hour"),Decimal(".5"))

    def test_paired_lunch_growth_survives_missing_full_day_order_keys(self):
        def period(day, buckets):
            return v2([row(day, 100, 1, 1, departmentId=HOT, bucket=b) for b in buckets],
                      {}, grain="meal")

        facts = dict(current=period(DAY, ["午市", "晚市"]), baseline=period("2026-12-15", ["午市"]),
                     brief=dict(title="午市人时单量增幅 {{orders_per_hour.growth}}",
                                action="复查备料", check="按同星期复查"))
        result = analyze(facts)
        self.assertEqual(result["comparisons"][0]["orders"]["growth"], 0)
        graph = build_evidence(facts, result)
        nodes = graph["nodes"]
        self.assertNotIn("orders_per_hour", nodes)
        self.assertIn("orders_per_hour.growth", graph["highlights"])
        growth = nodes["orders_per_hour.growth"]
        self.assertEqual(Decimal(growth["value"]), 0)
        diff, baseline = growth["inputs"]
        current, prior = nodes[diff]["inputs"]
        self.assertEqual(prior, baseline)
        for rate in (current, prior):
            orders, hours = nodes[rate]["inputs"]
            self.assertEqual([recompute(graph, key) for key in (orders, hours)], [1, 1])
            for key in (orders, hours):
                entry, = nodes[key]["inputs"]
                self.assertIn("午市", nodes[entry]["scope"])
        self.assertIn('class="inline" data-key="orders_per_hour.growth"', self.render(graph, result))

    def test_trial_uses_original_sales_even_when_one_order_spans_two_rows(self):
        block, decision = example()
        block.update(decisions=[decision], offline=dict(sales=True), storeNames={STORE: "河畔店"})
        block["pages"][0]["response"]["rows"][0]["departmentName"] = "煮档"
        for page in block["contributions"]:
            page["response"]["rows"][0].update(orderRef="RAW_ORDER", hidden="PRIVATE")
        facts = dict(current=block, brief=dict(title="先核对煮档", action="店长开市前查出品", check="复核同岗用时"))
        analysis = analyze(facts)
        graph = build_evidence(facts, analysis)
        n = graph["nodes"]
        self.assertTrue("coverage.candidate" in n)
        for key, amount in [("total",80), ("formal",40), ("candidate",80), ("verified",80),
                            ("paired",80), ("pending",0), ("formal.percent",50), ("candidate.rows",2)]:
            self.assertEqual(Decimal(n["coverage."+key]["value"]), amount)
        self.assertEqual({n[k]["source"] for k in n["coverage.candidate"]["inputs"]}, {"a","b"})
        transfer, = n[graph["review"]["departments"][0]["added"]]["inputs"]
        self.assertEqual([n[k]["source"] for k in n[transfer]["related"]], ["a"])
        trial = graph["review"]["departments"][0]
        self.assertEqual(recompute(graph,trial["after"]),80)
        self.assertEqual(recompute(graph,trial["added"]),40)
        self.assertEqual(recompute(graph,trial["rate"]),40)
        self.assertEqual(recompute(graph,trial["orders"]),1)
        self.assertEqual(recompute(graph,graph["review"]["scenario"]["without"]),40)
        page = self.render(graph,analysis)
        for token in ("RAW_ORDER", "PRIVATE"):
            self.assertNotIn(token,page)
        block["offline"]["sales"] = False
        graph = build_evidence(facts, analyze(facts))
        self.assertNotIn("coverage.total",graph["nodes"])
        self.assertNotIn("核对同店菜单及工位", self.render(graph,analyze(facts)))

    def test_unpaired_groups_keep_signed_amounts_but_do_not_display_a_rate(self):
        block, decision = example()
        block.update(decisions=[decision], offline=dict(sales=True))
        block["pages"][0]["response"]["rows"][0].update(seconds=0, salesPerHour=None, ordersPerHour=None)
        block["contributions"][0]["response"]["total"]["seconds"] = 0
        block["pages"][0]["response"]["rows"][1].update(sales=-40, orders=0)
        response = block["contributions"][1]["response"]
        response["rows"][0].update(amount="-40", quantity="-1", orderCounted=False)
        response["total"].update(sales=-40,orders=0)
        response["subtotal"].update(sales=-40,orders=0)
        facts = dict(current=block)
        graph = build_evidence(facts, analyze(facts))
        self.assertTrue("coverage.total" in graph["nodes"])
        self.assertNotIn("coverage.candidate.percent", graph["nodes"])
        for field,expected in [("total",0), ("unpaired.rows",2), ("paired.rows",0),
                               ("total.positive",40), ("total.negative",-40)]:
            self.assertEqual(Decimal(graph["nodes"]["coverage."+field]["value"]), expected)
        self.assertFalse(graph["review"]["departments"][0].get("rate"))

    def test_review_retains_pending_balance_and_distinguishes_unassigned_from_refund(self):
        from test_coverage import batch, supported, choice
        data = batch([supported(status="pending", orderRef=None, orderCounted=False),
                      supported("transfer"), supported("blocked", role="conflict")])
        data.update(offline=dict(sales=True), decisions=[choice(data),choice(data,reference="transfer")])
        facts = dict(current=data)
        graph = build_evidence(facts,analyze(facts))
        n = graph["nodes"]
        for field, expected in [("total",54), ("candidate",36), ("pending",18), ("verified",18),
                                ("paired",18), ("unresolved",18), ("balance",36)]:
            self.assertTrue("coverage."+field in n,field)
            self.assertEqual(Decimal(n["coverage."+field]["value"]), expected)
        self.assertEqual({n[k]["source"] for k in n["coverage.balance"]["inputs"]}, {"source","blocked"})
        self.assertIn("退款标记", str(n[n["coverage.pending"]["inputs"][0]]["records"]))
        self.assertIn("身份冲突", str(n[n["coverage.unresolved"]["inputs"][0]]["records"]))

    def test_no_trial_target_still_has_coverage_and_an_explanation(self):
        from test_coverage import batch, supported
        block = batch([supported(role="conflict")], target=False)
        block["offline"] = {"sales": True}
        facts = dict(current=block)
        graph = build_evidence(facts,analyze(facts))
        self.assertTrue("coverage.unresolved" in graph["nodes"])
        self.assertEqual(recompute(graph,"coverage.unresolved"),18)
        self.assertFalse(graph["review"]["departments"])

    def test_formal_fee_and_transfer_remain_separate_in_period_and_evidence(self):
        from test_coverage import batch, supported, choice, BATCH
        fee = supported("fee", "assigned", departmentId=HOT, status="assigned", item="餐具", code="Box", proofs=[], amount="8")
        data = batch([supported()], assigned=[fee])
        remove = dict(resultRef=BATCH,metricRef=data["pages"][0]["response"]["rows"][1]["metricRef"],
                      reference="fee", match="exclude",reason="餐具单列",counterexample="未含饮品")
        data.update(offline=dict(sales=True), decisions=[remove,choice(data)])
        facts = dict(current=data)
        graph = build_evidence(facts,analyze(facts))
        for row in graph["review"]["departments"]+graph["review"]["periods"]:
            self.assertEqual([recompute(graph,row[k]) for k in ("before","added","removed","after")], [8,18,8,18])
            self.assertTrue(row["removed"] in graph["nodes"][row["after"]]["related"])
        self.assertEqual(recompute(graph,"coverage.hours"),4)
        self.assertEqual(recompute(graph,"scenario.without"),0)

    def test_missing_or_partial_sales_do_not_support_full_coverage(self):
        data = lunch(False)
        data["current"]["contributions"].pop()
        graph = build_evidence(data,analyze(data))
        self.assertNotIn("review", graph)
        self.assertNotIn("coverage.total", graph["nodes"])
