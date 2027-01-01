import sys
import unittest
from decimal import Decimal as D
from pathlib import Path
from copy import deepcopy
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from metrics import classify, thresholds
from prepare import prepare
import read_pos
import workbook

SCOPE = dict(source="pos", enterprise="模拟企业", store="测试门店", start="2026-11-01", end="2026-11-30")


def menu():
    orders = []
    items = []
    for n, people in (("001", 2), ("002", 4)):
        orders.append(
            dict(
                day=SCOPE["start"],
                number=n,
                state="已结账",
                people=people,
                mode="堂食",
                package=False,
                ref=n,
                status="balanced",
                dishIncome="50",
            )
        )
    for i, (n, name, q, p) in enumerate(
        [
            ("001", "甲", 1, 10),
            ("001", "甲", 2, 10),
            ("001", "乙", 1, 20),
            ("002", "乙", 1, 20),
            ("002", "丙", 1, 30),
        ]
    ):
        items.append(
            dict(
                day=SCOPE["start"],
                number=n,
                name=name,
                section="热菜",
                qty=q,
                price=p,
                sales=p * q,
                income=p * q,
                cost=D("0.4") * p,
                channel="店内销售",
                spec="标准",
                sku=name,
                spu=name,
                kind="单品",
                event="销售",
                status="matched",
                orderStatus="matched",
                ref=str(i),
            )
        )
    return dict(orders=orders, items=items, sources=[])


