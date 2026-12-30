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
from prepare import prepare, run

ENTERPRISE = "Synthetic Food"
STORE = "演示一店"
DAY = "2026-04-13"
AT = "2026-04-14T05:00:00+08:00"
SCOPE = (ENTERPRISE, STORE, DAY, DAY)
CONTEXT = {"authorizationScope": "e" * 64, "storeScope": "d" * 64}
POS = dict(source="pos", enterprise=ENTERPRISE, store=STORE, start=DAY, end=DAY)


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


def bundle(base, edit=None, *, v2=False, source=STORE):
    raw = {
        "门店名称": source,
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
    if v2:
        basis = {"storeScope": CONTEXT["storeScope"], "sourceStoreName": source,
                 "mapping": "formal" if source == STORE else "recorded"}
        spec.update(basis, authorizationScope=CONTEXT["authorizationScope"])
        header.update(schemaVersion=2, rules="menu-relations.v2", authorizationScope=CONTEXT["authorizationScope"],
                      zeroCoverage=[])
        for file in header["files"]:
            file.update(basis)
        records[3]["row"]["门店名称"] = source
        records[5].update(saleUnit="份", menuUnit="份", uncertainFields=["price"])
        records[5]["storeCard"].update(portions="2", outputUnit="份",
                                      ingredients=[{"sourceRow": "4", "name": "面粉", "main": True}])
        records[-1].update(eventId="2" * 64)
    if edit:
        edit({row["kind"]: row for row in records})
    rel = base / "menu-relations.jsonl"
    rel.write_text("".join(dump(line) + "\n" for line in records), encoding="utf-8")
    doc["menuAnalysis"] = {
        "schemaVersion": 2 if v2 else 1,
        "rules": "menu-relations.v2" if v2 else "menu-relations.v1",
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
        data = read_smedc.load([path], ENTERPRISE, STORE, DAY, "2026-04-14", allow_legacy=True)
        self.assertEqual(data["missingDays"], ["2026-04-14"])
        self.assertEqual(data["orders"][0]["number"], "001")
        self.assertIsNone(data["orders"][0]["package"])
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
                read_smedc.load(directories, enterprise, store, DAY, DAY, allow_legacy=True)

    def test_coupon_rules(self):
        for i, (project, kind, effective, wanted) in enumerate(
            [
                ("套餐升级抵扣", "团购券", True, None),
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
            self.assertIs(read_smedc.load([path], *SCOPE, allow_legacy=True)["orders"][0]["package"], wanted)

    def test_v2_stable_store_alias_and_current_authorization(self):
        path = bundle(self.root / "v2", v2=True, source="旧源店名")
        data = read_smedc.load([path], *SCOPE, context=CONTEXT)
        f = prepare(data, {**POS, "source": "smedc", **CONTEXT})
        self.assertEqual(f["summary"]["cost"], 8)
        self.assertEqual(f["summary"]["revenue"], 20)
        self.assertEqual(f["products"][0]["ingredient"], "面粉")
        self.assertEqual(f["authorizationScope"], CONTEXT["authorizationScope"])
        with self.assertRaisesRegex(ValueError, "授权范围"):
            read_smedc.load([path], *SCOPE, context=dict(CONTEXT, authorizationScope="1" * 64))
        with self.assertRaises(ValueError):
            read_smedc.load([path], *SCOPE, context=dict(CONTEXT, storeScope="1" * 64))
        with self.assertRaisesRegex(ValueError, "隔离对照"):
            read_smedc.load([bundle(self.root / "v1")], *SCOPE)
        wrong = bundle(self.root / "alias", lambda r: r["manifest"]["files"][0].update(
            sourceStoreName="其他店"
        ), v2=True, source="旧源店名")
        with self.assertRaisesRegex(ValueError, "来源映射"):
            read_smedc.load([wrong], *SCOPE, context=CONTEXT)

    def test_zero_only_v2_and_conflict(self):
        path = bundle(self.root / "zero", v2=True)
        manifest = path / "manifest.json"
        doc = json.loads(manifest.read_text())
        relation = path / doc["menuAnalysis"]["file"]
        header = json.loads(relation.read_text().splitlines()[0])
        header["files"] = []
        header["zeroCoverage"] = [{
            "dataset": "item_sales", "store": STORE, "sourceStoreName": STORE,
            "storeScope": CONTEXT["storeScope"], "day": DAY, "observedAt": AT,
            "version": 1, "hash": "4" * 64, "status": "active",
        }]
        doc.update(files=[], partitionCount=0, totalRowCount=0)

        def save_and_load():
            relation.write_text(dump(header) + "\n")
            doc["menuAnalysis"].update(rowCount=1, byteSize=relation.stat().st_size,
                                       checksumSha256=sha(relation.read_bytes()))
            manifest.write_text(dump(doc))
            return read_smedc.load([path], *SCOPE, context=CONTEXT)

        self.assertEqual(save_and_load()["zeroDays"], [DAY])
        header["zeroCoverage"][0]["status"] = "conflict"
        result = save_and_load()
        self.assertEqual(result["zeroDays"], [])
        self.assertEqual(result["missingDays"], [DAY])

    def test_midnight_duplicates_and_fingerprint(self):
        lines = [
            ["结账时间", "单号", "人数", "菜名", "销量", "单价"],
            [DAY + "T00:00:00", "01", 2, "甲", 1, 30],
            [DAY + "T10:00:00", "01", 2, "乙", 1, 40],
        ]
        sales = csv_file(self.root / "sales.csv", lines)
        copied = csv_file(self.root / "archive.csv", lines, codec="gb18030")
        config = self.root / "pos.json"
        scope = dict(POS, start="2026-04-12")
        config.write_text(dump(dict(scope, files=[sales.name, copied.name], mapping={"cutoff": "00:00"})))
        a = run(config, self.root / "a")
        config.write_text(dump(dict(scope, files=[sales.name, copied.name], mapping={"cutoff": "05:00"})))
        b = run(config, self.root / "b")
        self.assertEqual((a["summary"]["orders"], b["summary"]["orders"]), (1, 2))
        self.assertEqual((a["summary"]["revenue"], b["summary"]["revenue"]), (70, 70))
        self.assertEqual((len(a["pairs"]), len(b["pairs"])), (1, 0))
        self.assertNotEqual(a["fingerprint"], b["fingerprint"])
        self.assertTrue(a["missingDays"] and all(p["daily"] is None for p in a["products"]))

    def test_standard_zero_sku_survives_xlsx_round_trip(self):
        abc = csv_file(self.root / "abc.csv", [read_pos.ABC, ["甲", 10, 4, 1, "类", ""],
                                               ["乙", 12, 2, 0, "类", ""]])
        ordering = csv_file(self.root / "order.csv", [read_pos.ORDERING, ["01", DAY, "甲", 1, 10, "类", 2]])
        data = read_pos.load([abc, ordering], *SCOPE)
        f = prepare(data, POS)
        self.assertEqual([(p["name"], p["qty"], p["saleState"]) for p in f["products"]],
                         [("甲", 1, "有销售"), ("乙", 0, "在售依据待核")])
        xlsx = self.root / "roundtrip.xlsx"
        workbook.write(xlsx, data, f)
        projection = prepare(read_pos.load(xlsx, *SCOPE), POS)
        self.assertEqual({p["id"] for p in f["products"]}, {p["id"] for p in projection["products"]})
        self.assertEqual(f["summary"]["orders"], projection["summary"]["orders"])

    def test_coupon_cross_batch_prefers_linked_reversal_and_preserves_partial_balance(self):
        # The first part owns the original order and reads a subsequent day's
        # reversal dependency. The subsequent part cannot own that order.
        at = "2026-04-16T05:00:00+08:00"
        order = "3" * 64 + "#1"
        sale_ref, return_ref = "4" * 64 + "#4", "5" * 64 + "#4"
        sale = dict(eventId="6" * 64, operation="消费", at=DAY + " 12:00:00",
                    project="套餐项目", projectId="09", couponType="团购券",
                    quantity="2", deduction="100", remainingUnits="1",
                    order=order, orderDate=DAY, status="matched", effective=True, reversed=None)
        revoke = dict(eventId="7" * 64, operation="撤销", at="2026-04-15 12:00:00",
                      project="套餐项目", projectId="09", couponType="团购券",
                      quantity="1", deduction="50", order=order, orderDate=DAY, status="matched",
                      effective=False, reversed=sale_ref)
        files = {("4" * 64, DAY), ("5" * 64, "2026-04-15")}
        scope_coverage = {DAY: [{"status": "complete"}]}

        def merge(parts):
            events, references = {}, {}
            for part in parts:
                read_smedc._events(part, files, read_smedc._time(at), events, references)
            heads = [dict(day=DAY, ref=order)]
            read_smedc._attach_events(events, references, heads, scope_coverage)
            return heads[0], events

        unresolved = dict(revoke, status="unresolved", order=None, orderDate=None, effective=None, reversed=None)
        whole = merge([{sale_ref: sale, return_ref: revoke}])
        divided = merge([{return_ref: unresolved}, {sale_ref: sale, return_ref: revoke}])
        self.assertEqual(whole, divided)
        self.assertEqual(whole[0]["activeCoupons"][0]["remainingUnits"], "1")
        fully_revoked = dict(sale, effective=False, remainingUnits="0")
        closed, _ = merge([{sale_ref: fully_revoked, return_ref: revoke}])
        self.assertFalse(closed["package"])
        self.assertNotIn("activeCoupons", closed)
        with self.assertRaisesRegex(ValueError, "撤销依赖"):
            merge([{return_ref: revoke}])

    def test_corrupt_file_and_forged_metadata(self):
        path = bundle(self.root / "base")
        csv_path = next(path.glob("*.csv"))
        csv_path.write_bytes(csv_path.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            read_smedc.load([path], *SCOPE, allow_legacy=True)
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
                read_smedc.load([bundle(self.root / str(i), edit)], *SCOPE, allow_legacy=True)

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


def mixed_bundle(base, update=None, *, menu_name=STORE, menu_scope=None):
    """A store menu plus a later, applicable group card with two ingredients."""
    bundle(base, v2=True)
    file = base / "menu-relations.jsonl"
    doc = json.loads((base / "manifest.json").read_text())
    records = [json.loads(line) for line in file.read_text().splitlines()]
    records[0].update(schemaVersion=3, rules="menu-relations.v3")
    doc["files"][0]["directoryStoreId"] = "00000000-0000-4000-8000-000000000001"
    doc["menuAnalysis"].update(schemaVersion=3, rules="menu-relations.v3")
    metadata = next(f for f in records[0]["files"] if f["dataset"] == "store_dish_catalog")
    metadata.update(sourceStoreName=menu_name, mapping="recorded" if menu_name != STORE else "formal",
                    storeScope=menu_scope or CONTEXT["storeScope"])
    records[3]["row"]["门店名称"] = menu_name
    menu, cost = "6"*64, "7"*64
    item = records[5]
    for key in ("storeCard", "exclusion", "cards", "candidates", "costStatus"):
        del item[key]
    item.update(menuRef=menu, costRef=cost, menuDelta=-2, costDelta=1, quantity="2", conversion="1",
                unitCost="3", lineCost="6", reason=None, attribution={}, rawSpu="01", rawSpec="小",
                orderMatch=dict(status="matched", channel="店内销售", countable=True, reference=item["order"],
                                via="store", packageHeader=False))
    records[3] = dict(kind="source", storeName=STORE, businessDate=DAY, reference=menu, source="store",
                      dataset="store_dish_catalog", day="2026-04-11", observedAt="2026-04-11T10:00:00+08:00",
                      current=False, version="c"*64, sourceRef="menu#2",
                      facts=dict(spu="01", sku="009", spec="小", menuUnit="份", row=records[3]["row"]))
    records.insert(4, dict(kind="source", storeName=STORE, businessDate=DAY, reference=cost, source="group",
                           dataset="cost_cards", day="2026-04-14", observedAt=AT, current=False,
                           version="card-a", sourceRef="group#2",
                           facts=dict(spu="01", sku="009", spec="小", portions="2", totalCostTaxIncluded="6",
                                      unitCost="3", recipe="A", ingredients=[
                                          dict(sourceRow=2, name="甲", main=True, unit="克", quantity="30"),
                                          dict(sourceRow=3, name="乙", main=False, unit="克", quantity="10")])))
    if update:
        update(records[3], records[4], item)
    for record, key in [(records[3], "menuRef"), (records[4], "costRef")]:
        facts = record["facts"]
        record["digest"] = sha(dump(facts.get("row", facts)).encode())
        if item[key] == record["reference"]:
            item[key] = record["reference"] = sha(dump([record[k] for k in (
                "source", "version", "sourceRef", "observedAt", "digest")]).encode())
    file.write_text("".join(dump(line)+"\n" for line in records), encoding="utf-8")
    doc["menuAnalysis"].update(rowCount=len(records), byteSize=file.stat().st_size,
                               checksumSha256=sha(file.read_bytes()))
    (base / "manifest.json").write_text(dump(doc), encoding="utf-8")
    return read_smedc.load([base], *SCOPE, context=CONTEXT)


class MixedInputTests(unittest.TestCase):
    def test_v3_mixed_sources(self):
        import trace_graph
        with TemporaryDirectory() as root:
            data = mixed_bundle(Path(root)/"ok")
            data["orders"][0]["package"] = False
            source = next(s for s in data["sources"] if s["kind"] == "item_sales")
            self.assertEqual(source["enterpriseKey"], ENTERPRISE.lower())
            self.assertEqual(source["directoryStoreId"], "00000000-0000-4000-8000-000000000001")
            facts = prepare(data, dict(POS, source="smedc"))
            self.assertEqual(facts["summary"]["expense"], Decimal("6"))
            self.assertEqual(facts["summary"]["profit"], Decimal("14"))
            trace = trace_graph.compact(data, facts)
            self.assertEqual(trace["cards"][0]["source"], "group")
            self.assertEqual(trace["lines"][0][15]["menu"]["day"], "2026-04-11")
            self.assertEqual(trace["cards"][0]["day"], "2026-04-14")
            self.assertEqual(len(trace["cards"][0]["ingredients"]), 2)
            output = Path(root) / "report.xlsx"
            workbook.write(output, data, facts)
            book = load_workbook(output)
            table = list(book["SKU品项明细"].values)
            record = dict(zip(table[2], table[3]))
            self.assertEqual((record["配方来源"], record["菜单版本"]), ("group", "c"*64))
            self.assertEqual(Decimal(record["行成本原值"]), facts["summary"]["expense"])
            book.close()
            def hq(menu, card, item):
                for ingredient in card["facts"]["ingredients"]:
                    ingredient.update(sourceRow=None, quantity=None, unit=None)
            group = mixed_bundle(Path(root)/"group", hq)
            self.assertEqual(group["items"][0]["effectiveCost"], 3)
            for i, patch in enumerate([lambda m,c,r: m.update(storeName="other"),
                                       lambda m,c,r: m.update(version="d"*64),
                                       lambda m,c,r: r.update(costRef="e"*64),
                                       lambda m,c,r: r.update(quantity="1"),
                                       lambda m,c,r: r.update(lineCost="12"),
                                       lambda m,c,r: c["facts"].update(sku="404")]):
                with self.assertRaises(ValueError):
                    mixed_bundle(Path(root)/str(i), patch)

    def test_v3_store_name_is_derived_from_authorized_source(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            mixed_bundle(root/"bundle", menu_name="旧名")
            config = root/"store.json"
            config.write_text(dump(dict(POS, store="错店", source="smedc", files=["bundle"], **CONTEXT)))
            out = root/"result"
            facts = run(config, out, excel=True)
            self.assertEqual(facts["store"], STORE)
            self.assertTrue(any("正式记录" in text for text in facts["warnings"]))
            self.assertEqual(json.loads((out/"manifest.json").read_text())["scope"]["store"], STORE)
            self.assertIn("<title>" + STORE, (out/"菜单数据核对.html").read_text())
            book = load_workbook(out/"菜单分析数据.xlsx", read_only=True)
            self.assertIn(STORE, book["SKU品项明细"]["B1"].value)
            book.close()

    def test_partial_zero_tail_is_an_observation_not_a_complete_day(self):
        def read(folder, stamp, state, complete=False, conflict=False):
            def patch(records):
                header = records["manifest"]
                tail = records["eventCoverage"]["days"][1]
                tail["status"] = state
                zero = dict(dataset="coupon_redemptions_partial", store=STORE, sourceStoreName=STORE,
                            storeScope=CONTEXT["storeScope"], hash="0"*64, version=1, day=tail["day"],
                            observedAt=stamp, status="conflict" if conflict else "active")
                header["zeroCoverage"].append(zero)
                if complete:
                    header["asOf"] = "2026-04-15T05:00:00+08:00"
                    header["zeroCoverage"].append(dict(zero, dataset="coupon_redemptions",
                                                        observedAt=header["asOf"]))
            base = bundle(Path(folder), patch, v2=True)
            if complete:
                doc = json.loads((base/"manifest.json").read_text())
                doc["menuAnalysis"]["asOf"] = "2026-04-15T05:00:00+08:00"
                (base/"manifest.json").write_text(dump(doc))
            return read_smedc.load([base], *SCOPE, context=CONTEXT)

        with TemporaryDirectory() as root:
            partial = read(Path(root)/"ok", "2026-04-13T21:00:00Z", "partial")
            self.assertIsNone(partial["orders"][0]["package"])
            for i, (stamp, state) in enumerate([(AT, "complete"), ("2026-04-13T15:59:59Z","partial"),
                                                  ("2026-04-13T21:00:01Z","partial")]):
                with self.assertRaises(ValueError):
                    read(Path(root)/str(i), stamp, state)
            read(Path(root)/"full", AT, "complete", complete=True)
            read(Path(root)/"conflict", AT, "conflict", conflict=True)

    def test_v3_card_identity_status_and_unit_override(self):
        scope = dict(POS,source="smedc")
        factor = {"sku":"009","from":"份","to":"串","factor":"2","evidence":"已核每份两串"}
        rules = {"unitConversions":[factor]}
        def pending(menu,card,item):
            menu["facts"].update(menuUnit="串")
            item.update(menuUnit="串", conversion=None, lineCost=None, reason="unit_conflict")
        def mismatch(menu,card,item):
            pending(menu,card,item)
            card["facts"].update(spec="大")
        with TemporaryDirectory() as root:
            data = mixed_bundle(Path(root)/"conflict",mismatch)
            result = prepare(data,scope,rules=rules)
            self.assertEqual(result["summary"]["revenue"],20)
            self.assertIsNone(result["summary"]["netProfit"])
            data = mixed_bundle(Path(root)/"local",pending)
            data["orders"][0]["refund"] = "未退款"
            result = prepare(data,scope,rules=rules)
            self.assertEqual(result["summary"]["expense"],12)
            self.assertEqual(result["summary"]["netProfit"],7)
            self.assertIsNone(data["items"][0]["lineCost"])
            self.assertEqual(data["items"][0]["unitConversion"]["basis"],"period")
            def official(menu,card,item):
                pending(menu,card,item)
                item.update(conversion="3", lineCost="18", reason=None,
                            attribution={"conversion":{"numerator":3,"denominator":1}})
            data = mixed_bundle(Path(root)/"official",official)
            self.assertEqual(prepare(data,scope,rules=rules)["summary"]["expense"],18)

    def test_v3_discount_gift_and_fees(self):
        with TemporaryDirectory() as folder:
            data = mixed_bundle(Path(folder)/"input")
            item = data["items"][0]
            data["items"].extend([
                dict(item, ref=item["ref"][:-1]+"5", event="赠送", sales="10", qty="0", giftQty="1",
                     netQuantity="1", income="0", lineCost="3"),
                dict(item, ref=item["ref"][:-1]+"6", name="环保袋", kind="包装费", sales="2",
                     income="2", lineCost=None, costStatus="excluded", attribution={"status":"excluded"}),
            ])
            data["orders"][0]["dishIncome"] = "21"
            facts = prepare(data, dict(POS,source="smedc"))
            for r in (facts["summary"], facts["products"][0]):
                self.assertEqual((r["revenue"],r["profit"],r["netQty"],r["giftQty"]),(20,14,2,1))
                self.assertEqual((r["netIncome"],r["netExpense"],r["netProfit"]),(19,9,10))
                self.assertEqual(r["incomeAdjustment"],-1)
            self.assertEqual(facts["summary"]["otherIncome"],2)

    def test_return_amount_survives_missing_identity(self):
        import trace_graph
        for case in ("complete", "unitless", "codeless", "negative-only"):
            with self.subTest(case=case), TemporaryDirectory() as folder:
                root = Path(folder)
                data = mixed_bundle(root/"input")
                sold = data["items"][0]
                sold.update(sales="100", income="100")
                refund = dict(sold, ref=sold["ref"][:-1]+"5", event="退菜", sales="-20", income="-20",
                              qty="1", netQuantity="-1", returnQty="1", lineCost="-3")
                if case in ("unitless","codeless"):
                    refund.update(lineCost=None, effectiveCost=None, conversion=None, unitConversion=None,
                                  costStatus="unknown_unit" if case=="unitless" else "missing_sku")
                if case=="unitless":
                    refund.update(unit="")
                if case=="codeless":
                    refund.update(spu=None, sku=None, status="unresolved", storeCard=None)
                data["items"] = [refund] if case=="negative-only" else [sold,refund]
                expected = -20 if case=="negative-only" else 80
                data["orders"][0]["dishIncome"] = str(expected)
                facts = prepare(data, dict(POS,source="smedc"))
                summary = facts["summary"]
                self.assertEqual(summary["netIncome"], expected)
                self.assertEqual(summary["reconciliationDifference"], 0)
                self.assertEqual(summary["feeIncome"],0)
                self.assertEqual(summary["unassignedReturnIncome"],-20 if case=="codeless" else 0)
                if case in ("unitless","codeless"):
                    self.assertIsNone(summary["netProfit"])
                if case=="unitless":
                    self.assertIsNone(facts["products"][0]["netQty"])
                amounts = facts["products"] + facts["netOnlyProducts"]
                self.assertEqual(sum(p["netIncome"] for p in amounts)+summary["unassignedReturnIncome"], expected)
                index = trace_graph.compact(data,facts)
                self.assertEqual(index["excluded"][-1][9]["event"],"退菜")
                book_path=root/"output.xlsx"
                workbook.write(book_path, data, facts)
                book=load_workbook(book_path,read_only=True)
                sku=list(book["SKU索引"].values)
                self.assertEqual(sku[3][sku[2].index("净收入")],100 if case=="codeless" else expected)
                self.assertEqual(list(book["净销售调节"].values)[-1][10],-20)
                book.close()

    def test_same_code_return_from_another_product_is_separate(self):
        for name,spec in [("甲","大"),("乙","小")]:
            with self.subTest(name=name,spec=spec), TemporaryDirectory() as root:
                data=mixed_bundle(Path(root)/"one")
                sold=data["items"][0]
                refund=dict(sold,name=name,menuName=name,spec=spec,ref=sold["ref"][:-1]+"5",
                            event="退菜",qty="1",netQuantity="-1",sales="-5",income="-5",lineCost="-3")
                data["items"].append(refund)
                data["orders"][0]["dishIncome"]="14"
                facts=prepare(data,dict(POS,source="smedc"))
                self.assertEqual(facts["products"][0]["netIncome"],19)
                self.assertEqual(facts["netOnlyProducts"][0]["netIncome"],-5)
                self.assertEqual(facts["summary"]["netIncome"],14)

    def test_order_difference_never_disappears_from_reconciliation(self):
        with TemporaryDirectory() as root:
            data = mixed_bundle(Path(root)/"diff")
            data["orders"][0].update(status="difference", dishIncome="20")
            facts = prepare(data, dict(POS,source="smedc"))
            self.assertEqual(facts["summary"]["rows"], 0)
            self.assertEqual(facts["summary"]["netIncome"], 19)
            self.assertEqual(facts["summary"]["reconciliationDifference"], 1)
            self.assertEqual(facts["unreconciledOrders"][0]["difference"], 1)
            self.assertIsNone(facts["summary"]["netProfit"])

    def test_unverified_rename_does_not_unlock_conversion_or_simulated_ingredients(self):
        from prepare import simulation_index
        with TemporaryDirectory() as tmp:
            def swap(menu, card, item):
                menu["facts"]["row"]["菜品名称"]="羊肉"
                card["facts"]["dishName"]="羊肉"
            data=mixed_bundle(Path(tmp)/"swap",swap)
            facts=prepare(data,dict(POS,source="smedc"))
            self.assertIsNone(data["items"][0]["ingredient"])
            self.assertEqual(facts["summary"]["unassignedSaleIncome"],19)
        snap=dict(sources=[dict(kind="store_cost_cards",hash="card")],
            menus=[{"来源工作表":"菜品","菜品编码（SPUID）":"01","菜品编码（SKUID）":"S","规格名称":"小","菜品名称":"黄瓜"}],
            cards=[{"菜品SPU编码":"01","菜品SKU编码":"S","菜品名称":"羊肉","菜品规格":"大","是否配置成本卡":"是",
                    "菜品是否删除":"否","合计成本(含税)":"12","加工份数":"1","原始行号":"4","物品名称":"羊肉","是否主料":"是"}])
        sale=dict(spu="01",spec="小",name="黄瓜",ingredient="旧主料")
        simulation_index(snap,[])(sale)
        self.assertIsNone(sale["ingredient"])
        self.assertFalse(sale.get("simulationCard"))
        # A consistent replacement menu and card still cannot rename the original sale.
        snap["menus"][0]["菜品名称"]="羊肉"
        snap["cards"][0]["菜品规格"]="小"
        prior=dict(spu="01",sku="S",spec="小",name="黄瓜",unit="份",status="matched")
        self.assertEqual(simulation_index(snap,[])(prior),"销售与模拟菜单身份待核")
        self.assertIsNone(prior.get("menuName"))
        self.assertIsNone(prior.get("simulationCard"))

    def test_rejected_recipe_supplies_no_ingredient(self):
        import trace_graph
        def change(menu, card, item):
            card["facts"]["spec"]="大份"
        with TemporaryDirectory() as folder:
            data=mixed_bundle(Path(folder)/"wrong",change)
            facts=prepare(data,dict(POS,source="smedc"))
            self.assertIsNone(facts["products"][0]["ingredient"])
            self.assertIsNone(data["items"][0]["storeCard"])
            self.assertEqual(data["items"][0]["rejectedCard"]["spec"],"大份")
            trace=trace_graph.compact(data,facts)
            self.assertEqual(trace["cards"],[])
            self.assertEqual(trace["lines"][0][15]["rejectedCard"]["spec"],"大份")

    def test_v3_signed_return_once_and_legacy_income(self):
        for version, exported, expected, event in [(3, "20", 80, "退菜"), (3, "-20", 80, "退菜"), (2, "20", 120, "退菜"), (3, "20", 80, "退款")]:
            with self.subTest(version=version, exported=exported, event=event), TemporaryDirectory() as folder:
                base = Path(folder)/"input"
                if version == 3:
                    mixed_bundle(base)
                else:
                    bundle(base, v2=True)
                manifest = base/"manifest.json"
                doc = json.loads(manifest.read_text())
                part = doc["files"][0]
                path = base/part["fileName"]
                with path.open(encoding="utf-8-sig") as stream:
                    sale = next(csv.DictReader(stream))
                sale.update({"销售金额(元)":"100", "品项收入(元)":"100"})
                refund = {**sale, "原始行号":"5", "销售方式":event, "销售数量":"1", "退菜数量":"1",
                          "销售金额(元)":exported, "品项收入(元)":exported}
                csv_file(path, [list(sale), list(sale.values()), list(refund.values())])
                digest = sha(path.read_bytes())
                doc["totalRowCount"] = 2
                part.update(checksumSha256=digest, byteSize=path.stat().st_size, rowCount=2)
                rel = base/"menu-relations.jsonl"
                records = [json.loads(line) for line in rel.read_text().splitlines()]
                groups = {r["kind"]:r for r in records}
                source = next(f for f in records[0]["files"] if f["dataset"] == "item_sales")
                source.update(hash=digest, rows=2, bytes=part["byteSize"])
                groups["item"]["reference"] = digest+"#4"
                records.append(dict(groups["item"], reference=digest+"#5", quantity="0" if event=="退款" else "-1", lineCost="0" if event=="退款" else "-3"))
                order = groups["order"]
                order["itemIncome"] = order["candidates"][0]["dishIncome"] = str(expected)
                groups["quality"].update(itemRows=2, sourceHash=sha(dump([digest,"a"*64]).encode()))
                rel.write_text("".join(dump(line)+"\n" for line in records))
                doc["menuAnalysis"].update(rowCount=len(records), checksumSha256=sha(rel.read_bytes()),
                                           byteSize=rel.stat().st_size)
                manifest.write_text(dump(doc))
                data = read_smedc.load([base], *SCOPE, context=CONTEXT)
                for field in ("sales", "income"):
                    self.assertEqual(sum(Decimal(r[field]) for r in data["items"]), expected)
                facts = prepare(data, dict(POS, source="smedc"))
                self.assertEqual(facts["summary"]["orderIncome"], expected)
                if event == "退款":
                    for row in (facts["summary"],facts["products"][0]):
                        self.assertEqual((row["netQty"],row["netIncome"],row["netExpense"],row["netProfit"]),(2,80,6,74))
                elif version == 3:
                    for row in (facts["summary"],facts["products"][0]):
                        self.assertEqual((row["netQty"],row["netIncome"],row["netExpense"]),(1,80,3))
                        self.assertEqual((row["netProfit"],row["retainedProfit"]),(77,74))
                    config = base.parent/"config.json"
                    config.write_text(dump(dict(POS,source="smedc",files=["input"],**CONTEXT)))
                    out = base.parent/"ready"
                    run(config,out,excel=True)
                    html = (out/"菜单数据核对.html").read_text()
                    self.assertIn("净收入 80.00 元",html)
                    self.assertIn("退菜不退料时贡献 74.00 元",html)
                    book = load_workbook(out/"菜单分析数据.xlsx",read_only=True)
                    header,values = list(book["SKU索引"].values)[2:4]
                    record = dict(zip(header,values))
                    self.assertEqual(record["净销量"],1)
                    self.assertEqual(record["退菜冲减成本时贡献"],77)
                    self.assertEqual(book["净销售调节"]["L5"].value,-3)
                    book.close()
                self.assertEqual(Decimal(data["orders"][0]["difference"]), 0)
                for field in ("sales", "income"):
                    self.assertEqual(sum(r[field] for r in data["items"]), expected)

    def test_renamed_store_uses_snapshot_alias(self):
        with TemporaryDirectory() as root:
            data = mixed_bundle(Path(root)/"ok", menu_name="旧名")
            self.assertEqual(data["items"][0]["menuSource"]["sourceStoreName"], "旧名")
            with self.assertRaises(ValueError):
                mixed_bundle(Path(root)/"other", menu_name="旧名", menu_scope="b"*64)
            def foreign(menu, card, item):
                menu["facts"]["row"]["门店名称"] = STORE
            with self.assertRaises(ValueError):
                mixed_bundle(Path(root)/"mismatch", foreign, menu_name="旧名")

    def test_unit_conversion_once(self):
        from prepare import select_cost
        def convert(menu, card, item):
            item.update(conversion="10", unitCost="0.3", attribution={"conversion":dict(numerator=10,denominator=1)})
            card["facts"].update(totalCostTaxIncluded="0.6", unitCost="0.3")
        with TemporaryDirectory() as root:
            data = mixed_bundle(Path(root)/"converted", convert)
            cost, reason = select_cost(data["items"][0], "observed", False, {})
            self.assertEqual(cost, Decimal("3"))
            self.assertFalse(reason)
            def missing(menu, card, item):
                item.update(conversion=None, lineCost=None, reason="unit_conflict")
            data = mixed_bundle(Path(root)/"pending", missing)
            data["orders"][0]["package"] = False
            facts = prepare(data, dict(POS, source="smedc"))
            self.assertIsNone(facts["summary"]["profit"])
            self.assertEqual(facts["summary"]["revenue"], 20)


if __name__ == "__main__":
    unittest.main()
