"""Synthetic checks for Excel number traceability, SKU filters and internal jumps."""

import re
import sys
import unittest
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import read_pos
import workbook
from prepare import prepare

ENTERPRISE = "合成企业"
STORE = "合成门店"
DAY = "2026-11-01"
SCOPE = dict(source="smedc", enterprise=ENTERPRISE, store=STORE, start=DAY, end=DAY)
ITEM_SOURCE = "a" * 64
ORDER_SOURCE = "b" * 64
CARD_SOURCE = "c" * 64
ORIGINAL = [
    "ABC产品结构数据", "点菜模型数据", "处理日志", "读取范围", "规格映射", "订单事实",
    "品项追溯", "成本异常", "整单剔除", "行级剔除", "来源版本", "核销事件", "守恒检查",
    "数据口径与排除范围",
]
NEW = ["SKU品项明细", "SKU订单明细", "成本原料", "SKU索引", "追溯索引"]


def _source(kind, digest, rows):
    return {
        "kind": kind, "date": DAY, "rows": rows, "hash": digest,
        "observedAt": DAY + "T23:00:00+08:00", "fingerprint": "f" * 64,
        "sheet": "synthetic", "fields": {},
    }


def fixture():
    """A same-store SMB simulation fixture with two SKUs of cost-card evidence."""
    orders = []
    for i, (number, people) in enumerate((("001", 2), ("002", 4))):
        orders.append(dict(
            day=DAY, number=number, state="已结账", people=people, mode="堂食",
            package=False, ref=ORDER_SOURCE + "#" + str(i + 1), status="balanced",
            dishIncome="50",
        ))
    order_ref = {o["number"]: o["ref"] for o in orders}
    values = [
        ("001", "甲", 1, 10), ("001", "甲", 2, 10), ("001", "乙", 1, 20),
        ("002", "乙", 1, 20), ("002", "丙", 1, 30),
    ]
    items = []
    for i, (number, name, qty, price) in enumerate(values):
        items.append(dict(
            day=DAY, number=number, name=name, section="热菜", qty=qty, price=price,
            sales=price * qty, income=price * qty, cost=Decimal("0.4") * price,
            channel="店内销售", spec="标准", sku=name, spu=name, kind="单品",
            event="销售", status="matched", orderStatus="matched", unit="份",
            ref=ITEM_SOURCE + "#" + str(i + 2), orderRef=order_ref[number],
        ))
    data = {
        "orders": orders, "items": items,
        "sources": [_source("item_sales", ITEM_SOURCE, len(items)),
                    _source("in_store_orders", ORDER_SOURCE, len(orders))],
    }
    snap = {
        "menus": [], "cards": [],
        "sources": [_source("store_cost_cards", CARD_SOURCE, 3)],
        "cardDate": "2026-11-02", "menuDate": "2026-11-02",
    }
    for name in ("甲", "乙", "丙"):
        snap["menus"].append({
            "来源工作表": "菜品", "菜品编码（SPUID）": name, "菜品编码（SKUID）": name,
            "规格名称": "标准", "菜品名称": name, "基础分类": "热菜",
            "菜品单位": "份", "预估成本": "99",
        })
    for sku, source_row, name, main, qty in [
        ("甲", "10", "面粉", "是", "80"),
        ("甲", "11", "鸡蛋", "否", "30"),
        ("乙", "20", "牛肉", "是", "120"),
    ]:
        snap["cards"].append({
            "菜品SPU编码": sku, "菜品SKU编码": sku, "菜品名称": sku, "是否配置成本卡": "是",
            "菜品是否删除": "否", "合计成本(含税)": "10", "加工份数": "2",
            "原始行号": source_row, "物品名称": name, "是否主料": main,
            "成本单位": "克", "净料量": qty, "产出单位": "份", "菜品规格": "标准",
        })
    facts = prepare(data, dict(SCOPE), snapshot=snap)
    for item in data["items"]:
        card = item.get("simulationCard")
        if not card:
            continue
        for ingredient in card["ingredients"]:
            if ingredient["name"] == "面粉":
                ingredient.update(code="W001", gross="100.125", baseUnit="克",
                                  baseGross="96.12", amount="123456789012345.6789")
            elif ingredient["name"] == "牛肉":
                ingredient.update(code="W002", gross="125", baseUnit="克",
                                  baseGross="120.5", amount="0.12345678")
    return data, facts


