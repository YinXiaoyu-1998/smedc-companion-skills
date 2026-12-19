"""Replay the public download CLIs against originals in an isolated host installation."""

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from openpyxl import Workbook, load_workbook
from menu_fixture import build, COUPON, COMBO, DISH, ITEM, STORE, save as save_workbook

ROOT = Path(__file__).resolve().parents[1]
CARD_HEADERS = ("菜品SPU编码|菜品SKU编码|菜品名称|菜品分类|加工份数|售卖价|菜品规格|是否配置成本卡|物品成本(含税)|其他成本|目标毛利率|配方类型|配方名称|合计成本(含税)|成本卡毛利率(含税)|物品编码|物品名称|规格型号|成本单位|净料量|净料率|毛料量|消耗单价(含税)|消耗金额(含税)|是否主料|是否半成品|是否制备|是否辅助单位扣减料|基准单位|基准单位毛料量|替代料|门店是否可修改|菜品是否删除|备注|适用门店").split("|")
SOURCES = {
    "item_sales": "all_items_sales_and_returns_unsplit",
    "coupon_redemptions": "all_coupon_events",
    "store_dish_catalog": "all_store_dishes_and_combos",
    "dish_catalog": "all_hq_dishes_and_combos",
    "cost_cards": "all_cost_card_recipes",
}


def skill(dataset):
    return "smedc-download-meituan-" + dataset.replace("_", "-")


