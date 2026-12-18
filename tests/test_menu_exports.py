"""Replay the public download CLIs against originals in an isolated host installation."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from openpyxl import Workbook, load_workbook
from menu_fixture import build, STORE

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    "item_sales": "all_items_sales_and_returns_unsplit",
    "coupon_redemptions": "all_coupon_events",
    "store_dish_catalog": "all_store_dishes_and_combos",
    "dish_catalog": "all_hq_dishes_and_combos",
    "cost_cards": "all_cost_card_recipes",
}


def skill(dataset):
    return "download-meituan-" + dataset.replace("_", "-")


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

    def verify(self, dataset, evidence, *, success=True, empty=False, skills=ROOT / "skills"):
        path = self.folder / "proof.json"
        path.write_text(json.dumps(evidence))
        args = [sys.executable, str(skills / skill(dataset) / "scripts/verify.py"), "--evidence", str(path)]
        if not empty:
            args.append(str(self.folder / (dataset + ".xlsx")))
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
        fields = ("菜品SPU编码|菜品SKU编码|菜品名称|菜品分类|加工份数|售卖价|菜品规格|是否配置成本卡|物品成本(含税)|其他成本|目标毛利率|配方类型|配方名称|合计成本(含税)|成本卡毛利率(含税)|物品编码|物品名称|规格型号|成本单位|净料量|净料率|毛料量|消耗单价(含税)|消耗金额(含税)|是否主料|是否半成品|是否制备|是否辅助单位扣减料|基准单位|基准单位毛料量|替代料|门店是否可修改|菜品是否删除|备注|适用门店").split("|")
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