def _dec(value):
    return Decimal(str(value))


def _links(book):
    for sheet in book:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.hyperlink is not None:
                    yield sheet, cell


class TraceWorkbookTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data, self.facts = fixture()
        self.path = self.root / "trace.xlsx"
        workbook.write(self.path, self.data, self.facts)
        self.book = load_workbook(self.path, data_only=False)
        self.addCleanup(self.book.close)

    def test_trace_sheets_keep_original_schema_and_links_are_internal(self):
        self.assertEqual(self.book.sheetnames[:len(ORIGINAL)], ORIGINAL)
        self.assertEqual(self.book.sheetnames[len(ORIGINAL):], NEW)
        self.assertEqual([c.value for c in self.book["ABC产品结构数据"][1]], list(read_pos.ABC))
        self.assertEqual([c.value for c in self.book["点菜模型数据"][1]], list(read_pos.ORDERING))
        self.assertEqual(self.book["ABC产品结构数据"].max_row, 1 + len(self.facts["products"]))
        self.assertEqual(self.book["点菜模型数据"].max_row, 1 + 5)
        # All ABC numbers and the spec identity cells lead to the matching SKU index row.
        for i, product in enumerate(self.facts["products"]):
            row = i + 2
            for col in (1, 2, 3, 4):
                cell = self.book["ABC产品结构数据"].cell(row, col)
                if cell.value is None:
                    self.assertIsNone(cell.hyperlink)
                else:
                    self.assertEqual(cell.hyperlink.location, f"'SKU索引'!A{i + 4}")
            for col in (1, 3, 4, 5, 6):
                link = self.book["规格映射"].cell(row, col).hyperlink
                self.assertIsNotNone(link)
                self.assertEqual(link.location, f"'SKU索引'!A{i + 4}")
        # Summary numbers themselves are hyperlinks into the next layer.
        summary_rows = {row[0].value: row for row in self.book["追溯索引"].iter_rows(min_row=1) if row and row[0].value}
        expected = {
            "订单数": "'订单事实'!A2",
            "SKU 数": "'SKU索引'!A4",
            "销量": "'SKU品项明细'!A4",
            "结构营业额": "'ABC产品结构数据'!A2",
            "覆盖成本": "'成本原料'!A4",
        }
        for label, location in expected.items():
            self.assertEqual(summary_rows[label][1].hyperlink.location, location, label)
        # Every link is a location-only workbook jump and resolves to a real cell.
        count = 0
        for sheet, cell in _links(self.book):
            count += 1
            link = cell.hyperlink
            self.assertIsNone(link.target)
            self.assertIsNone(link.id)
            self.assertTrue(link.location)
            match = re.fullmatch(r"'(.+)'!([A-Z]+)(\d+)", link.location)
            self.assertIsNotNone(match, link.location)
            target = self.book[match.group(1)]
            self.assertLessEqual(int(match.group(3)), target.max_row)
            self.assertLessEqual(len(match.group(2)), target.max_column)
        self.assertGreater(count, 20)
        self.assertLess(count, 25 * len(self.facts["products"]) + 80)
        for name in ("SKU品项明细", "SKU订单明细", "成本原料", "品项追溯"):
            self.assertFalse(any(c.hyperlink for row in self.book[name].iter_rows(min_row=2) for c in row), name)
        self.assertEqual(self.book["SKU品项明细"]["A1"].hyperlink.location, "'追溯索引'!A1")
        self.assertEqual(self.book["ABC产品结构数据"]["A1"].hyperlink.location, "'追溯索引'!A1")
        log_links = [c for c in self.book["处理日志"]["B"] if c.value == "打开追溯索引"]
        self.assertTrue(log_links and log_links[0].hyperlink.location == "'追溯索引'!A1")
        index_text = [str(c) for row in self.book["追溯索引"].iter_rows(values_only=True) for c in row if c is not None]
        self.assertTrue(any(ENTERPRISE in text and STORE in text for text in index_text))
        # No external relationships and no macros in the package itself.
        import zipfile
        with zipfile.ZipFile(self.path) as z:
            names = z.namelist()
            self.assertFalse(any("external" in n.lower() or "vba" in n.lower() for n in names))
            self.assertFalse(any(n.startswith("xl/worksheets/_rels/") for n in names))
            self.assertNotIn(b"r:id=", z.read("xl/worksheets/sheet1.xml"))

    def test_opening_index_explains_partial_costs_and_freezes_each_dish(self):
        self.assertEqual(self.book.active.title, "追溯索引")
        summary = {r[0].value: r[1] for r in self.book.active.iter_rows()}
        self.assertEqual(summary["结构营业额"].value, 100)
        self.assertEqual(summary["有成本的营业额"].value, 70)
        self.assertEqual(summary["成本覆盖率"].value, 0.7)
        self.assertEqual(summary["成本覆盖率"].number_format, "0.00%")
        self.assertEqual(summary["成本覆盖率"].hyperlink.location, "'成本异常'!A2")
        self.assertEqual(summary["已覆盖部分毛利"].value, 70 - summary["覆盖成本"].value)
        self.assertAlmostEqual(summary["人均"].value, 100 / 6)
        self.assertIn(str(self.facts["summary"]["perPerson"]), summary["人均"].hyperlink.tooltip)
        for sheet, pane in (("SKU索引", "C4"), ("SKU品项明细", "E4"),
                            ("SKU订单明细", "B4"), ("成本原料", "B4")):
            self.assertEqual(self.book[sheet].freeze_panes, pane)
            self.assertEqual(self.book[sheet]["A1"].value, "返回索引")
        self.assertNotIn("整单剔除", [c.value for c in self.book.active["B"]])

    def test_sku_filter_detail_and_anchors_line_up_by_sku(self):
        detail = self.book["SKU品项明细"]
        headers = [c.value for c in detail[3]]
        self.assertIn("菜品SKU编码", headers)
        self.assertEqual(detail.auto_filter.ref, "A3:AG8")
        sku_col = headers.index("菜品SKU编码") + 1
        rows = list(detail.iter_rows(min_row=4, values_only=True))
        self.assertEqual(len(rows), 5)
        self.assertEqual(sum(1 for row in rows if row[sku_col - 1] == "乙"), 2)
        self.assertEqual(sum(row[headers.index("销量")] for row in rows if row[sku_col - 1] == "乙"), 2)
        # The SKU index has one row per product, and entry links take its first detail row.
        index = self.book["SKU索引"]
        hi = [c.value for c in index[3]]
        for i, product in enumerate(self.facts["products"]):
            row = list(index.iter_rows(min_row=4 + i, max_row=4 + i, values_only=True))[0]
            self.assertEqual(row[hi.index("菜品SKU编码")], product["sku"])
            self.assertEqual(row[hi.index("产品标识")], product["id"])
        for row_idx in range(4, 4 + len(self.facts["products"])):
            row = list(index.iter_rows(min_row=row_idx, max_row=row_idx))[0]
            sku = row[hi.index("菜品SKU编码")].value
            detail_link = row[hi.index("品项明细入口")].hyperlink
            if detail_link is None:
                continue
            target = re.fullmatch(r"'SKU品项明细'!A(\d+)", detail_link.location)
            self.assertIsNotNone(target)
            target_row = int(target.group(1))
            self.assertEqual(detail.cell(target_row, sku_col).value, sku)
            first = min(i + 4 for i, r in enumerate(rows) if r[sku_col - 1] == sku)
            self.assertEqual(target_row, first)
            for label, sheet_name in (("SKU订单入口", "SKU订单明细"), ("成本原料入口", "成本原料")):
                link = row[hi.index(label)].hyperlink
                if link is None:
                    continue
                other = re.fullmatch(rf"'{sheet_name}'!A(\d+)", link.location)
                self.assertIsNotNone(other)
                other_sheet = self.book[sheet_name]
                other_headers = [c.value for c in other_sheet[3]]
                self.assertEqual(other_sheet.cell(int(other.group(1)), other_headers.index("菜品SKU编码") + 1).value, sku)
        # The order view is filterable the same way and sums same-SKU rows per order.
        orders = self.book["SKU订单明细"]
        oh = [c.value for c in orders[3]]
        self.assertIn("菜品SKU编码", oh)
        self.assertTrue(orders.auto_filter.ref.startswith("A3:"))
        yi = [list(r) for r in orders.iter_rows(min_row=4, values_only=True) if r[oh.index("菜品SKU编码")] == "乙"]
        self.assertEqual(len(yi), 2)
        self.assertEqual({r[oh.index("结账单号")] for r in yi}, {"001", "002"})
        self.assertTrue(all(_dec(r[oh.index("销量")]) == 1 for r in yi))
        self.assertEqual({r[oh.index("订单事实行号")] for r in yi}, {2, 3})

    def test_ingredient_trace_and_missing_evidence(self):
        sheet = self.book["成本原料"]
        headers = [c.value for c in sheet[3]]
        rows = [dict(zip(headers, r)) for r in sheet.iter_rows(min_row=4, values_only=True)]
        self.assertEqual(len(rows), 3)
        self.assertNotIn("丙", {r["菜品SKU编码"] for r in rows})
        flour = next(r for r in rows if r["原料名称"] == "面粉")
        self.assertEqual(flour["原料物品编码"], "W001")
        self.assertEqual(_dec(flour["毛料量"]), Decimal("100.125"))
        self.assertEqual(flour["基准单位"], "克")
        self.assertEqual(_dec(flour["基准单位毛料量"]), Decimal("96.12"))
        self.assertEqual(flour["消耗金额含税"], "123456789012345.6789")
        self.assertEqual(_dec(flour["净料量"]), Decimal(80))
        self.assertEqual(_dec(flour["加工份数"]), Decimal(2))
        self.assertEqual(_dec(flour["单位成本"]), Decimal(5))
        self.assertEqual(flour["主料"], "是")
        self.assertEqual(flour["成本版本"], CARD_SOURCE)
        self.assertEqual(flour["成本口径"], "按当前配方模拟")
        self.assertEqual(flour["成本卡状态"], "已配置")
        egg = next(r for r in rows if r["原料名称"] == "鸡蛋")
        for field in ("原料物品编码", "毛料量", "基准单位", "基准单位毛料量", "消耗金额含税"):
            self.assertIsNone(egg[field], field)
        self.assertEqual(egg["主料"], "否")
        # Product IDs and SKUs are bound to the same SKU index identity.
        index = self.book["SKU索引"]
        hi = [c.value for c in index[3]]
        sku_to_pid = {r[hi.index("菜品SKU编码")].value: r[hi.index("产品标识")].value
                      for r in index.iter_rows(min_row=4)}
        for row in rows:
            self.assertEqual(row["产品标识"], sku_to_pid[row["菜品SKU编码"]])
        # The SKU with no store card has no invented cost or ingredient link.
        bing = next(r for r in index.iter_rows(min_row=4) if r[hi.index("菜品SKU编码")].value == "丙")
        self.assertIsNone(bing[hi.index("成本（元）")].value)
        self.assertIn("无匹配门店卡", bing[hi.index("成本证据状态")].value)
        self.assertIsNone(bing[hi.index("成本原料入口")].value)
        self.assertIsNone(bing[hi.index("成本原料入口")].hyperlink)
        self.assertEqual(bing[hi.index("原料行数")].value, 0)
        self.assertEqual(bing[hi.index("品项行数")].value, 1)
        # Source links point into the source-version sheet, not an external file.
        first = next(r for r in index.iter_rows(min_row=4) if r[hi.index("菜品SKU编码")].value == "甲")
        src = first[hi.index("来源入口")].hyperlink
        self.assertIsNotNone(src)
        self.assertTrue(src.location.startswith("'来源版本'!"))
        self.assertEqual(self.book["来源版本"]["A2"].value, "item_sales")

    def test_summary_only_does_not_invent_detail_counts(self):
        abc = self.root / "abc.csv"
        abc.write_text(",".join(read_pos.ABC) + "\n甲,12,,10,热菜,\n", encoding="utf-8-sig")
        data = read_pos.load(abc, ENTERPRISE, STORE, DAY, DAY)
        facts = prepare(data, dict(SCOPE, source="pos"))
        self.assertTrue(data["summaryOnly"])
        path = self.root / "summary.xlsx"
        workbook.write(path, data, facts)
        book = load_workbook(path)
        try:
            index = book["SKU索引"]
            headers = [c.value for c in index[3]]
            row = next(r for r in index.iter_rows(min_row=4) if r[headers.index("标准显示名")].value == "甲")
            for field in ("品项行数", "关联订单数", "原料行数"):
                self.assertIsNone(row[headers.index(field)].value, field)
            self.assertIn("汇总口径", row[headers.index("成本证据状态")].value)
            self.assertIsNone(row[headers.index("品项明细入口")].value)
            self.assertIsNone(row[headers.index("成本原料入口")].value)
            self.assertEqual(book["SKU品项明细"].max_row, 3)
            self.assertEqual(book["成本原料"].max_row, 3)
            text = [c for line in book["追溯索引"].iter_rows(values_only=True) for c in line if c]
            self.assertTrue(any("菜品汇总" in str(v) for v in text))
            self.assertNotIn("SKU订单明细", text)
            self.assertNotIn("成本原料", text)
            summary = {r[0].value: r for r in book.active.iter_rows()}
            self.assertEqual(summary["成本覆盖率"][1].value, 0)
            self.assertIsNone(summary["已覆盖部分毛利"][1].value)
            self.assertEqual(summary["已覆盖部分毛利"][3].value, "缺少计算依据")
        finally:
            book.close()

    def test_formula_injection_precision_and_standard_round_trip(self):
        # Make one label look like a formula, then write again from a fresh fixture.
        data, facts = fixture()
        target = next(p for p in facts["products"] if p["label"] == "甲")
        target["label"] = "=1+2"
        for item in data["items"]:
            if item.get("product") == target["id"]:
                item["label"] = "=1+2"
        path = self.root / "inject.xlsx"
        workbook.write(path, data, facts)
        book = load_workbook(path)
        try:
            injected = [c for s in book for row in s.iter_rows() for c in row
                        if isinstance(c.value, str) and c.value.startswith("=")]
            self.assertTrue(injected)
            self.assertTrue(all(c.data_type == "s" for c in injected))
            self.assertFalse(any(c.data_type == "f" for s in book for row in s.iter_rows() for c in row))
            # A 17-digit amount is kept as its exact decimal text rather than rounded as a float.
            amount = next(c for row in book["成本原料"].iter_rows(min_row=4) for c in row
                          if c.value == "123456789012345.6789")
            self.assertEqual(amount.data_type, "s")
        finally:
            book.close()
        # Loading the generated standard workbook still recovers the same store scope and totals.
        loaded = read_pos.load(path, ENTERPRISE, STORE, DAY, DAY)
        self.assertTrue(loaded["standard"])
        again = prepare(loaded, dict(SCOPE, source="pos"))
        for key in ("units", "revenue", "skuCount"):
            self.assertEqual(again["summary"][key], facts["summary"][key], key)
        self.assertEqual({p["id"] for p in again["products"]}, {p["id"] for p in facts["products"]})



    def test_link_count_does_not_scale_with_detail_rows(self):
        data, facts = fixture()
        small = self.root / "small.xlsx"
        workbook.write(small, data, facts)
        book = load_workbook(small)
        try:
            before = sum(1 for _ in _links(book))
            detail_rows = book["SKU品项明细"].max_row - 3
        finally:
            book.close()
        self.assertEqual(detail_rows, 5)
        item = data["items"][0]
        data["items"].extend([deepcopy(item) for _ in range(20)])
        product = next(p for p in facts["products"] if p["id"] == item["product"])
        product["qty"] = product["qty"] + item["qty"] * 20
        big = self.root / "big.xlsx"
        workbook.write(big, data, facts)
        book = load_workbook(big)
        try:
            self.assertEqual(book["SKU品项明细"].max_row - 3, 25)
            self.assertEqual(sum(1 for _ in _links(book)), before)
        finally:
            book.close()


if __name__ == "__main__":
    unittest.main()
