from datetime import date
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from prepare_sales import COMBO, DISHES, match_card, prepare, read_original


def card(name, sku, spec):
    return {
        "cost_card_id": sku, "sku_id": sku, "dish_name": name, "specification_name": spec,
        "store_name": "样本店", "source_namespace": "meituan", "has_cost_card": True,
        "source_dish_deleted": False,
    }


class PrepareSalesTest(unittest.TestCase):
    def workbook(self, directory, title, summary, rows):
        book = Workbook()
        book.active.title = title
        for row in ([title], [summary], *rows):
            book.active.append(row)
        path = directory / f"{title}.xlsx"
        book.save(path)
        return path

    def test_separate_sources_share_the_recipe_without_adding_bundle_sales(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            dishes = self.workbook(
                directory, DISHES, "日期【2026/01/03-2026/01/03】；门店【样本店】；订单分类【全部】；订单来源【全部】",
                [
                    ["门店", "营业日", "菜品名称", "关联菜品名称", "菜品销售方式名称", "菜品销售数量"],
                    ["样本店", "20260103", "招牌羊肉", "羊肉", "单品", 3],
                    ["样本店", "20260103", "羊锅", "", "单品", 5],
                    ["样本店", "20260103", "羊肉套餐", "", "套餐", 9],
                ],
            )
            combo = self.workbook(
                directory, COMBO,
                "统计方式：【套餐明细】；营业日期：【2026/01/03 至 2026/01/03】；门店：【样本店】；"
                "按门店统计【是】；同名菜品合并统计【否】；显示菜品规格【是】；菜品分类：【全部】；"
                "菜品名称：【全部】；订单分类：【全部】；菜品下单来源：【全部】",
                [
                    ["门店", "套餐", "单品名称", "规格", "销售数量"],
                    ["样本店", "羊肉套餐", "羊肉", "标准", 2],
                    ["样本店", "羊肉套餐", "羊锅", "大份", 1],
                ],
            )
            cards = [card("羊肉", "a", "标准"), card("羊锅", "b", "小份"), card("羊锅", "c", "大份")]
            rows = prepare(dishes, combo, cards, "样本店", date(2026, 1, 3))
            self.assertEqual(len(rows), 4)
            self.assertEqual([(r["channel"], r["quantity"]) for r in rows if r["dish"] == "a"],
                             [("单品", "3"), ("套餐子菜", "2")])
            self.assertEqual(rows[1]["candidate_specifications"], "大份、小份")
            self.assertIn("存在多个成本卡候选", rows[1]["excluded_reason"])
            self.assertEqual(rows[3]["dish"], "c")
            cards[0].update(enterprise_name="企业甲", revision="2")
            with self.assertRaisesRegex(ValueError, "不同企业"):
                prepare(dishes, combo, cards, "样本店", date(2026, 1, 3))
            for entry in cards:
                entry["enterprise_name"] = "企业甲"
            rows = prepare(dishes, combo, cards, "样本店", date(2026, 1, 3))
            self.assertEqual([r["dish"] for r in rows if r.get("cost_card_id") == "a"], ["a@2", "a@2"])

    def test_witnessed_sku_or_exact_spec_resolves_only_an_exact_candidate(self):
        cards = {"羊锅": [card("羊锅", "b", "小份"), card("羊锅", "c", "大份")]}
        self.assertEqual(match_card(("羊锅",), "b", "", cards)[0], "b")
        self.assertEqual(match_card(("羊锅",), "", "大份", cards)[0], "c")
        self.assertIsNone(match_card(("羊锅",), "b", "大份", cards)[0])
        cards["羊锅"][1]["source_dish_deleted"] = True
        self.assertEqual(match_card(("羊锅",), "", "", cards)[0], "b")
        self.assertIsNone(match_card(("羊锅",), "c", "", cards)[0])

    def test_rejects_incomplete_or_ambiguous_originals(self):
        summary = "日期【2026/01/03-2026/01/03】；门店【样本店】；订单分类【全部】；订单来源【全部】"
        header = ["门店", "营业日", "菜品名称", "菜品销售方式名称", "菜品销售数量"]
        sale = ["样本店", "20260103", "羊锅", "单品", 1]
        with TemporaryDirectory() as tmp:
            for filters, rows in [
                (summary, [header]),
                (summary + "；门店【其他店】", [header, sale]),
                (summary, [header + ["SKU", "SKU"], sale + ["a", "b"]]),
            ]:
                with self.subTest(filters=filters, rows=rows), self.assertRaises(ValueError):
                    path = self.workbook(Path(tmp), DISHES, filters, rows)
                    list(read_original(path, DISHES, "样本店", date(2026, 1, 3)))


if __name__ == "__main__":
    unittest.main()
