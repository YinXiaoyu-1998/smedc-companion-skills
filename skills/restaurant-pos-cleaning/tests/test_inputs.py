"""Synthetic, offline input and workbook checks. No installed skill or launcher is required."""

import csv
import hashlib
import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import read_pos
import read_smedc
import workbook

ENTERPRISE = "Synthetic Food"
STORE = "演示一店"
DAY = "2026-04-13"
AT = "2026-04-14T05:00:00+08:00"
SCOPE = (ENTERPRISE, STORE, DAY, DAY)


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def csv_file(path, rows, codec="utf-8-sig"):
    with path.open("w", encoding=codec, newline="") as stream:
        csv.writer(stream).writerows(rows)
    return path


def export(base, dataset, fields, values, day=DAY):
    base.mkdir()
    path = csv_file(
        base / f"{dataset}_{day.replace('-', '')}_0000000000000000.csv",
        [fields, *[[r.get(k, "") for k in fields] for r in values]],
    )
    spec = {
        "fileName": path.name,
        "businessDate": day,
        "storeName": STORE,
        "rowCount": len(values),
        "checksumSha256": sha(path.read_bytes()),
        "byteSize": path.stat().st_size,
        "menuCoverage": {
            "version": 1,
            "complete": True,
            "observedAt": AT if dataset == "item_sales" else day + "T04:00:00+08:00",
            "datePolicy": "row_business_date" if dataset == "item_sales" else "observation_date",
        },
    }
    doc = {
        "dataset": dataset,
        "startDate": day,
        "endDate": day,
        "enterpriseName": ENTERPRISE,
        "partitionCount": 1,
        "totalRowCount": len(values),
        "files": [spec],
    }
    (base / "manifest.json").write_text(dump(doc), encoding="utf-8")
    return doc


def bundle(base, edit=None):
    raw = {
        "门店名称": STORE,
        "营业日期": DAY,
        "订单号": "001",
        "品项名称": "甲",
        "规格": "小",
        "单位": "份",
        "菜品大类": "热菜",
        "菜品编码": "01",
        "销售方式": "销售",
        "销售数量": "2",
        "销售金额(元)": "20",
        "品项收入(元)": "19",
        "原始行号": "4",
        "订单分类": "店内销售",
        "菜品类型": "单品",
    }
    doc = export(base, "item_sales", sorted(read_smedc.ITEM_FIELDS), [raw])
    spec = doc["files"][0]
    item = spec["checksumSha256"]
    order, coupon, menu, card = (c * 64 for c in "abc1")

    def dep(kind, key, stamp, day=DAY):
        return {
            "store": STORE,
            "day": day,
            "dataset": kind,
            "rows": 1,
            "bytes": spec["byteSize"],
            "hash": key,
            "observedAt": stamp,
        }

    prior = "2026-04-11T10:00:00+08:00"
    header = {
        "kind": "manifest",
        "schemaVersion": 1,
        "rules": "menu-relations.v1",
        "enterpriseKey": ENTERPRISE.lower(),
        "stores": [STORE],
        "startDate": DAY,
        "endDate": DAY,
        "timezone": "Asia/Shanghai",
        "asOf": AT,
        "scope": "current_partitions_observed_references",
        "fingerprint": "f" * 64,
        "files": [
            dep("item_sales", item, AT),
            dep("in_store_orders", order, None),
            dep("coupon_redemptions", coupon, AT),
            dep("store_dish_catalog", menu, prior, prior[:10]),
            dep("store_cost_cards", card, prior, prior[:10]),
        ],
    }

    def line(kind, **fields):
        return dict(kind=kind, storeName=STORE, businessDate=DAY, **fields)

    records = [
        header,
        line(
            "eventCoverage",
            days=[{"day": DAY, "status": "complete"}, {"day": "2026-04-14", "status": "unavailable"}],
        ),
        line(
            "coverage",
            menu=menu,
            menuObservedAt=prior,
            orderScope="settled_only",
            storeCostSnapshot=card,
            storeCostObservedAt=prior,
        ),
        line(
            "menu",
            row={
                "门店名称": STORE,
                "来源工作表": "菜品",
                "菜品编码（SKUID）": "009",
                "菜品编码（SPUID）": "01",
                "规格名称": "小",
            },
        ),
        line(
            "order",
            number="001",
            status="balanced",
            itemIncome="19",
            difference="0",
            candidates=[
                {
                    "reference": order + "#1",
                    "people": "3",
                    "mode": "堂食",
                    "state": "已结账",
                    "amount": "20",
                    "dishIncome": "19",
                    "refund": "--",
                }
            ],
        ),
        line(
            "item",
            reference=item + "#4",
            orderStatus="matched",
            order=order + "#1",
            spu="01",
            sku="009",
            spec="小",
            status="matched",
            candidates=["009"],
            cards=[],
            storeCard={
                "version": card,
                "sourceRow": "4",
                "configured": True,
                "uncertain": False,
                "unitCost": "4",
            },
            costStatus="candidate",
            alternativeConflict=False,
            exclusion=None,
        ),
        line("quality", sourceHash=sha(dump([item, order]).encode()), itemRows=1, orders=1),
        {
            "kind": "coupon",
            "storeName": STORE,
            "reference": coupon + "#4",
            "order": order + "#1",
            "orderDate": DAY,
            "status": "matched",
            "effective": True,
            "at": DAY + " 13:01:00",
            "project": "双人餐",
            "operation": "消费",
            "couponType": "团购券",
            "reversed": None,
        },
    ]
    if edit:
        edit({row["kind"]: row for row in records})
    rel = base / "menu-relations.jsonl"
    rel.write_text("".join(dump(line) + "\n" for line in records), encoding="utf-8")
    doc["menuAnalysis"] = {
        "schemaVersion": 1,
        "rules": "menu-relations.v1",
        "fingerprint": "f" * 64,
        "asOf": AT,
        "rowCount": len(records),
        "file": rel.name,
        "byteSize": rel.stat().st_size,
        "checksumSha256": sha(rel.read_bytes()),
    }
    (base / "manifest.json").write_text(dump(doc), encoding="utf-8")
    return base


class InputTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_identity_scope_and_gaps(self):
        path = bundle(self.root / "核对")
        data = read_smedc.load([path], ENTERPRISE, STORE, DAY, "2026-04-14")
        self.assertEqual(data["missingDays"], ["2026-04-14"])
        self.assertEqual(data["orders"][0]["number"], "001")
        self.assertIs(data["orders"][0]["package"], True)
        self.assertEqual(data["items"][0]["orderRef"], data["orders"][0]["ref"])
        self.assertEqual(data["items"][0]["storeCard"]["unitCost"], "4")
        self.assertEqual(data["items"][0]["income"], "19")
        self.assertEqual(len(data["coupons"]), 1)
        for directories, enterprise, store in [
            ([path, path], ENTERPRISE, STORE),
            ([path], "Other", STORE),
            ([path], ENTERPRISE, "其他店"),
        ]:
            with self.assertRaises(ValueError):
                read_smedc.load(directories, enterprise, store, DAY, DAY)

    def test_coupon_rules(self):
        for i, (project, kind, effective, wanted) in enumerate(
            [
                ("单人餐", "团购券", True, True),
                ("套餐", "代金券", True, None),
                ("工作餐储值", "团购券", True, None),
                ("甲", "套餐券", True, None),
                ("两人餐", "团购券", False, None),
                ("双人餐", "单品券", True, None),
            ]
        ):
            path = bundle(
                self.root / str(i),
                lambda d, p=project, k=kind, e=effective: d["coupon"].update(
                    project=p, couponType=k, effective=e
                ),
            )
            self.assertIs(read_smedc.load([path], *SCOPE)["orders"][0]["package"], wanted)

    def test_corrupt_file_and_forged_metadata(self):
        path = bundle(self.root / "base")
        csv_path = next(path.glob("*.csv"))
        csv_path.write_bytes(csv_path.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            read_smedc.load([path], *SCOPE)
        for i, edit in enumerate(
            [
                lambda d: d["item"].update(reference="a" * 64 + "#42"),
                lambda d: d["order"].update(number="1"),
                lambda d: d["item"]["storeCard"].update(version="a" * 64),
                lambda d: d["menu"]["row"].update(规格名称="大"),
                lambda d: d["coverage"].update(storeCostObservedAt=AT),
                lambda d: d["manifest"].update(schemaVersion=2),
                lambda d: d["manifest"].update(fingerprint="c" * 64),
                lambda d: d["manifest"].update(stores=["二店"]),
                lambda d: d["item"].update(orderStatus="missing", order=None),
            ]
        ):
            with self.subTest(case=i), self.assertRaises(ValueError):
                read_smedc.load([bundle(self.root / str(i), edit)], *SCOPE)

    def test_read_snapshots(self):
        menu = self.root / "menu"
        cost = self.root / "cost"
        export(
            menu,
            "store_dish_catalog",
            sorted(read_smedc.MENU_FIELDS),
            [
                {
                    "门店名称": STORE,
                    "来源工作表": "菜品",
                    "原始行号": "2",
                    "菜品编码（SPUID）": "01",
                    "菜品编码（SKUID）": "02",
                }
            ],
        )
        card = {
            "门店名称": STORE,
            "菜品SPU编码": "01",
            "菜品SKU编码": "02",
            "是否配置成本卡": "是",
            "菜品是否删除": "否",
            "加工份数": "2",
            "合计成本(含税)": "8",
        }
        export(
            cost,
            "store_cost_cards",
            sorted(read_smedc.CARD_FIELDS),
            [{**card, "原始行号": str(i)} for i in (4, 5)],
        )
        out = read_smedc.snapshots(menu, cost, ENTERPRISE, STORE)
        self.assertEqual(len(out["cards"]), 2)
        self.assertEqual(len(out["sources"]), 2)
        self.assertNotIn("菜品SKU编码", dump(out["sources"]))
        with self.assertRaises(ValueError):
            read_smedc.snapshots(menu, cost, ENTERPRISE, "另一店")

    def test_order_sheet_wins_over_repeated_lines_and_retains_missing_items(self):
        book = Workbook()
        sheet = book.active
        sheet.title = "账单"
        sheet.append(["营业日期", "订单号", "用餐人数", "订单状态", "用餐方式", "订单金额", "菜品收入（元）"])
        for number in ("000001", "000002"):
            sheet.append([DAY, number, 3, "已结账", "堂食", 54, 50])
        items = book.create_sheet("销售")
        items.append(["营业日期", "订单号", "菜品名称", "销量", "单价", "品项收入"])
        items.append([DAY, 1, "甲", 2, 12, 23])
        items["B2"].number_format = "000000"
        file = self.root / "关联.xlsx"
        book.save(file)
        result = read_pos.load(file, *SCOPE)
        self.assertEqual([o["dishIncome"] for o in result["orders"]], [50, 50])
        self.assertEqual(result["items"][0]["orderRef"], result["orders"][0]["ref"])
        self.assertEqual(result["items"][0]["income"], 23)
        self.assertEqual(result["items"][0]["number"], "000001")

    def test_conflicting_people_never_chosen_by_row_position(self):
        path = csv_file(
            self.root / "冲突.csv",
            [
                ["日期", "单号", "人数", "菜名", "销量", "单价"],
                [DAY, "001", 3, "甲", 1, 10],
                [DAY, "001", 4, "乙", 1, 20],
            ],
        )
        data = read_pos.load(path, *SCOPE)
        self.assertEqual([r["status"] for r in data["orders"]], ["ambiguous", "ambiguous"])
        self.assertTrue(all(i["orderStatus"] == "ambiguous" for i in data["items"]))
        with self.assertRaises(ValueError):
            read_pos.load([path, path], *SCOPE)

    def test_standard_zeroes_and_missing_costs_are_not_filtered(self):
        abc = csv_file(
            self.root / "结构.csv", [read_pos.ABC, ["甲", 0, "", 1, "类", ""], ["乙", 12, 2, 2, "类", ""]]
        )
        orders = csv_file(
            self.root / "点菜.csv",
            [read_pos.ORDERING, ["001", DAY, "甲", 1, 0, "类", 2], ["001", DAY, "乙", 2, 11, "类", 2]],
        )
        result = read_pos.load([orders, abc], *SCOPE)
        self.assertTrue(result["standard"])
        self.assertEqual([r["cost"] for r in result["items"]], [None, 2])
        self.assertEqual([r["price"] for r in result["items"]], [0, 11])
        self.assertEqual([r["abcPrice"] for r in result["items"]], [0, 12])

    def test_pos_mapping_decimal_and_grain(self):
        path = csv_file(
            self.root / "销售.csv",
            [
                ["收银导出"],
                [
                    "门店",
                    "时间",
                    "小票",
                    "用餐人数",
                    "商品名称",
                    "数量",
                    "销售单价",
                    "订单金额",
                    "品项收入(元)",
                    "菜品类型",
                    "退菜数量",
                    "桌台区域",
                ],
                [STORE, "2026-04-14 04:01:00", "00009", 3, "甲", 1, 10, 23, "9.50", "单品", "0", "大厅"],
                [STORE, "2026-04-14 04:01:00", "00009", 3, "乙", 1, 14, 23, "13.5", "套餐明细", "1", "大厅"],
                ["另一店", "2026-04-14 04:01:00", "00009", 3, "甲", 1, 10, 23, "9.50", "单品", "0", "大厅"],
            ],
            "gb18030",
        )
        config = {"fields": {"day": "时间", "number": "小票"}, "cutoff": "05:00"}
        data = read_pos.load(path, *SCOPE, mapping=config)
        self.assertEqual(len(data["orders"]), 1)
        self.assertEqual(data["orders"][0]["amount"], Decimal(23))
        self.assertEqual(data["orders"][0]["number"], "00009")
        self.assertEqual(data["items"][1]["kind"], "套餐明细")
        self.assertEqual(data["items"][1]["returnQty"], 1)
        self.assertEqual(data["items"][0]["income"], Decimal("9.50"))
        self.assertEqual(data["items"][0]["area"], "大厅")
        self.assertTrue(data["warnings"])

    def test_summary_only_and_formula(self):
        path = csv_file(self.root / "abc.csv", [read_pos.ABC, ["甲", 12, "", 10, "热菜", ""]])
        data = read_pos.load(path, *SCOPE)
        self.assertTrue(data["summaryOnly"])
        self.assertFalse(data["orders"])
        self.assertIsNone(data["items"][0]["cost"])
        book = Workbook()
        book.active.append(list(read_pos.ORDERING))
        book.active.append(["001", DAY, "甲", "=1+2", 2, "主菜", 2])
        book.save(self.root / "公式.xlsx")
        with self.assertRaises(ValueError):
            read_pos.load(self.root / "公式.xlsx", *SCOPE)

    def test_workbook_recovery_of_equal_price_skus_and_empty_baskets(self):
        data = read_pos.load(
            csv_file(
                self.root / "pos.csv",
                [
                    [
                        "门店",
                        "营业日期",
                        "订单号",
                        "用餐人数",
                        "订单状态",
                        "用餐方式",
                        "订单分类",
                        "菜品编码",
                        "菜品SKU编码",
                        "品项名称",
                        "规格",
                        "菜品大类",
                        "销售数量",
                        "单价",
                        "销售金额(元)",
                        "品项收入(元)",
                        "成本",
                        "主食材",
                        "味型",
                    ],
                    *[
                        [
                            STORE,
                            DAY,
                            number,
                            3,
                            "已结账",
                            "堂食",
                            "店内销售",
                            "007",
                            sku,
                            "=甲",
                            spec,
                            "菜",
                            1,
                            12,
                            12,
                            11,
                            4,
                            "原料",
                            "鲜",
                        ]
                        for number, sku, spec in [
                            ("0001", "009", "大"),
                            ("0001", "010", "小"),
                            ("0002", "009", "大"),
                        ]
                    ],
                ],
            ),
            *SCOPE,
        )
        products = []
        for i, item in enumerate(data["items"]):
            item.update(
                model=i != 2, reason="待核" if i == 2 else "", product=item["sku"], label="=甲" + item["spec"]
            )
            if i != 2:
                products.append({**item, "id": item["product"]})
        for order in data["orders"]:
            order["model"] = True
        facts = {
            "enterprise": ENTERPRISE,
            "store": STORE,
            "start": DAY,
            "end": DAY,
            "products": products,
            "mode": "pos",
        }
        file = self.root / "复核.xlsx"
        workbook.write(file, data, facts)
        book = load_workbook(file, read_only=True, data_only=False)
        try:
            self.assertEqual(book["点菜模型数据"]["C2"].data_type, "s")
            self.assertEqual(book["ABC产品结构数据"]["A2"].value, "=甲大")
        finally:
            book.close()
        roundtrip = read_pos.load(file, *SCOPE)
        self.assertTrue(roundtrip["standard"])
        self.assertEqual([o["number"] for o in roundtrip["orders"]], ["0001", "0002"])
        self.assertEqual([i["sku"] for i in roundtrip["items"]], ["009", "010"])
        self.assertEqual([i["income"] for i in roundtrip["items"]], [11, 11])
        with self.assertRaises(FileExistsError):
            workbook.write(file, data, facts)
        with self.assertRaises(ValueError):
            read_pos.load(file, ENTERPRISE, "其他店", DAY, DAY)


if __name__ == "__main__":
    unittest.main()
