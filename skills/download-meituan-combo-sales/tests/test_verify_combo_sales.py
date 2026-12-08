"""Contract and synthetic-workbook tests for the combo sales verifier."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from openpyxl import Workbook


SKILL_ROOT = Path(__file__).resolve().parents[1]
SOURCE_SCRIPT = SKILL_ROOT / "scripts" / "verify_combo_sales.py"
TITLE = "单品关联套餐销售明细"
HEADERS = [
    "地区", "门店", "菜品编码", "套餐", "单品名称", "菜品类型", "单位", "规格",
    "菜品大类", "销售数量", "销售额(元)", "菜品优惠(元)", "菜品收入(元)",
]


def filter_summary(day, store_text):
    values = {
        "营业日期": f"{day} 至 {day}",
        "门店": store_text,
        "统计方式": "套餐明细",
        "按门店统计": "是",
        "显示菜品规格": "是",
        "同名菜品合并统计": "否",
        "菜品分类": "全部",
        "菜品名称": "全部",
        "订单分类": "全部",
        "菜品下单来源": "全部",
    }
    return "；".join(f"{key}【{value}】" for key, value in values.items())


class ComboSalesVerifierTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.workbook = self.root / "meituan_combo_sales_20261207.xlsx"
        self.make_workbook()

    def make_workbook(self, day="2026-12-07", stores=("门店甲", "门店乙"),
                      store_text="已选 2 家门店"):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = TITLE
        sheet.append([TITLE])
        sheet.append([filter_summary(day, store_text)])
        sheet.append(HEADERS)
        for store in stores:
            sheet.append(["华东", store, "C001", "套餐", "单品", "子菜", "份", "小", "主食", 1, 10, 0, 10])
        workbook.save(self.workbook)
        workbook.close()

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, str(SOURCE_SCRIPT), str(self.workbook), *args],
            capture_output=True, text=True, check=False,
        )

    def payload(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_accepts_matching_selected_stores(self):
        result = self.invoke("--date", "2026-12-07", "--store", "门店甲", "--store", "门店乙")
        payload = self.payload(result)
        self.assertEqual(payload["rowCount"], 2)
        self.assertEqual(payload["storeCount"], 2)
        self.assertEqual(payload["storesObserved"], ["门店乙", "门店甲"])
        self.assertEqual(payload["requestedStoresWithoutRows"], [])

    def test_accepts_explicit_all_stores_scope(self):
        result = self.invoke("--date", "2026-12-07", "--all-stores")
        payload = self.payload(result)
        self.assertEqual(payload["requestedStoresWithoutRows"], [])

    def test_rejects_wrong_business_day(self):
        result = self.invoke("--date", "2026-12-08", "--store", "门店甲")
        self.assertEqual(result.returncode, 1)
        self.assertIn("营业日", result.stderr)

    def test_rejects_extra_store(self):
        result = self.invoke("--date", "2026-12-07", "--store", "门店甲")
        self.assertEqual(result.returncode, 1)
        self.assertIn("范围外", result.stderr)

    def test_missing_store_is_reported_separately_from_extra_store(self):
        result = self.invoke("--date", "2026-12-07", "--store", "门店甲",
                             "--store", "门店乙", "--store", "门店丙")
        payload = self.payload(result)
        self.assertEqual(payload["storesObserved"], ["门店乙", "门店甲"])
        self.assertEqual(payload["requestedStoresWithoutRows"], ["门店丙"])
        self.assertNotIn("范围外", result.stderr)

    def test_requires_explicit_scope(self):
        result = self.invoke("--date", "2026-12-07")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--all-stores", result.stderr)
        self.assertIn("--store", result.stderr)

    def test_rejects_conflicting_scope(self):
        result = self.invoke("--date", "2026-12-07", "--all-stores", "--store", "门店甲")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--all-stores", result.stderr)
        self.assertIn("--store", result.stderr)

    def test_rejects_empty_store_name(self):
        result = self.invoke("--date", "2026-12-07", "--store", "  ")
        self.assertEqual(result.returncode, 2)
        self.assertIn("nonblank", result.stderr)
