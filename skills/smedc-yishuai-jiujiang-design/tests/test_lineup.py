"""Hand-computed scopes only. Run under unittest discovery from either root."""

from __future__ import annotations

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
from lineup import plan  # noqa: E402


def sample():
    records = []
    baskets = [[] for _ in range(20)]
    for n in range(12):
        orders = 18 - n
        price = (n + 1) * 10
        margin = 0.8 if n == 0 else 0.7
        qty = orders * 2
        revenue = qty * price
        for i in range(orders):
            baskets[i].append(str(n))
        records.append(
            dict(
                id=str(n),
                name="菜品" + str(n),
                label="菜品" + str(n),
                price=price,
                qty=qty,
                revenue=revenue,
                profit=round(revenue * margin, 2),
                coveredQty=qty,
                coveredRevenue=revenue,
                section="热菜",
                orders=orders,
                margin=margin,
                ingredient=["禽", "猪", "牛", "鱼", "素", "羊"][n % 6],
                daily=qty / 30,
            )
        )
    totals = dict(orders=20, people=40, skuCount=12, rawRows=210, rows=210, coverage=1)
    for key in ("qty", "revenue", "profit", "coveredRevenue"):
        totals[key] = sum(p[key] for p in records)
    totals.update(units=totals["qty"], margin=totals["profit"] / totals["revenue"])
    return dict(
        version=1,
        store="合成店",
        enterprise="合成企业",
        start="2026-11-01",
        end="2026-11-30",
        days=30,
        summary=totals,
        mode="pos",
        products=records,
        baskets=baskets,
        tables=[
            dict(
                name="1–2 人",
                orders=20,
                people=40,
                avgDishes=7.5,
                products=[{k: r[k] for k in ("id", "orders", "qty")} for r in records],
            )
        ],
    )


