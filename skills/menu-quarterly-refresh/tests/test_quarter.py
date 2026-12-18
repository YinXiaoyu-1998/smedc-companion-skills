import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_report.py"


def sample():
    rows = []
    for i, value in enumerate([9] * 4 + [7] * 4 + [5] * 4 + [4] * 4):
        rows.append(
            dict(
                id=str(i),
                label="样本菜" + str(i),
                section="热菜",
                qty=value,
                daily=value / 30,
                revenue=value,
                coveredRevenue=value,
                coveredQty=value,
                profit=value / 2,
                price=1,
                margin=0.5,
                penetration=value / 20,
                orders=value,
                abc="AA" if value == 9 else "BB" if value == 7 else "CC",
            )
        )
    summary = dict(
        orders=20,
        people=68,
        rows=100,
        rawRows=100,
        revenue=100,
        profit=50,
        margin=0.5,
        coveredRevenue=100,
        coveredQty=100,
        units=100,
        skuCount=16,
        coverage=1,
    )
    sec = dict(name="热菜", skuCount=16, qty=100, revenue=100, profit=50, margin=0.5)
    eight = dict(name="恰好 8 人", orders=2, sections=[dict(name="热菜", avgDishes=3.5)])
    return dict(
        version=1,
        enterprise="合成",
        store="甲店",
        start="2026-11-01",
        end="2026-11-30",
        scope="堂食单点",
        mode="pos",
        products=rows,
        sections=[sec],
        tables=[eight],
        summary=summary,
    )


def assumptions():
    return dict(
        testAssumptions=True,
        champion="15",
        protected=["14"],
        exits=["13"],
        newCount=1,
        quarter="2027Q1",
        launchDate="2027-01-22",
        priceCuts=[10, 20],
        threshold=0.6,
        growth=0.08,
        growthMetric="结构营业额",
        releases={"13": {"station": "冷菜", "minutes": 10, "operator": "提议", "kitchen": "试算"}},
        candidates=[
            dict(
                name="新规格</script><script>unsafe()</script>",
                section="热菜",
                source="改版",
                cost=12,
                price=35,
                valuePrice=35,
                minutes=7,
                station="热菜",
                forecastQty=80,
                minimumOrder=45,
                season="一月",
                seasonEnd="到期复核",
                lock="待采购",
                substitute="待核",
                market=[dict(shop="店" + str(i), date="2026-12-18", channel="堂食", price=28 + i) for i in range(3)],
                tasting=[[4, 4, 4, 4, 4]] * 5,
            )
        ],
    )


class Quarterly(unittest.TestCase):
    def render(self, f, a=None, fail=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "单店事实.json"
            path.write_text(json.dumps(f), encoding="utf-8")
            out = root / "季度调改.html"
            args = [sys.executable, str(SCRIPT), "--facts", str(path), "--output", str(out)]
            if a is not None:
                answer = root / "本次回答.json"
                answer.write_text(json.dumps(a), encoding="utf-8")
                args.extend(["--answers", str(answer)])
            proc = subprocess.run(args, text=True, cwd=directory, capture_output=True)
            if fail:
                self.assertNotEqual(proc.returncode, 0)
                self.assertFalse(out.exists())
                return
            self.assertEqual(proc.returncode, 0, proc.stderr)
            doc = out.read_text(encoding="utf-8")
            pages = re.findall(r"<section .*?</section>", doc, re.S)
            self.assertEqual([page.count("<table") for page in pages], [0, 0, 1, 2, 2, 2, 2, 2, 3, 2, 5, 3, 1, 4, 3])
            self.assertEqual([i for i, page in enumerate(pages, 1) if "<svg" in page], [6, 7, 8, 14])
            self.assertEqual(doc.count("<h3"), 40)
            self.assertEqual(doc.count("<h4"), 16)
            self.assertIn('contenteditable="plaintext-only"', doc)
            self.assertNotIn(" checked", doc)
            self.assertNotIn("<script>unsafe()", doc)
            return doc

    def test_missing_inputs_are_actionable_without_fabricated_bands(self):
        f = sample()
        f["tables"] = []
        text = self.render(f)
        for marker in (
            "计划季度待确认",
            "一进一出的数量尚未确认",
            "本店自然价格带待确认",
            "恰好八人桌的板块证据不足",
            "没有计划季度实测值",
            "其中 CC 8 道",
        ):
            self.assertIn(marker, text)
        f["summary"].update(profit=None, margin=None, coverage=0, coveredRevenue=0, coveredQty=0)
        for r in f["products"]:
            r.update(profit=None, margin=None, abc=None, coveredRevenue=0, coveredQty=0)
        self.assertIn("没有可用双维 ABC", self.render(f))

    def test_explicit_simulation_respects_protection_threshold_and_same_station(self):
        doc = self.render(sample(), assumptions())
        for marker in (
            "测试假设",
            "模拟候选",
            "108.0 元",
            "三锚冲突",
            "同档口释放工时不足",
            "30.0 元",
            "超过预测量一半",
            "2027-01-22",
            "2027-02-19",
            "有 14 道满足",
            "缺同档口记录",
            "差 2 道",
            "均分 4.0",
        ):
            self.assertIn(marker, doc)
        pool = doc.split('id="p6"')[1].split("</section>")[0]
        self.assertNotIn("样本菜14", pool)
        self.assertNotIn("样本菜15", pool)
        handoff = doc.split('id="p9"')[1].split("</section>")[0]
        self.assertNotIn("新规格", handoff)
        self.assertIn("席位不守恒", self.render(sample(), {**assumptions(), "newCount": 2}))

    def test_cross_store_or_invalid_controls_rejected(self):
        for change in [
            dict(store="乙店"),
            dict(exits=["15"]),
            dict(exits=["14"]),
            dict(threshold=1),
            dict(priceCuts=[20, 10]),
            dict(quarter="2027Q2"),
        ]:
            with self.subTest(change=change):
                self.render(sample(), {**assumptions(), **change}, fail=True)
        self.render({**sample(), "version": 2}, fail=True)

    def test_same_station_peak_and_quantity_constraints_are_independent(self):
        a = assumptions()
        a["releases"]["13"]["station"] = "热菜"
        a["stationLimits"] = {"热菜": dict(count=10, maxCount=10, peakMinutes=10, projectedMinutes=12, growthLimit=0.15)}
        output = self.render(sample(), a)
        self.assertIn("高峰时长增幅 20.0%", output)
        self.assertIn("超过承载范围", output)
        self.assertNotIn("同档口释放工时不足", output)
        a["candidates"][0]["price"] = 20
        self.assertIn("低于成本锚", self.render(sample(), a))
