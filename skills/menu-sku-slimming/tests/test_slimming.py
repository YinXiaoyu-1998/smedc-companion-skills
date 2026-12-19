"""Independent numeric examples. No installed code or private datasets."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from slimming import diagnose  # noqa: E402


def sample():
    rows = []
    for index, qty in enumerate([120, 90, 30, 24, 6, 60, 0, 15, 105]):
        rate = 0.70 if index == 0 else 0.55 if index == 2 else 0.45
        sales = qty * 10
        rows.append(
            dict(
                id=str(index),
                label="各规格" + str(index),
                section="招牌必点" if index == 8 else "热菜",
                ingredient="菌菇",
                flavor="咸鲜",
                function="配菜",
                unit="份",
                price=10,
                cost=round((1 - rate) * 10, 2),
                revenue=sales,
                coveredRevenue=sales,
                qty=qty,
                coveredQty=qty,
                daily=qty / 30,
                margin=rate if qty else None,
                profit=round(sales * rate, 2),
                abc="AA" if index == 0 else "CC",
                saleState="有销售" if qty else "全期在售",
            )
        )
    return dict(
        version=1,
        enterprise="合成餐饮",
        store="门店",
        mode="observed",
        start="2026-11-01",
        end="2026-11-30",
        days=30,
        products=rows,
        tables=[dict(name="恰好 8 人", orders=10, sections=[{"name": "热菜", "avgDishes": 0.9}])],
        summary=dict(
            coverage=1,
            margin=0.52,
            orders=500,
            units=450,
            rawRows=500,
            rows=500,
            coveredRevenue=4500,
            revenue=4500,
        ),
    )


def execute(facts, answers):
    with tempfile.TemporaryDirectory(prefix="菜单 诊断 ") as tmp:
        folder = Path(tmp)
        isolated = folder / "独立安装"
        for src in ("scripts", "assets"):
            shutil.copytree(SKILL / src, isolated / src)
        import hashlib
        facts = dict(facts, source="pos", rulesVersion="menu-facts.v2", fingerprint="test-scope")
        file = folder / "facts.json"
        file.write_text(json.dumps(facts), encoding="utf-8")
        scope = {k: facts[k] for k in ("store", "enterprise", "start", "end", "source")}
        receipt = {k: facts[k] for k in ("version", "source", "rulesVersion", "mode", "fingerprint")}
        receipt.update(scope=scope, files={file.name: hashlib.sha256(file.read_bytes()).hexdigest()})
        file.with_name("manifest.json").write_text(json.dumps(receipt), encoding="utf-8")
        if answers is not None:
            answers = {**scope, "fingerprint": facts["fingerprint"], **answers}
        (folder / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
        args = [
            sys.executable,
            str(isolated / "scripts/build_report.py"),
            "--facts",
            "facts.json",
            "--answers",
            "answers.json",
            "--output",
            "精简.html",
        ]
        result = subprocess.run(
            args, cwd=folder, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": ""}
        )
        file = folder / "精简.html"
        return result, file.read_text(encoding="utf-8") if file.exists() else ""


class SlimmingTests(unittest.TestCase):
    def test_meal_evidence_is_order_independent_and_protection_covers_both_sizes(self):
        f = sample()
        f["products"][0]["recognitionId"] = f["products"][2]["recognitionId"] = "same"
        f["sectionSamples"] = [
            dict(name="热菜", segment="早餐", status="unknown", demandOrders=1),
            dict(name="热菜", segment="晚餐", status="confirmed", demandOrders=12, average=1, recommendation=5),
        ]
        for _ in range(2):
            result = diagnose(f, {"protected": ["0"]})
            self.assertIsNone(result["minimum"])
            self.assertIn("2", result["protected"])
            f["sectionSamples"].reverse()

    def test_missing_section_opportunity_and_weighted_units(self):
        f = sample()
        f["sectionSamples"]=[dict(name="热菜",status="unknown",eightOrders=0,average=None,recommendation=None)]
        f["products"][4].update(unit="斤")
        result=diagnose(f, {"protected":[]})
        self.assertIsNone(result["minimum"])
        self.assertFalse(result["exits"])
        self.assertEqual(result["rows"][4]["frequency"],"按原单位跟踪")
        f["sectionSamples"][0].update(status="unstable",recommendation=2,average=.3)
        self.assertIsNone(diagnose(f, {})["minimum"])

    def test_floor_ceiling_frequency_and_protected_successor(self):
        r = diagnose(sample(), {"protected": ["3", "5"], "observe": ["7"], "threshold": 0.6})
        self.assertEqual(r["minimum"], 6)
        self.assertEqual(r["plates"][0]["delta"], 3)
        self.assertEqual(r["frequency"]["零星在售"], 3)
        self.assertEqual(r["frequency"]["在册零销量"], 1)
        self.assertEqual(r["frequency"]["日销 1 至 2 份"], 2)
        self.assertEqual(r["rows"][2]["level"], "低毛利")
        self.assertEqual(set(r["exits"]), {"2", "4"})
        self.assertEqual(r["exits"]["4"]["successor"]["id"], "0")
        self.assertEqual(r["before"]["revenue"] - r["adjusted"]["revenue"], Decimal(360))
        self.assertIsNone(r["before"]["coreSales"])
        self.assertEqual(r["adjusted"]["n"], 7)
        self.assertEqual(r["plates"][1]["state"], "招牌不压缩")
        self.assertEqual(r["rows"][1]["level"], "极低毛利")

    def test_protection_is_explicit_and_model_does_not_borrow_other_counts(self):
        f = sample()
        self.assertFalse(diagnose(f, {})["exits"])
        f["tables"][0]["name"] = "7 人以上"
        result = diagnose(f, {"protected": []})
        self.assertIsNone(result["minimum"])
        self.assertFalse(result["exits"])
        f["tables"][0]["name"] = "恰好 8 人"
        f["tables"][0]["sections"][0]["avgDishes"] = 0
        self.assertEqual(diagnose(f, {"protected": []})["minimum"], 1)

    def test_unconfirmed_evidence_and_price_boundaries(self):
        f = sample()
        for row in f["products"]:
            row.pop("flavor")
        f["products"][2]["price"] = 10.01
        f["products"][4]["coveredQty"] = 2
        f["products"][6]["saleState"] = "仅套餐"
        r = diagnose(f, {"protected": []})
        self.assertEqual(r["groups"], {})
        self.assertEqual(r["rows"][2]["band"], 2)
        self.assertEqual(r["rows"][0]["band"], 1)
        self.assertIsNone(r["rows"][4]["abc"])
        self.assertNotIn("4", r["exits"])
        self.assertEqual(r["frequency"]["在册零销量"], 0)

    def test_full_report_safe_and_denied_cases(self):
        f = sample()
        f["products"][0]["label"] = "=相同主料" * 20 + "<script>danger()</script>"
        proc, html = execute(
            f, {"protected": ["3", "5"], "observe": ["7"], "threshold": 0.60, "testAssumptions": True}
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(html.count('<section id="p'), 11)
        self.assertIn("测试假设", html)
        self.assertNotIn("<script>danger()", html)
        self.assertIn("&lt;script&gt;", html)
        for phrase in (
            "360.00",
            "承接菜",
            "调整前",
            "调整后",
            "月度经营看板",
            "在册零销量",
            "日销不足 1 份",
            "数据口径与排除范围",
        ):
            self.assertIn(phrase, html)
        proc, html = execute(f, {})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("未提供保护名单", html)
        self.assertNotIn("调整后数字</td>", html)
        for answers in (
            {"threshold": 1},
            {"protected": ["4"], "observe": ["4"]},
            {"protected": ["missing"]},
            {"store": "另一店"},
        ):
            with self.subTest(answers=answers):
                proc, html = execute(f, answers)
                self.assertNotEqual(proc.returncode, 0)
                self.assertFalse(html)

    def test_unavailable_orders_and_empty_products_are_not_zero_sales(self):
        f = sample()
        f["tables"][0]["orders"] = None
        proc, html = execute(f, {})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("缺少完整八人桌依据", html)
        f["products"] = []
        proc, html = execute(f, {})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("未取得可分析的规格", html)
        self.assertNotIn("拟退出 0 道", html)

    def test_missing_successor_and_wrong_function_never_trigger_exit(self):
        f = sample()
        for i, p in enumerate(f["products"]):
            p["function"] = str(i)
        result = diagnose(f, {"threshold": 0.6, "protected": []})
        self.assertFalse(result["exits"])
        self.assertIn("缺少销量更高", result["review"]["4"])
