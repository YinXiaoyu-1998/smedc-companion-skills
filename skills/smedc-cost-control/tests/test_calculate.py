import sys
import unittest
from decimal import localcontext
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from calculate import COVERAGE, EXCLUDED_FIELDS, FIELDS, calculate, excluded_sales_rows


class CostControlTest(unittest.TestCase):
    def setUp(self):
        day = "2026-01-03"
        item = {"store": "样本店", "item_code": "001", "item_name": "羊肉", "unit": "kg"}
        self.data = {
            "start_date": day,
            "end_date": day,
            "stores": [{"store": item["store"], "complete": sorted(COVERAGE)}],
            "snapshots": [
                dict(item, kind="opening", quantity="20", source="open#3"),
                dict(item, kind="closing", quantity="30", source="close#4"),
            ],
            "movements": [
                dict(item, date=day, kind="other_receipt", quantity="10", amount="200", source="1#2"),
                dict(item, date=day, kind="purchase_receipt", quantity="20", amount="800", source="2#2"),
                dict(item, date=day, kind="delivery_receipt", quantity="30", amount="1400", source="3#2"),
                dict(item, date=day, kind="transfer_in", quantity="10", amount="400", source="4#2"),
                dict(item, date=day, kind="transfer_out", quantity="5", source="5#2"),
                dict(item, date=day, kind="damage", quantity="2", source="6#2"),
            ],
            "sales": [
                {"store": item["store"], "date": day, "dish": "A", "quantity": "80", "source": "a:15"},
                {"store": item["store"], "date": day, "dish": "B", "quantity": "20", "source": "b:2"},
            ],
            "recipes": [
                dict(item, dish="A", quantity="0.5", source="card-a@1#2"),
                dict(item, dish="B", quantity="0.5", source="card-b@1#2"),
            ],
        }

    def row(self):
        rows = [dict(zip(FIELDS, row)) for row in calculate(self.data)]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_exact_hand_check_for_two_dishes_and_all_flows(self):
        row = self.row()
        self.assertEqual(row["物品编码"], "001")
        self.assertEqual(row["加权单价"], "40.00000000")
        self.assertEqual([row["实际用量"], row["实际金额"]], ["53", "2120.00"])
        self.assertEqual([row["理论用量"], row["理论金额"]], ["50.0", "2000.00"])
        self.assertEqual([row["用量差额"], row["金额差额"], row["状态"]], ["3.0", "120.00", "完整"])

    def test_partial_sources_withhold_only_dependent_metrics(self):
        self.data["stores"][0]["complete"].remove("transfer_out")
        row = self.row()
        self.assertEqual(row["加权单价"], "40.00000000")
        self.assertEqual(row["理论金额"], "2000.00")
        self.assertEqual(row["实际金额"], "")
        self.assertEqual(row["金额差额"], "")
        self.assertIn("库存流转取数不完整", row["状态"])

    def test_missing_inventory_and_missing_recipe_never_mean_zero(self):
        self.data["snapshots"].pop()
        self.data["recipes"].pop()
        row = self.row()
        self.assertEqual(row["期末量"], "")
        self.assertEqual(row["实际用量"], "")
        self.assertEqual(row["理论用量"], "40.0")
        self.assertIn("盘点缺失或范围不足", row["状态"])
        self.assertIn("1 个售出菜品身份已排除", row["状态"])

    def test_excluded_dish_keeps_known_material_math_and_audit(self):
        sale = self.data["sales"][1]
        sale.update(channel="单品", dish_name="羊锅", excluded_reason="销量缺 SKU／规格",
                    candidate_specifications="小、中")
        # A second verified sale for the same dish in the other source channel counts too.
        self.data["sales"].append(dict(self.data["sales"][0], channel="套餐子菜", quantity="10", source="combo#4"))
        extra = dict(self.data["snapshots"][0], item_code="002", source="open#5")
        self.data["snapshots"].append(extra)
        audit = []
        first, second = [dict(zip(FIELDS, row)) for row in calculate(self.data, audit)]
        excluded = [dict(zip(EXCLUDED_FIELDS, row)) for row in excluded_sales_rows(audit)]
        self.assertEqual(first["理论用量"], "45.0")
        self.assertEqual(first["金额差额"], "320.00")
        self.assertIn("差额为试算", first["状态"])
        self.assertEqual(second["理论用量"], "")
        self.assertEqual(len(excluded), 1)
        self.assertEqual([excluded[0][k] for k in ("菜品", "销量", "候选规格", "首条证据")],
                         ["羊锅", "20", "小、中", "b:2"])

    def test_exclusion_is_per_sale_and_survives_offsetting_returns(self):
        valid = self.data["sales"][0]
        for source, qty in [("s:1", "2"), ("r:1", "-2")]:
            self.data["sales"].append(dict(valid, quantity=qty, source=source, excluded_reason="待核实"))
        audit = []
        row = dict(zip(FIELDS, next(calculate(self.data, audit))))
        self.assertEqual(row["理论用量"], "50.0")
        self.assertIn("差额为试算", row["状态"])
        self.assertEqual([sale["source"] for sale in audit], ["s:1", "r:1"])
        self.data["recipes"].clear()
        self.data["sales"] = audit
        self.assertEqual(self.row()["理论用量"], "")

    def test_half_cent_rounding_with_recurring_unit_price(self):
        self.data["movements"] = [dict(self.data["movements"][0], quantity="7", amount="1")]
        self.data["snapshots"][1]["quantity"] = "26.965"
        self.data["sales"] = []
        with localcontext(prec=50):
            self.assertEqual(self.row()["金额差额"], "0.01")

    def test_no_inbound_preserves_quantity_difference(self):
        self.data["snapshots"][0]["quantity"] = "90"
        self.data["movements"] = self.data["movements"][-2:]
        row = self.row()
        self.assertEqual(row["用量差额"], "3.0")
        self.assertEqual(row["加权单价"], "")
        self.assertEqual(row["金额差额"], "")

    def test_same_item_code_stays_separate_for_each_store(self):
        store = "样本二店"
        self.data["stores"].append({"store": store, "complete": []})
        self.data["snapshots"].append(dict(self.data["snapshots"][0], store=store, unit="斤"))
        rows = [dict(zip(FIELDS, row)) for row in calculate(self.data)]
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["门店"]: row["单位"] for row in rows}, {"样本店": "kg", store: "斤"})

    def test_rejects_repeated_source(self):
        row = self.data["movements"][0]
        self.data["movements"].append(row.copy())
        with self.assertRaisesRegex(ValueError, "重复来源行"):
            self.row()

    def test_name_variation_is_flagged_without_losing_amount(self):
        self.data["movements"][0]["item_name"] = "羊肉（新名称）"
        row = self.row()
        self.assertIn("同编码不同原料名", row["状态"])
        self.assertEqual(row["金额差额"], "120.00")

    def test_unit_conflict_withholds_only_that_item(self):
        item = self.data["snapshots"][0]
        self.data["snapshots"].append(dict(item, item_code="002", source="open#4"))
        self.data["movements"][0]["unit"] = "g"
        first, second = [dict(zip(FIELDS, row)) for row in calculate(self.data)]
        self.assertEqual(first["金额差额"], "")
        self.assertIn("物料单位冲突", first["状态"])
        self.assertEqual(second["期初量"], "20")


if __name__ == "__main__":
    unittest.main()