class Exports(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.manifest = build(self.folder)

    def evidence(self, dataset):
        event = dataset in {"item_sales", "coupon_redemptions"}
        scope = {"dataset": dataset, "date": "2026-12-17" if event else "2026-12-14",
                 "filters": SOURCES[dataset], "storeNames": [] if dataset in {"cost_cards", "dish_catalog"} else [STORE],
                 "group": "合成餐饮", "accountRef": "demo"}
        if dataset == "coupon_redemptions":
            scope["partial"] = False
        date = "2026-12-18" if event else "2026-12-14"
        return {"expected": scope, "before": scope, "after": scope,
                "rowCount": self.manifest["rows"].get(dataset, 1),
                "observedAt": date + "T06:00:00+08:00",
                "export": {"scope": scope, "mode": "direct", "status": "complete",
                           "requestedAt": date + "T06:01:00+08:00", "downloadedAt": date + "T06:02:00+08:00"}}

    def verify(self, dataset, evidence, *, success=True, empty=False, skills=ROOT / "skills", original=None):
        path = self.folder / "proof.json"
        path.write_text(json.dumps(evidence))
        args = [sys.executable, str(skills / skill(dataset) / "scripts/verify.py"), "--evidence", str(path)]
        if not empty:
            args.append(str(original or self.folder / (dataset + ".xlsx")))
        result = subprocess.run(args, text=True, capture_output=True, cwd=self.folder)
        self.assertNotIn("synthetic-only", result.stdout + result.stderr)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse(result.stdout)

    def test_install_both_hosts_and_validate_same_s0_source_hashes(self):
        codex = self.folder / "codex"
        installed = subprocess.check_output([
            sys.executable, "skills/smedc-workflows/scripts/workflow.py", "install", "--json", json.dumps({
                "selected": ["meituan-daily-ingestion"], "sourceRevision": "a" * 40,
                "sourceSkillsRoot": str(ROOT / "skills"), "destinationRoot": str(codex),
            })], cwd=ROOT)
        hashes = json.loads(installed)["skillHashes"]
        wb = self.folder / "workbuddy"
        for cmd in ("install", "verify"):
            subprocess.check_output([sys.executable, "workbuddy/bsk/build.py", cmd, "--root", str(wb)], cwd=ROOT)
        libraries = set()
        for dataset in SOURCES:
            self.assertIn(skill(dataset), hashes)
            for root in (codex, wb):
                library = root / skill(dataset) / "scripts/workbook.py"
                libraries.add(library.read_bytes())
                if dataset in self.manifest["sha256"]:
                    proof = self.verify(dataset, self.evidence(dataset), skills=root)
                    self.assertEqual(proof["sha256"], self.manifest["sha256"][dataset])
        self.assertEqual(len(libraries), 1, "Standalone copies of the shared XLSX reader drifted")

    def test_stale_filters_task_old_request_zero_and_incomplete_export(self):
        name = "item_sales"
        evidence = self.evidence(name)
        evidence["export"].update(mode="async", taskId="new", downloadTaskId="old",
                                  taskRequestedAt=evidence["export"]["requestedAt"])
        self.verify(name, evidence, success=False)
        evidence["export"]["downloadTaskId"] = "new"
        self.verify(name, evidence)
        evidence["export"]["taskRequestedAt"] = "2026-12-17T06:01:00+08:00"
        self.verify(name, evidence, success=False)
        evidence = self.evidence(name)
        evidence["after"] = {**evidence["after"], "filters": "sales_only"}
        self.verify(name, evidence, success=False)
        evidence = self.evidence(name)
        evidence["rowCount"] = 6
        self.verify(name, evidence, success=False)
        evidence = self.evidence(name)
        del evidence["export"]
        evidence["rowCount"] = 0
        self.verify(name, evidence, success=False, empty=True)
        evidence["emptyResult"] = True
        result = self.verify(name, evidence, empty=True)
        self.assertEqual(result["status"], "observed_zero")
        self.assertNotIn("filePath", result)

    def test_header_reorder_formula_bad_last_row_and_truncation(self):
        name = "item_sales"
        evidence = self.evidence(name)
        path = self.folder / (name + ".xlsx")
        book = load_workbook(path)
        ws = book.active
        for row in range(3, 9):
            a, b = ws.cell(row, 3), ws.cell(row, 4)
            a.value, b.value = b.value, a.value
        book.save(path)
        self.verify(name, evidence)
        for row, col, data in [(8, 4, "合成二店"), (8, 3, "2026/12/16"), (8, 23, "=3-2"),
                               (8, 47, "x"), (3, 7, "门店名称"), (9, 1, None)]:
            cell = ws.cell(row, col)
            old, cell.value = cell.value, data
            book.save(path)
            self.verify(name, evidence, success=False)
            cell.value = old
        path.write_bytes(path.read_bytes()[:-50])
        self.verify(name, evidence, success=False)

    def test_partial_exclusive_cutoff_and_correct_cashier_store(self):
        name = "coupon_redemptions"
        evidence = self.evidence(name)
        evidence["expected"].update(date="2026-12-18", partial=True)
        path = self.folder / (name + ".xlsx")
        book = load_workbook(path)
        ws = book.active
        ws["A2"] = f"核销时间【2026/12/18 00:00:00-2026/12/18 05:59:59】；门店【{STORE}】"
        ws["M4"] = "2026/12/18 05:59:59"
        book.save(path)
        self.verify(name, evidence)
        ws["M4"] = "2026/12/18 06:00:00"
        book.save(path)
        self.verify(name, evidence, success=False)
        ws["M4"] = "2026/12/18 05:59:59"
        ws["E4"], ws["G4"] = "合成二店", STORE
        book.save(path)
        self.verify(name, evidence, success=False)

    def test_full_meituan_filters_and_narrow_or_unknown_variants(self):
        item = (
            f"营业日期【2026/12/17-2026/12/17】；门店【{STORE}】；加料(配菜)单独统计【未选中】；"
            "堂食餐盒单独统计【未选中】；销售方式【销售,退菜】；品项类型【菜品(含菜品绑定的做法加料及餐盒)】；"
            "菜品类型【单品+套餐明细】；菜品分类【全部】；菜品名称【全部】；菜品标签【全部】；订单分类【全部】；"
            "订单来源【全部】；新订单来源【全部】；订单子来源【全部】；订单号/原单号【全部】；销售金额【--】；"
            "点菜员【全部】；星期【全部】；标识【全部】；桌台区域【全部】"
        )
        coupon = (
            f"团购平台【全部】；核销/撤销时间【2026/12/17 00:00:00-2026/12/17 23:59:59】；门店【{STORE}】；"
            "收银项目名称【全部】；券类型【全部】；操作类型【全部】；操作人【全部】；团购券码【全部】；"
            "订单编号【全部】；订单来源【全部】"
        )
        for name, filters, variants in (
            ("item_sales", item, [
                ("销售,退菜", "销售"), ("单品+套餐明细", "单品+单品+套餐明细"), ("未选中", "选中"),
                ("新订单来源【全部】", "新订单来源【店内】"), ("销售金额【--】", "销售金额【50】"),
                ("菜品(含菜品绑定的做法加料及餐盒)", "菜品"), ("星期", "其他单独统计"),
            ]),
            ("coupon_redemptions", coupon, [
                ("团购平台【全部】", "团购平台【平台甲】"), ("收银项目名称【全部】", "收银项目名称【项目甲】"),
                ("操作类型【全部】", "操作类型【消费】"), ("订单编号【全部】", "订单编号【001】"),
                ("操作人", "未知条件"),
            ]),
        ):
            path = self.folder / (name + ".xlsx")
            book = load_workbook(path)
            sheet = book.active
            sheet["A2"] = filters
            if name == "item_sales":
                sheet["AC4"] = "2026-12-17T12:00:00"
                sheet["AB4"] = "+10.0000000"
            else:
                sheet["T4"] = ".5"
            book.save(path)
            self.verify(name, self.evidence(name))
            for key, replacement in variants:
                with self.subTest(key=key):
                    sheet["A2"] = filters.replace(key, replacement, 1)
                    book.save(path)
                    self.verify(name, self.evidence(name), success=False)
            sheet["A2"] = filters + "；未知单独统计【未选中】"
            book.save(path)
            self.verify(name, self.evidence(name), success=False)

    def test_store_export_without_query_count_requires_inventory_and_counts_both_sheets(self):
        name = "store_dish_catalog"
        proof = self.evidence(name)
        del proof["rowCount"]
        self.verify(name, proof, success=False)
        proof["export"]["listedStores"] = ["合成二店"]
        self.verify(name, proof, success=False)
        proof["export"]["listedStores"] = [STORE]
        result = self.verify(name, proof)
        self.assertEqual(result["rowCountSource"], "workbook")
        self.assertEqual(result["sheetRows"], {"菜品": 4, "套餐": 0})
        path = self.folder / (name + ".xlsx")
        book = load_workbook(path)
        combo = book["套餐"]
        combo.append([STORE, "15", "合成套餐", "主菜", "01", "02", "19", "固定", "固定分组",
                      "全部", "甲", "001", "1", "0"])
        book.save(path)
        result = self.verify(name, proof)
        self.assertEqual(result["sheetRows"], {"菜品": 4, "套餐": 1})
        self.assertEqual(result["rowCount"], 5)
        self.verify(name, {**proof, "rowCount": 4}, success=False)
        combo["A2"] = "合成二店"
        book.save(path)
        self.verify(name, proof, success=False)
        daily = self.evidence("item_sales")
        del daily["rowCount"]
        daily["export"]["listedStores"] = [STORE]
        self.verify("item_sales", daily, success=False)

    def test_missing_combo_sheet_and_duplicate_sku(self):
        name = "store_dish_catalog"
        path = self.folder / (name + ".xlsx")
        book = load_workbook(path)
        book["菜品"]["C5"] = "101"
        book.save(path)
        self.verify(name, self.evidence(name), success=False)
        book["菜品"]["C5"] = "104"
        del book["套餐"]
        book.save(path)
        self.verify(name, self.evidence(name), success=False)

    def test_hq_both_sheets_and_all_recipes(self):
        name = "dish_catalog"
        path = self.folder / (name + ".xlsx")
        book = Workbook()
        sheet = book.active
        sheet.title = "总部菜品"
        sheet.append("菜品编码（SPUID）|菜品编码（SKUID）|菜品名称|品牌|基础分类|一级分类编码|二级分类编码|规格名称|售卖价".split("|"))
        sheet.append(["11", "101", "甲", "合成", "分类", "01", "02", "标准", "10"])
        sheet.append(["12", "102", "套餐", "合成", "分类", "01", "02", "标准", "10"])
        combos = book.create_sheet("总部套餐")
        combos.append("套餐编码|套餐名称|套餐计价方式|品牌名称|售卖价|分组名称|分组类型|分组可选份数|菜品名称|菜品数量|菜品加价".split("|"))
        combos.append(["12", "套餐", "固定", "合成", "10", "菜", "固定分组", "全部", "甲", "1", "0"])
        book.save(path)
        proof = self.evidence(name)
        proof["rowCount"] = 3
        self.verify(name, proof)
        combos["I2"] = "缺失项"
        book.save(path)
        self.verify(name, proof, success=False)
        name = "cost_cards"
        path = self.folder / (name + ".xlsx")
        book = Workbook()
        sheet = book.active
        fields = CARD_HEADERS
        sheet.append(fields)
        sheet.append(["11", "101", "甲", "", "1", "10", "标准", "是", "4", "", "", "标准", "甲配方",
                      "4", "", "001", "合成原料", "", "克", *[""] * 13, "否", "", ""])
        other = book.copy_worksheet(sheet)
        other["L2"], other["AI2"] = "例外", STORE
        book.save(path)
        proof = self.evidence(name)
        proof["rowCount"] = 2
        self.verify(name, proof)
        other["M2"] = None
        book.save(path)
        self.verify(name, proof, success=False)

    def test_catalog_display_rows_and_distinct_spu_page_count(self):
        name = "dish_catalog"
        path = self.folder / (name + ".xlsx")
        book = Workbook()
        dishes = book.active
        dishes.title = "总部菜品"
        combos = book.create_sheet("总部套餐")
        query = "[菜品名称/助记码：不限]，[售卖状态：全部状态]，[菜品类型：全部类型],[菜品编码:不限],[菜品规格编码:不限],[条形码:不限]"
        for sheet in (dishes, combos):
            sheet.append(["菜品库", " "])
            sheet.append([f'"{query}"' if sheet is combos else query])
        dishes.append("菜品编码（SPUID）|菜品编码（SKUID）|菜品名称|品牌|基础分类|一级分类编码|二级分类编码|规格名称|售卖价".split("|"))
        dishes.append(["11", "101", "甲", "合成", "分类", "01", "", "标准", "10"])
        dishes.append(["11", "102", "甲", "合成", "分类", "01", "", "大", "20"])
        dishes.append(["12", "103", "套餐", "合成", "分类", "01", "", "", "20"])
        combos.append("套餐编码|套餐名称|套餐计价方式|品牌名称|售卖价|分组名称|分组类型|分组可选份数|菜品名称|菜品数字助记码|菜品数量|菜品加价".split("|"))
        combos.append(["12", "套餐", "固定", "合成", "20", "菜", "固定分组", "全部", "甲-标准", "012", "1", "0"])
        book.save(path)
        proof = self.evidence(name)
        del proof["rowCount"]
        proof["pageSpuCount"] = 2
        result = self.verify(name, proof)
        self.assertEqual([result[k] for k in ("spuCount","skuCount","comboCount","rowCount")], [2,3,1,4])
        self.assertEqual(result["sheetRows"], {"总部菜品": 3, "总部套餐": 1})
        self.verify(name, {**proof, "pageSpuCount": 3}, success=False)
        self.verify(name, {**proof, "rowCount": 3}, success=False)
        for address, value in (("B1", "101"), ("A2", '"' + query.replace("全部状态", "售卖中") + '"'),
                               ("J3", "未知列"), ("H4", "1"), ("I4", "甲"), ("I4", "套餐"), ("L4", "-1")):
            with self.subTest(field=address, value=value):
                prior, combos[address].value = combos[address].value, value
                book.save(path)
                self.verify(name, proof, success=False)
                combos[address].value = prior
        dishes.insert_rows(3, 7)
        book.save(path)
        self.verify(name, proof)
        dishes.insert_rows(3)
        book.save(path)
        self.verify(name, proof, success=False)

    def test_group_cost_card_titles_optional_flag_and_explicit_unconfigured(self):
        name = "cost_cards"
        path = self.folder / (name + ".xlsx")
        book = Workbook()
        sheet = book.active
        fields = CARD_HEADERS.copy()
        fields.insert(fields.index("是否半成品")+1, "是否加工品（智能订货）")
        for _ in range(2):
            sheet.append(["菜品成本卡导出列表"] * len(fields))
        sheet.append(fields)
        def append(**columns):
            sheet.append([columns.get(k) for k in fields])
        basic = dict(菜品SPU编码="11", 菜品SKU编码="101", 菜品名称="甲", 菜品分类="分类", 菜品规格="标准",
                     售卖价="10", 是否配置成本卡="是", 菜品是否删除="否")
        for i,flag in enumerate(["是", "否", ""]):
            append(**basic, 配方类型="标准", 配方名称="合成配方", 加工份数="1", 物品编码=str(i),
                   物品名称="合成原料", 成本单位="克", **{"是否加工品（智能订货）": flag})
        append(**{**basic, "菜品SKU编码":"102", "菜品规格":"大", "是否配置成本卡":"否"})
        book.save(path)
        proof = self.evidence(name)
        del proof["rowCount"]
        proof["pageSkuCount"] = 2
        result = self.verify(name, proof)
        self.assertEqual([result[k] for k in ("spuCount","skuCount","configuredRows","unconfiguredRows",
                          "configuredSkuCount","unconfiguredSkuCount","rowCount")], [1,2,3,1,1,1,4])
        self.verify(name, {**proof, "pageSkuCount": 4}, success=False)
        self.verify(name, {**proof, "rowCount": 3}, success=False)
        for address, value in (("A1", "101"), ("AA3", "未知字段"), ("AA4", "1"), ("M5", None), ("P5", None),
                               ("P7", "100"), ("AA7", "否"), ("H7", "是"), ("B7", "101"), ("AH7", "是")):
            with self.subTest(field=address, value=value):
                prior, sheet[address].value = sheet[address].value, value
                book.save(path)
                self.verify(name, proof, success=False)
                sheet[address].value = prior
        sheet.delete_cols(27)
        book.save(path)
        self.verify(name, proof)
        sheet.delete_cols(34, 2)
        book.save(path)
        self.verify(name, proof, success=False)

    def test_store_cost_cards_require_store_date_sheet_page_count_and_complete_rows(self):
        fields = "菜品SPU编码|菜品SKU编码|菜品名称|菜品分类|物品出库仓库|加工份数|售卖价|菜品规格|是否配置成本卡|物品成本(含税)|其他成本|目标毛利率|合计成本(含税)|成本卡毛利率(含税)|物品编码|物品名称|规格型号|成本单位|净料量|净料率|毛料量|消耗单价(含税)|消耗金额(含税)|是否主料|是否半成品|是否加工品（智能订货）|是否制备|是否辅助单位扣减料|基准单位|基准单位毛料量|替代料|菜品是否删除|备注".split("|")
        name = "cost_cards"
        proof = self.evidence(name)
        proof["expected"].update(dataset="store_cost_cards", filters="all_store_cost_cards", storeNames=[STORE])
        del proof["rowCount"]
        proof["pageSkuCount"] = 2
        path = self.folder / f"{STORE}1214-成本卡导出.xlsx"
        book = Workbook()
        ws = book.active
        ws.title = path.stem
        for _ in range(2):
            ws.append(["菜品成本卡导出列表"] * 33)
        ws.append(fields)
        for sku, ingredient in (("001", "原料甲"), ("001", "原料乙"), ("002", None)):
            data = dict(菜品SPU编码="11", 菜品SKU编码=sku, 菜品名称="菜甲", 物品出库仓库="主仓",
                        是否配置成本卡="是" if ingredient else "否", 菜品是否删除="否")
            if ingredient:
                data.update(物品编码=ingredient, 物品名称=ingredient, 成本单位="克", 加工份数="1",
                            净料率="95%", **{"合计成本(含税)": "4", "是否加工品（智能订货）": "否"})
            ws.append([data.get(k) for k in fields])
        book.save(path)
        result = self.verify(name, proof, original=path)
        self.assertEqual(result["scope"]["dataset"], "store_cost_cards")
        self.assertEqual([result[k] for k in ("skuCount","configuredRows","unconfiguredRows","rowCount")],
                         [2,2,1,3])
        for altered in ({"pageSkuCount": 3}, {"rowCount": 2}, {"after": {**proof["after"], "storeNames":["外店"]}}):
            self.verify(name, {**proof, **altered}, original=path, success=False)
        self.verify(name, {k:v for k,v in {**proof,"rowCount":3}.items() if k != "pageSkuCount"},
                    original=path, success=False)
        self.verify(name, {**self.evidence(name), "rowCount":3}, original=path, success=False)
        for filename in (f"其他{path.name}", f"{STORE}1215-成本卡导出.xlsx"):
            copy = self.folder / filename
            copy.write_bytes(path.read_bytes())
            self.verify(name, proof, original=copy, success=False)
        for address, value in (("A1","其他"), ("E3","其他列"), ("O4", None), ("R4",None), ("O6","001"),
                               ("AF4","是"), ("M4","5"), ("Z5","1")):
            with self.subTest(address=address):
                old, ws[address].value = ws[address].value, value
                book.save(path)
                self.verify(name, proof, original=path, success=False)
                ws[address].value = old
        ws.title = "其他门店"
        book.save(path)
        self.verify(name, proof, original=path, success=False)
        long_store = "合成测试" * 8
        proof["expected"]["storeNames"] = [long_store]
        path = self.folder / f"{long_store}1214-成本卡导出.xlsx"
        ws.title = path.stem[:31]
        book.save(path)
        self.verify(name, proof, original=path)


def bulk_item_row(store, day, order, *, dish="甲", quantity="1", amount="10", at=None):
    stamp = at or day + " 12:00:00"
    return {"门店名称": store, "营业日期": day.replace("-", "/"), "订单号": order, "品项名称": dish,
            "销售方式": "销售", "销售数量": quantity, "销售金额(元)": amount, "品项收入(元)": amount,
            "点菜时间": stamp, "下单时间": stamp, "接单/结账/退菜时间": stamp}


def bulk_coupon_row(store, at, *, operation="消费", platform="美团"):
    return {"收银门店名称": store, "核销/撤销时间": at, "操作类型": operation, "团购平台": platform,
            "团购券码": "synthetic-only", "次卡核销/撤销份数": "1", "抵扣金额(元)": "10"}


def bulk_dish_row(store, sku, *, spu=None, name="菜"):
    return {"门店名称": store, "菜品编码（SPUID）": spu or "spu-" + sku, "菜品编码（SKUID）": sku,
            "菜品名称": name, "售卖价": "10", "当前售卖状态": "售卖中"}


def bulk_combo_row(store, code, *, name="套餐", dish="菜", quantity="1"):
    return {"门店名称": store, "套餐编码": code, "套餐名称": name, "分组名称": "固定分组",
            "分组可选份数": "全部", "菜品名称": dish, "菜品数量": quantity, "售卖价": "10",
            "菜品加价": "0"}


def bulk_report_book(dataset, records, heading):
    columns = ITEM if dataset == "item_sales" else COUPON
    title = "品项销售明细" if dataset == "item_sales" else "团购核销明细"
    book = Workbook()
    sheet = book.active
    sheet.title = title
    sheet.append([title])
    sheet.append([heading])
    sheet.append(columns)
    for record in records:
        sheet.append([record.get(name, "") for name in columns])
    sheet.append(["合计"])
    return book


def bulk_menu_book(dishes, combos):
    book = Workbook()
    book.remove(book.active)
    for title, columns, records in (("菜品", DISH, dishes), ("套餐", COMBO, combos)):
        sheet = book.create_sheet(title)
        sheet.append(columns)
        for record in records:
            sheet.append([record.get(name, "") for name in columns])
    return book


class BulkExports(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.a, self.b = "合成一店", "合成二店"

    @staticmethod
    def change_scope(evidence, **changes):
        result = json.loads(json.dumps(evidence))
        for key in ("expected", "before", "after"):
            result[key].update(changes)
        result["export"]["scope"].update(changes)
        return result

    def scope(self, dataset, stores, start, end):
        scope = {"dataset": dataset, "filters": SOURCES[dataset], "accountRef": "demo",
                 "group": "合成餐饮", "storeNames": stores, "startDate": start, "endDate": end}
        if dataset == "coupon_redemptions":
            scope["partial"] = False
        return scope

    def evidence(self, dataset, stores, start, end, count, observed):
        scope = self.scope(dataset, stores, start, end)
        moment = datetime.fromisoformat(observed)
        requested = (moment + timedelta(minutes=1)).isoformat(timespec="seconds")
        downloaded = (moment + timedelta(minutes=2)).isoformat(timespec="seconds")
        return {"menuSourceVersion": 2, "expected": scope, "before": scope, "after": scope,
                "rowCount": count, "observedAt": observed,
                "export": {"scope": scope, "status": "complete", "mode": "direct",
                           "requestedAt": requested, "downloadedAt": downloaded}}

    def check(self, dataset, evidence, path, *, success=True):
        proof = self.folder / "bulk-proof.json"
        proof.write_text(json.dumps(evidence))
        result = subprocess.run(
            [sys.executable, str(ROOT / "skills" / skill(dataset) / "scripts/verify.py"),
             "--evidence", str(proof), str(path)], text=True, capture_output=True, cwd=self.folder)
        self.assertNotIn("synthetic-only", result.stdout + result.stderr)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse(result.stdout)
        return result

    def item_fixture(self):
        start, end = "2026-12-01", "2026-12-02"
        first = bulk_item_row(self.a, start, "001")
        records = [first, dict(first), bulk_item_row(self.a, end, "002", dish="乙"),
                   bulk_item_row(self.b, start, "003", dish="丙")]
        heading = "营业日期【2026/12/01-2026/12/02】；门店【已选2个】"
        return bulk_report_book("item_sales", records, heading), start, end

    def test_bulk_item_sales_store_day_counts_duplicates_and_a1_dimension(self):
        book, start, end = self.item_fixture()
        path = self.folder / "bulk-item.xlsx"
        save_workbook(book, path, wrong_dimension=True)
        original = path.read_bytes()
        proof = self.evidence("item_sales", [self.a, self.b], start, end, 4,
                              "2026-12-03T06:00:00+08:00")
        summary = self.check("item_sales", proof, path)
        self.assertEqual(summary["status"], "verified")
        self.assertEqual(summary["rowCount"], 4)
        self.assertEqual(summary["scope"], proof["expected"])
        self.assertEqual(summary["menuSource"], {
            "version": 2, "storeNames": [self.a, self.b], "rowCount": 4,
            "observedAt": proof["observedAt"], "filters": SOURCES["item_sales"]})
        self.assertEqual(set(summary["menuSource"]),
                         {"version", "storeNames", "rowCount", "observedAt", "filters"})
        self.assertEqual(summary["storeDayRows"], [
            {"storeName": self.a, "date": start, "rowCount": 2},
            {"storeName": self.a, "date": end, "rowCount": 1},
            {"storeName": self.b, "date": start, "rowCount": 1}])
        self.assertEqual(summary["missingStoreDays"], [{"storeName": self.b, "date": end}])
        self.assertEqual((summary["expectedStoreDays"], summary["observedStoreDays"]), (4, 3))
        self.assertIs(summary["completeStoreDays"], False)
        self.assertEqual(summary["sha256"], hashlib.sha256(original).hexdigest())
        self.assertEqual(path.read_bytes(), original)

    def test_bulk_report_header_store_set_window_and_missing_store(self):
        book, start, end = self.item_fixture()
        path = self.folder / "bulk-item.xlsx"
        proof = self.evidence("item_sales", [self.a, self.b], start, end, 4,
                              "2026-12-03T06:00:00+08:00")
        full = ("营业日期【2026/12/01-2026/12/02】；门店【已选2个】；加料(配菜)单独统计【未选中】；"
                "堂食餐盒单独统计【未选中】；销售方式【销售,退菜】；"
                "品项类型【菜品(含菜品绑定的做法加料及餐盒)】；菜品类型【单品+套餐明细】；"
                "菜品分类【全部】；菜品名称【全部】；菜品标签【全部】；订单分类【全部】；"
                "订单来源【全部】；新订单来源【全部】；订单子来源【全部】；订单号/原单号【全部】；"
                "销售金额【--】；点菜员【全部】；星期【全部】；标识【全部】；桌台区域【全部】")
        variants = [
            (full, True),
            ("营业日期【2026/12/01-2026/12/02】；门店【合成二店、合成一店】", True),
            ("营业日期【2026/12/01-2026/12/02】；门店【合成一店,合成二店】", True),
            ("营业日期【2026/12/01 00:00:00-2026/12/02 23:59:59】；门店【已选2个】", True),
            ("营业日期【2026/12/01-2026/12/02】；门店【已选3个】", False),
            ("营业日期【2026/12/01-2026/12/02】；门店【合成一店】", False),
            ("营业日期【2026/12/01-2026/12/02】；门店【合成一店,合成二店,合成三店】", False),
            ("营业日期【2026/11/30-2026/12/02】；门店【已选2个】", False),
            ("营业日期【2026/12/01-2026/12/03】；门店【已选2个】", False),
            ("营业日期【2026/12/01 00:00:00-2026/12/02 00:00:00】；门店【已选2个】", False),
        ]
        for heading, ok in variants:
            with self.subTest(heading=heading):
                book.active["A2"] = heading
                save_workbook(book, path)
                self.check("item_sales", proof, path, success=ok)
        book.active["A2"] = "营业日期【2026/12/01-2026/12/02】；门店【已选2个】"
        ws = book.active
        column = ITEM.index("门店名称") + 1
        ws.cell(4, column).value = "未知店"
        save_workbook(book, path)
        self.check("item_sales", proof, path, success=False)
        ws.cell(4, column).value = self.a
        ws.cell(4, ITEM.index("营业日期") + 1).value = "2026/12/03"
        save_workbook(book, path)
        self.check("item_sales", proof, path, success=False)
        ws.cell(4, ITEM.index("营业日期") + 1).value = "2026/12/01"
        three = [self.a, self.b, "合成三店"]
        proof3 = self.evidence("item_sales", three, start, end, 4, proof["observedAt"])
        ws["A2"] = "营业日期【2026/12/01-2026/12/02】；门店【已选3个】"
        save_workbook(book, path)
        result = self.check("item_sales", proof3, path, success=False)
        self.assertIn("Declared store set missing", result.stderr)

    def test_bulk_scope_limits_and_version_boundaries(self):
        start, end = "2026-10-01", "2026-10-31"
        days = [datetime.fromisoformat(start).date() + timedelta(days=i) for i in range(31)]
        records = [bulk_item_row(self.a, day.isoformat(), f"{i:03d}") for i, day in enumerate(days)]
        book = bulk_report_book("item_sales", records,
                                "营业日期【2026/10/01-2026/10/31】；门店【已选1个】")
        path = self.folder / "bulk-31-days.xlsx"
        save_workbook(book, path)
        proof = self.evidence("item_sales", [self.a], start, end, 31, "2026-11-01T06:00:00+08:00")
        summary = self.check("item_sales", proof, path)
        self.assertIs(summary["completeStoreDays"], True)
        self.assertEqual((summary["expectedStoreDays"], summary["observedStoreDays"]), (31, 31))
        result = self.check("item_sales", self.change_scope(proof, startDate="2026-09-30"), path,
                            success=False)
        self.assertIn("31 consecutive days", result.stderr)
        self.check("item_sales", self.change_scope(proof, startDate="2026-11-01"), path, success=False)
        self.check("item_sales", self.change_scope(proof, startDate="2026-10-1"), path, success=False)
        self.check("item_sales", self.change_scope(proof, storeNames=[self.a, self.a]), path, success=False)
        self.check("item_sales", self.change_scope(proof, storeNames=[]), path, success=False)
        self.check("item_sales", self.change_scope(proof, partial=False), path, success=False)
        too_many = [f"合成店{i:04d}" for i in range(1001)]
        self.check("item_sales", self.change_scope(proof, storeNames=too_many), path, success=False)
        boundary = [f"合成店{i:04d}" for i in range(1000)]
        at_limit = self.change_scope(proof, storeNames=boundary, startDate="2026-12-01",
                                    endDate="2026-12-10")
        at_limit["observedAt"] = "2026-12-11T06:00:00+08:00"
        at_limit["export"].update(requestedAt="2026-12-11T06:01:00+08:00",
                                  downloadedAt="2026-12-11T06:02:00+08:00")
        result = self.check("item_sales", at_limit, path, success=False)
        self.assertNotIn("10000 store-days", result.stderr)
        over_limit = self.change_scope(at_limit, endDate="2026-12-11")
        over_limit["observedAt"] = "2026-12-12T06:00:00+08:00"
        result = self.check("item_sales", over_limit, path, success=False)
        self.assertIn("10000 store-days", result.stderr)
        for field in ("workflowAction", "emptyResult"):
            self.check("item_sales", {**proof, field: True}, path, success=False)
        for value in (3, "2", True):
            bad = json.loads(json.dumps(proof))
            bad["menuSourceVersion"] = value
            self.check("item_sales", bad, path, success=False)
        no_version = json.loads(json.dumps(proof))
        del no_version["menuSourceVersion"]
        self.check("item_sales", no_version, path, success=False)
        zero = json.loads(json.dumps(proof))
        zero["rowCount"] = 0
        del zero["export"]
        self.check("item_sales", zero, path, success=False)
        self.check("item_sales", {**proof, "rowCount": 5}, path, success=False)
        stale = json.loads(json.dumps(proof))
        stale["export"]["requestedAt"] = "2026-10-31T06:00:00+08:00"
        self.check("item_sales", stale, path, success=False)
        async_proof = json.loads(json.dumps(proof))
        async_proof["export"].update(mode="async", taskId="new", downloadTaskId="new",
                                      taskRequestedAt=proof["export"]["requestedAt"])
        self.check("item_sales", async_proof, path)

    def test_bulk_coupon_uses_event_day_and_requires_partial_false(self):
        start, end = "2026-12-01", "2026-12-02"
        records = [bulk_coupon_row(self.a, "2026-12-01 10:00:00"),
                   bulk_coupon_row(self.a, "2026-12-01 23:59:59", operation="撤销"),
                   bulk_coupon_row(self.a, "2026-12-02 00:00:00"),
                   bulk_coupon_row(self.b, "2026-12-01 12:00:00")]
        heading = "核销/撤销时间【2026/12/01 00:00:00-2026/12/02 23:59:59】；门店【已选2个】"
        book = bulk_report_book("coupon_redemptions", records, heading)
        path = self.folder / "bulk-coupon.xlsx"
        save_workbook(book, path, wrong_dimension=True)
        proof = self.evidence("coupon_redemptions", [self.a, self.b], start, end, 4,
                              "2026-12-03T06:00:00+08:00")
        summary = self.check("coupon_redemptions", proof, path)
        self.assertEqual(summary["missingStoreDays"], [{"storeName": self.b, "date": end}])
        self.assertEqual(summary["storeDayRows"][0], {"storeName": self.a, "date": start, "rowCount": 2})
        partial = self.change_scope(proof, partial=True)
        self.check("coupon_redemptions", partial, path, success=False)
        for holder in ("expected", "before", "after"):
            del partial[holder]["partial"]
        del partial["export"]["scope"]["partial"]
        self.check("coupon_redemptions", partial, path, success=False)
        outside = bulk_report_book("coupon_redemptions", [
            bulk_coupon_row(self.a, "2026-12-03 00:00:00")], heading)
        save_workbook(outside, path)
        self.check("coupon_redemptions", proof, path, success=False)
        same_day = json.loads(json.dumps(proof))
        same_day["observedAt"] = "2026-12-02T06:00:00+08:00"
        self.check("coupon_redemptions", same_day, path, success=False)

    def menu_fixture(self, *, dishes=None, combos=None):
        if dishes is None:
            dishes = [bulk_dish_row(self.a, "101"), bulk_dish_row(self.a, "102"),
                      bulk_dish_row(self.b, "101"), bulk_dish_row(self.b, "103")]
        if combos is None:
            combos = [bulk_combo_row(self.a, "c1"), bulk_combo_row(self.b, "c2")]
        return bulk_menu_book(dishes, combos)

    def test_bulk_store_menu_one_observation_day_per_store_skus_and_combos(self):
        day = "2026-12-14"
        book = self.menu_fixture()
        path = self.folder / "bulk-menu.xlsx"
        save_workbook(book, path)
        proof = self.evidence("store_dish_catalog", [self.a, self.b], day, day, 6,
                              "2026-12-14T06:00:00+08:00")
        summary = self.check("store_dish_catalog", proof, path)
        self.assertEqual(summary["sheetRows"], {"菜品": 4, "套餐": 2})
        self.assertEqual(summary["storeRows"], [
            {"storeName": self.a, "菜品": 2, "套餐": 1},
            {"storeName": self.b, "菜品": 2, "套餐": 1}])
        self.assertEqual(summary["menuSource"]["rowCount"], 6)
        inventory = json.loads(json.dumps(proof))
        del inventory["rowCount"]
        inventory["export"]["listedStores"] = [self.a, self.b]
        result = self.check("store_dish_catalog", inventory, path)
        self.assertEqual((result["rowCount"], result["rowCountSource"]), (6, "workbook"))
        no_list = json.loads(json.dumps(inventory))
        del no_list["export"]["listedStores"]
        self.check("store_dish_catalog", no_list, path, success=False)
        self.check("store_dish_catalog",
                   self.change_scope(proof, startDate="2026-12-13"), path, success=False)
        self.check("store_dish_catalog",
                   self.change_scope(proof, endDate="2026-12-15"), path, success=False)
        self.check("store_dish_catalog", {**proof, "rowCount": 5}, path, success=False)
        duplicate = [bulk_dish_row(self.a, "101"), bulk_dish_row(self.a, "101"),
                     bulk_dish_row(self.b, "101"), bulk_dish_row(self.b, "103")]
        save_workbook(self.menu_fixture(dishes=duplicate), path)
        self.check("store_dish_catalog", proof, path, success=False)
        unknown_combo = [bulk_combo_row(self.a, "c1"), bulk_combo_row("未知店", "c2")]
        save_workbook(self.menu_fixture(combos=unknown_combo), path)
        self.check("store_dish_catalog", proof, path, success=False)
        without_b_dishes = [bulk_dish_row(self.a, "101"), bulk_dish_row(self.a, "102")]
        save_workbook(self.menu_fixture(dishes=without_b_dishes), path)
        self.check("store_dish_catalog", proof, path, success=False)
        missing_combo_sheet = self.menu_fixture()
        del missing_combo_sheet["套餐"]
        save_workbook(missing_combo_sheet, path)
        self.check("store_dish_catalog", proof, path, success=False)

    def test_bulk_v2_is_not_available_for_cost_cards_or_headquarters_catalog(self):
        for dataset in ("cost_cards", "dish_catalog"):
            proof = self.folder / "unsupported.json"
            proof.write_text(json.dumps({"menuSourceVersion": 2}))
            result = subprocess.run(
                [sys.executable, str(ROOT / "skills" / skill(dataset) / "scripts/verify.py"),
                 "--evidence", str(proof)], text=True, capture_output=True, cwd=self.folder)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertFalse(result.stdout)
