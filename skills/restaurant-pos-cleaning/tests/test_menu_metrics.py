import sys
import unittest
from decimal import Decimal as D
from pathlib import Path
from copy import deepcopy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from metrics import classify, thresholds
from prepare import prepare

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
                    "菜品SKU编码": sku,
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
        with self.assertRaises(ValueError):
            prepare(d, SCOPE, rules={"inStock": [evidence]})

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