class MenuFacts(unittest.TestCase):
    def test_repeated_order_and_missing_cost(self):
        data = menu()
        f = prepare(deepcopy(data), SCOPE)
        s = f["summary"]
        self.assertEqual(
            [s[k] for k in ("orders", "rows", "units", "people", "revenue", "cost", "profit")],
            [2, 5, 6, 6, 100, 40, 60],
        )
        self.assertEqual({r["sku"]: r["penetration"] for r in f["products"]}, {"甲": 0.5, "乙": 1, "丙": 0.5})
        self.assertEqual([p["orders"] for p in f["pairs"]], [1, 1])
        self.assertIsNone(f["abc"]["profit"]["a"])
        for row in data["items"][:2]:
            row.update(cost=0, estimate=8)
        g = prepare(data, SCOPE)
        self.assertEqual(f["baskets"], g["baskets"])
        self.assertEqual((g["summary"]["coveredRevenue"], g["summary"]["profit"]), (70, 42))
        self.assertEqual(g["exclusions"][0]["income"], 30)

    def test_no_cross_channel_or_combo_leak(self):
        for reason, field in (
            ("POS 套餐整单", {"kind": "套餐明细"}),
            ("退单或部分退单", {"refund": "部分退"}),
            ("外带或非堂食", {"mode": "部分外带"}),
        ):
            data = menu()
            (data["items"][0] if "kind" in field else data["orders"][0]).update(field)
            f = prepare(data, SCOPE)
            self.assertEqual(f["summary"]["orders"], 1)
            self.assertEqual(f["summary"]["revenue"], 50)
            self.assertEqual({x["reason"] for x in f["exclusions"]}, {reason})
        d = menu()
        d["items"].append(dict(d["items"][0], channel="其他", kind="套餐明细"))
        self.assertEqual(prepare(d, SCOPE)["summary"]["revenue"], 100)

    def test_roles_and_unreliable_people_preserve_order_denominator(self):
        data = menu()
        data["orders"][0]["people"] = 1111
        data["items"][0].update(menuName="小号餐盒")
        data["items"][1].update(name="陌生特色酒饮", sku="drink")
        f = prepare(data, SCOPE, rules={"productRoles": [
            {"sku": "drink", "role": "core", "basis": "agent"},
            {"sku": "丙", "role": "accompaniment", "basis": "agent"},
        ]})
        self.assertEqual(f["summary"]["orders"], 2)
        self.assertEqual(f["summary"]["peopleOrders"], 1)
        self.assertEqual(f["summary"]["peopleIncome"], 50)
        self.assertEqual(f["summary"]["perPerson"], D("12.5"))
        self.assertEqual({p["sku"] for p in f["products"]}, {"乙", "drink"})
        self.assertEqual({e["sales"] for e in f["exclusions"]}, {10, 30})

    def test_same_drink_can_play_different_roles_and_packaging_stays_separate(self):
        for enterprise, basis, role, revenue in (
            ("甲企业", "agent", "core", 80),
            ("乙企业", "operator", "accompaniment", 70),
        ):
            data = menu()
            data["items"][0].update(sku="drink", name="特色麦啤")
            data["items"][1].update(sku="box", name="打包盒（小）")
            rules = {"productRoles": [{"sku": "drink", "role": role, "basis": basis}]}
            f = prepare(data, dict(SCOPE, enterprise=enterprise), rules=rules)
            self.assertEqual(f["summary"]["revenue"], revenue)
            self.assertNotIn("box", {r["sku"] for r in f["products"]})
            self.assertEqual(any(r["sku"] == "drink" for r in f["products"]), role == "core")

    def test_recognition_merges_only_pure_size_and_unions_clicks(self):
        data = menu()
        for i, spec in enumerate(("小份", "大份")):
            data["items"][i].update(sku=f"size{i}", spec=spec, unit="份")
        f = prepare(data, SCOPE)
        product, = [p for p in f["recognitionProducts"] if len(p["members"]) == 2]
        self.assertEqual(product["orders"], 1)
        self.assertEqual(product["revenue"], 30)
        self.assertEqual(len(f["products"]), 4)
        self.assertEqual(f["summary"]["revenue"], 100)
        self.assertEqual({len(b) for b in f["recognitionBaskets"]}, {2})

    def test_people_correction_needs_authorized_count_rule(self):
        data = menu()
        data["items"][2].update(name="茶位", sku="tea", qty=8)
        f = prepare(deepcopy(data), SCOPE, rules={"perHead": ["茶位"]})
        self.assertEqual(f["summary"]["people"], 6)
        g = prepare(data, SCOPE, rules={"people": {"perHead": [
            {"sku": "tea", "requiredPerGuest": True, "adjustmentsConfirmed": True}
        ]}})
        self.assertEqual(g["summary"]["people"], 12)
        self.assertEqual(g["peopleAudit"][0]["originalPeople"], 2)
        self.assertEqual(g["summary"]["orders"], 2)

    def test_cost_snapshot_is_opt_in_and_same_price_specs_stay_separate(self):
        d = menu()
        r = d["items"][0]
        r.update(spec="小", sku=None, status="unresolved")
        d["items"][1].update(spec="大", sku=None, status="unresolved")
        scope = dict(SCOPE, source="smedc")
        snap = {
            "menus": [],
            "cards": [],
            "sources": [dict(kind="store_cost_cards", hash="1" * 64)],
            "cardDate": "2026-12-01",
            "menuDate": "2026-12-01",
        }
        for spec, sku, cost in [("小", "01", 6), ("大", "02", 8)]:
            snap["menus"].append(
                {
                    "来源工作表": "菜品",
                    "菜品编码（SPUID）": "甲",
                    "菜品编码（SKUID）": sku,
                    "规格名称": spec,
                    "预估成本": "99",
                }
            )
            snap["cards"].append(
                {
                    "菜品SPU编码": "甲",
                    "菜品SKU编码": sku, "菜品名称": "甲", "菜品规格": spec,
                    "是否配置成本卡": "是",
                    "菜品是否删除": "否",
                    "合计成本(含税)": cost,
                    "加工份数": 2,
                    "原始行号": "4",
                }
            )
        self.assertIsNone(prepare(deepcopy(d), scope)["summary"]["profit"])
        f = prepare(deepcopy(d), scope, snapshot=snap)
        self.assertEqual(f["summary"]["cost"], 11)
        self.assertEqual(f["mode"], "simulation")
        self.assertEqual({v["sku"] for v in f["products"]}, {"01", "02"})
        r["spec"] = "--"
        self.assertEqual(prepare(d, scope, snapshot=snap)["summary"]["cost"], 8)

    def test_order_denominator_and_zero_evidence(self):
        d = menu()
        for row in d["items"][:3]:
            row.update(income=0)
        evidence = dict(
            SCOPE, sku="04", spu="4", name="丁", price=10, confirmedFullPeriod=True, evidence="全期销售清单"
        )
        f = prepare(deepcopy(d), SCOPE, rules={"inStock": [evidence]})
        self.assertEqual(f["summary"]["orders"], 2)
        self.assertEqual([p["saleState"] for p in f["products"] if p["name"] == "丁"], ["全期在售"])
        self.assertEqual(f["products"][0]["penetration"], 0.5)
        d["missingDays"] = ["2026-11-10"]
        g = prepare(d, SCOPE, rules={"inStock": [evidence]})
        self.assertEqual(next(p for p in g["products"] if p["name"] == "丁")["saleState"], "销售覆盖不足")

    def test_gross_and_net_adjustments_do_not_double_deduct(self):
        d = menu()
        d["items"] = [d["items"][0]]
        row = d["items"][0]
        row.update(qty=3, sales=30, income=10, returnQty=1, giftQty=1)
        gross = prepare(deepcopy(d), SCOPE, rules={"quantitySemantics": "gross_disjoint"})
        row.update(qty=1, sales=10)
        net = prepare(deepcopy(d), SCOPE, rules={"quantitySemantics": "net"})
        unknown = prepare(d, SCOPE)
        self.assertEqual((gross["summary"]["units"], gross["summary"]["revenue"]), (1, 10))
        self.assertEqual(gross["summary"]["profit"], net["summary"]["profit"])
        self.assertEqual(unknown["summary"]["orders"], 2)
        self.assertIsNone(unknown["products"][0]["daily"])
        self.assertIsNone(unknown["summary"]["profit"])

    def test_section_opportunity_and_leave_one_out(self):
        d = menu()
        for order in d["orders"]:
            order.update(people=8, segment="晚餐")
        rows = [
            dict(SCOPE, section="热菜", segment="晚餐", confirmedFullPeriod=True,
                 evidence="同期可点清单", sku=sku, spu=sku, name=sku, unit="份")
            for sku in ("甲", "乙", "丙", "丁", "戊", "己", "庚", "辛")
        ]
        rules = {"inStock": rows, "sectionAvailability": [
            dict(SCOPE, name="热菜", segment="晚餐", complete=True, evidence="完整板块名单"),
            dict(SCOPE, name="热菜", segment="早餐", complete=True, evidence="完整板块名单"),
        ]}
        f = prepare(d, SCOPE, rules=rules)
        samples = {s["segment"]: s for s in f["sectionSamples"]}
        self.assertEqual(samples["早餐"]["eightOrders"], 0)
        self.assertIsNone(samples["早餐"]["recommendation"])
        self.assertEqual(samples["晚餐"]["eightOrders"], 2)
        self.assertEqual(samples["晚餐"]["status"], "confirmed")
        self.assertEqual(samples["晚餐"]["recommendation"], 10)

        d = menu()
        for order in d["orders"]:
            order.update(people=8, segment="晚餐")
        d["items"] = [d["items"][0], *[dict(d["items"][-1], name=sku, sku=sku, spu=sku)
                                       for sku in ("乙", "丙", "丁")]]
        f = prepare(d, SCOPE, rules=rules)
        dinner = next(v for v in f["sectionSamples"] if v["segment"] == "晚餐")
        self.assertEqual(dinner["status"], "unstable")
        self.assertEqual((dinner["minimum"], dinner["maximum"]), (5, 15))
        self.assertIsNone(dinner["recommendation"])

    def test_sku_unit_conflict_freezes_only_cost_until_conversion(self):
        data = menu()
        data["items"] = data["items"][:2]
        first, second = data["items"]
        for row, unit, qty in ((first, "斤", 1), (second, "两", 20)):
            row.update(unit=unit, qty=qty, nativeV2=True,
                       storeCard={"configured": True, "unitCost": "4", "outputUnit": "斤"})
        scope = dict(SCOPE, source="smedc")
        f = prepare(deepcopy(data), scope)
        self.assertEqual((f["summary"]["orders"], f["summary"]["revenue"], f["summary"]["cost"]),
                         (2, 30, 4))
        g = prepare(data, scope, rules={"unitConversions": [
            {"sku": "甲", "from": "两", "to": "斤", "factor": "0.1", "evidence": "已核销售与出品单位"}
        ]})
        self.assertEqual((g["summary"]["revenue"], g["summary"]["cost"]), (30, 12))
        self.assertEqual({p["unit"] for p in g["products"]}, {"斤", "两"})
        self.assertEqual(len(g["recognitionProducts"]), 2)

    def test_standard_projection_retains_meal_roster_and_people_slice(self):
        d = menu()
        d["orders"][0].update(people=8, segment="晚餐")
        d["orders"][1].update(people=1111, dishIncome=10, segment="晚餐")
        rules = {"inStock": [
            dict(SCOPE, section="热菜", segment="晚餐", confirmedFullPeriod=True,
                 evidence="同期可点清单", sku=sku, spu=sku, name=sku, unit="份")
            for sku in ("甲", "乙", "丙", "丁")
        ], "sectionAvailability": [
            dict(SCOPE, name="热菜", segment="晚餐", complete=True, evidence="完整板块名单")
        ]}
        f = prepare(d, SCOPE, rules=rules)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "projection.xlsx"
            workbook.write(path, d, f)
            projected = read_pos.load(path, *(SCOPE[k] for k in ("enterprise", "store", "start", "end")))
            g = prepare(projected, SCOPE)
        self.assertEqual(f["sectionSamples"], g["sectionSamples"])
        self.assertEqual(f["peopleAudit"], g["peopleAudit"])
        self.assertEqual(f["summary"]["perPerson"], g["summary"]["perPerson"])

    def test_separate_super_products_and_boundary(self):
        values = [9] * 4 + [7] * 4 + [5] * 4 + [4] * 4
        r = [dict(id=str(i), revenue=D(v), profit=D(v), qty=1, coveredQty=1) for i, v in enumerate(values)]
        abc = classify(r)
        self.assertEqual(abc["profit"]["k"], 6)
        self.assertEqual(abc["revenue"]["b"], D(1) / 16)
        self.assertEqual([p["abc"] for p in r], ["AA"] * 4 + ["BB"] * 4 + ["CC"] * 8)
        r[0]["profit"] = D(30)
        r[1]["revenue"] = D(30)
        a = classify(r)
        self.assertEqual(a["profit"]["super"], ["0"])
        self.assertEqual(a["revenue"]["super"], ["1"])
        self.assertIsNone(thresholds([], "profit")["a"])

    def test_zero_price_and_summary_do_not_imply_orders(self):
        d = menu()
        d.update(standard=True, summaryOnly=True, orders=[])
        d["items"][0]["price"] = 0
        f = prepare(d, SCOPE)
        self.assertEqual(f["summary"]["rows"], 5)
        self.assertIsNone(f["summary"]["orders"])
        self.assertEqual(f["pairs"], [])
