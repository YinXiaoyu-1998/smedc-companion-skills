from datetime import date
from io import BytesIO
from pathlib import Path
import sys
import unittest

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from verify_inventory import detail_rows


class InventoryExportTest(unittest.TestCase):
    def transfer(self, status, shipped, linked, *, after_total=False, duplicate_store=False):
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["调拨单"])
        sheet.append(["调拨单号", "transfer-001", "调出门店", "甲店", "调出仓库", "主仓"])
        sheet.append(["调入门店", "乙店", "调入仓库", "收货仓", "单据状态", status])
        if duplicate_store:
            sheet.append(["调出门店", "丙店"])
        sheet.append(["调拨出库日期", "2026/01/03", "调拨入库日期", "2026/01/04", "发货时间", shipped,
                      "关联单据", linked])
        sheet.append(["序号", "物品编码", "物品名称", "基准单位", "基准单位数量", "调拨金额"])
        sheet.append(["1", "001", "羊肉", "kg", "2.5", "150.00"])
        sheet.append(["合计"])
        if after_total:
            sheet.append(["2", "002", "青菜", "kg", "1", "10.00"])
        sheet.append(["收货人", None, "签字"])
        data = BytesIO()
        workbook.save(data)
        data.seek(0)
        return data

    def test_completed_transfer_uses_each_direction_own_date_and_store(self):
        for kind, store, day, warehouse in [
            ("transfer_out", "甲店", 3, "主仓"),
            ("transfer_in", "乙店", 4, "收货仓"),
        ]:
            with self.subTest(kind=kind):
                day = date(2026, 1, day)
                doc, rows = detail_rows(self.transfer("已收货", "", "DBCK01"), kind, store, day, day)
                self.assertEqual(doc, "transfer-001")
                self.assertEqual(len(rows), 1)
                row = rows[0]
                self.assertEqual((row["date"], row["warehouse"], row["item_code"], row["quantity"]),
                                 (str(day), warehouse, "001", "2.5"))
                self.assertEqual(row.get("amount"), "150.00" if kind == "transfer_in" else None)

    def test_shipped_outbound_without_receipt_counts_only_as_outbound(self):
        day = date(2026, 1, 3)
        _, rows = detail_rows(self.transfer("待收货", "2026-01-03 08:00:00", "DBCK01"),
                              "transfer_out", "甲店", day, day)
        self.assertEqual(rows[0]["status"], "待收货")
        self.assertEqual(rows[0]["source_links"], {"关联单据": "DBCK01"})
        with self.assertRaisesRegex(ValueError, "未满足"):
            detail_rows(self.transfer("待收货", "", "DBCK01"), "transfer_out", "甲店", day, day)
        with self.assertRaisesRegex(ValueError, "未满足"):
            day = date(2026, 1, 4)
            detail_rows(self.transfer("待收货", "2026-01-03 08:00:00", "DBCK01"),
                        "transfer_in", "乙店", day, day)

    def test_store_scope_is_checked_independently_of_file_name(self):
        with self.assertRaisesRegex(ValueError, "门店不一致"):
            day = date(2026, 1, 3)
            detail_rows(self.transfer("已收货", "", "DBCK01"), "transfer_out", "乙店", day, day)

    def test_conflicting_store_or_details_after_total_cannot_pass_as_complete(self):
        day = date(2026, 1, 3)
        for store, option in [("丙店", "duplicate_store"), ("甲店", "after_total")]:
            with self.subTest(option=option), self.assertRaises(ValueError):
                data = self.transfer("已收货", "", "DBCK01", **{option: True})
                detail_rows(data, "transfer_out", store, day, day)


if __name__ == "__main__":
    unittest.main()