def command(facts, answers):
    with tempfile.TemporaryDirectory(prefix="方案 含 空格") as root:
        folder = Path(root)
        scripts = folder / "独立安装" / "scripts"
        shutil.copytree(SKILL / "scripts", scripts)
        shutil.copytree(SKILL / "assets", scripts.parent / "assets")
        args = [
            sys.executable,
            str(scripts / "build_report.py"),
            "--facts",
            "facts.json",
            "--output",
            "一帅九将.html",
        ]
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
        if answers is not None:
            (folder / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
            args += ["--answers", "answers.json"]
        result = subprocess.run(
            args, cwd=folder, env={**os.environ, "PYTHONPATH": ""}, capture_output=True, text=True
        )
        file = folder / "一帅九将.html"
        return result, file.read_text(encoding="utf-8") if file.exists() else ""


class LineupTests(unittest.TestCase):
    def test_hero_pick_is_distinct_from_incumbent_and_pool_leader(self):
        f = sample()
        f["products"][9].update(profit=None, coveredQty=0, coveredRevenue=0)
        a = dict(champion="5", generals=["1"], threshold=.6, heroPick="9", growth=0.05)
        chosen = plan(f, a)
        self.assertEqual(chosen["current"][0]["id"], "5")
        self.assertEqual(chosen["best"]["team"][0]["id"], "9")
        self.assertIsNone(chosen["best"]["margin"])
        self.assertTrue(any(x["product"]["id"] == "9" for x in chosen["targets"]))
        self.assertEqual(plan(f, {"champion":"5","threshold":.6})["best"]["team"][0]["id"], "0")
        with self.assertRaises(ValueError):
            plan(f, {**a,"heroPick":"old"})
        self.assertIsNone(plan(f, {"threshold":.95})["best"])
        self.assertEqual(plan(f, {"heroPick":"9"})["best"]["team"][0]["id"],"9")
        proc,html=command(f,a)
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertIn("指定帅", html)

    def test_hero_shortlist_and_automatic_fallback(self):
        f = sample()
        f["products"][2]["profit"]=f["products"][2]["revenue"]*.9
        f["products"][5]["profit"]=f["products"][5]["revenue"]*.93
        f["products"][4]["profit"]=f["products"][4]["revenue"]*.97
        self.assertEqual(plan(f, {"threshold":.6})["best"]["team"][0]["id"], "2")
        f["products"][6]["profit"]=f["products"][6]["revenue"]*.96
        self.assertEqual(plan(f, {"threshold":.6})["best"]["team"][0]["id"], "0")
        shortlist=plan(f, {"heroPick":"7","heroCandidates":["8","9"],"threshold":.6})
        self.assertEqual([o["team"][0]["id"] for o in shortlist["options"]], ["7","8","9"])

    def test_explicit_no_hero_and_zero_growth_are_not_missing(self):
        facts = sample()
        answers = {"champion": None, "threshold": 0.6, "growth": 0, "generalSlots": 11}
        result = plan(facts, answers)
        self.assertIsNone(result["actual"])
        self.assertEqual(result["best"]["team"][0]["id"], "0")
        self.assertEqual(len(result["options"]), 3)
        self.assertEqual(result["best"]["quadrants"], [17, 0, 1, 2])
        self.assertEqual(result["best"]["link"], Decimal(".85"))
        self.assertEqual([p["share"] for p in result["forecast"]], [1, 1, 1])
        self.assertEqual(result["tables"][0]["avg"], Decimal(facts["summary"]["revenue"]) / 20)
        self.assertEqual(result["tables"][0]["qty"], 15)
        self.assertFalse(result["hasEight"])

    def test_order_union_across_explicit_group_and_two_independent_thresholds(self):
        f = sample()
        f["products"][3].update(profit=None, coveredQty=0, coveredRevenue=0)
        f["products"][4].update(profit=840)
        # 14 checks * 2 * 50 = 1,400. At 60% it fails the strict test.
        r = plan(
            f, {"threshold": 0.6, "champion": "0", "generals": ["2"], "groups": {"组合菜": ["0", "1"]}}
        )
        self.assertEqual(r["menu"]["0"]["orders"], 18)
        self.assertEqual(r["menu"]["0"]["qty"], 70)
        self.assertEqual(r["actual"]["quadrants"], [16, 0, 2, 2])
        self.assertEqual(r["menu"]["4"]["score"], 1)
        self.assertIsNone(r["menu"]["3"]["score"])
        self.assertNotIn("3", [row["id"] for row in r["best"]["team"]])
        self.assertEqual(r["forecast"], [])
        with self.assertRaises(ValueError):
            plan(f, {"groups": {"冲突": ["0", "1"]}, "champion": "0", "generals": ["1"]})

    def test_missing_orders_and_missing_answers_prevent_silent_forecast(self):
        f = sample()
        f["baskets"] = None
        r = plan(f, {"champion": "0", "generals": ["1"], "threshold": 0.62})
        self.assertIsNone(r["best"]["link"])
        self.assertFalse(r["forecast"])
        result, html = command(f, None)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("现任帅或明确没有帅", html)
        self.assertIn("下月增幅或明确持平", html.split("<footer")[1])
        self.assertNotIn("未来一月", html)

    def test_complete_report_has_real_lead_and_safe_scorecards(self):
        f = sample()
        f["products"][0]["label"] = "长菜名" * 32 + "</script><img src=x>"
        result, html = command(
            f, {"champion": None, "threshold": 0.6, "growth": 0.05, "testAssumptions": True}
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(html.count('<section id="p'), 9)
        self.assertEqual(html.count('type="checkbox"'), 27)
        self.assertNotIn("<img src=x>", html)
        self.assertIn("&lt;/script&gt;", html)
        self.assertIn("测试假设", html)
        self.assertIn("85.0%", html)
        for text in (
            "选择理由（企业视角）",
            "未来一周",
            "未来一月",
            "未来一季",
            "数据口径与排除范围",
            "恰好八人桌样本",
        ):
            self.assertIn(text, html)
        self.assertNotIn("baskets", html)

    def test_reject_invalid_config_and_untrusted_scope(self):
        for answers in (
            {"threshold": 60},
            {"threshold": 0},
            {"generalSlots": -1},
            {"growth": -2},
            {"store": "另一家店"},
            {"selling": {"0": {"type": "工艺", "source": "门店", "line": "毛利率高"}}},
        ):
            with self.subTest(answers=answers):
                result, html = command(sample(), answers)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(html)
        result, html = command({**sample(), "version": 2}, {})
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(html)

    def test_no_backfilling_missing_days_and_exact_ten_percent_fails(self):
        f = sample()
        p = f["products"][11]
        for row in f["baskets"][2:]:
            if p["id"] in row:
                row.remove(p["id"])
        p["orders"] = 2
        p["daily"] = None
        r = plan(f, {"growth": 0.1, "threshold": 0.6, "champion": "11", "heroPick":"11"})
        self.assertEqual(r["current"][0]["click"], Decimal("0.10"))
        self.assertEqual(r["current"][0]["score"], 1)
        self.assertFalse(r["forecast"])
        excluded = {**f, "products": [], "baskets": [[] for _ in range(20)], "tables": []}
        out, html = command(excluded, {})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("先围绕高点击产品", html)

    def test_target_sales_keep_fractional_quantities_and_only_cap_at_one(self):
        f = sample()
        r = plan(f, {"growth": 0.05, "threshold": 0.6, "generalSlots": 11})
        self.assertEqual(r["forecast"][2]["share"], 1)
        self.assertEqual(
            r["forecast"][2]["day"], Decimal(f["summary"]["revenue"]) / 30 * Decimal("1.05") ** 3
        )
        self.assertEqual(len(r["targets"]), 12)
        self.assertLess(
            abs(sum(t["day_sales"] for t in r["targets"]) - r["forecast"][1]["core"]), Decimal("1e-15")
        )
