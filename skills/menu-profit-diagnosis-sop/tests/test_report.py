import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_report.py"


def sample():
    prods = []
    for i, n in enumerate([9] * 4 + [7] * 4 + [5] * 4 + [4] * 4):
        prods.append(
            dict(
                id=str(i),
                label="主菜" + str(i),
                section="热菜",
                ingredient=None,
                qty=n,
                revenue=n,
                coveredRevenue=n,
                coveredQty=n,
                profit=n / 2,
                margin=0.5,
                price=1,
                abc="AA" if n == 9 else "BB" if n == 7 else "CC",
                orders=n,
                penetration=n / 20,
            )
        )
    prods[0]["label"] = "甲</script><script>bad()</script>"
    s = dict(
        rawRows=101,
        rows=100,
        revenue=100,
        coveredRevenue=100,
        coveredQty=100,
        units=100,
        skuCount=16,
        orders=20,
        people=40,
        orderIncome=100,
        perPerson=2.5,
        cost=50,
        profit=50,
        coverage=1,
        margin=0.5,
    )
    block = dict(
        name="热菜",
        skuCount=16,
        revenue=100,
        coveredRevenue=100,
        qty=100,
        coveredQty=100,
        margin=0.5,
        profit=50,
        orders=20,
        penetration=1,
        avgDishes=5,
    )
    bands = [dict(block, name="0–10 元")] + [
        dict(
            block,
            name=f"{i}–{i + 10} 元",
            skuCount=0,
            revenue=0,
            coveredRevenue=0,
            profit=0,
            margin=None,
            qty=0,
            coveredQty=0,
        )
        for i in range(10, 100, 10)
    ]
    return dict(
        version=1,
        enterprise="测试",
        store="样本店",
        start="2026-11-01",
        end="2026-11-30",
        days=30,
        mode="pos",
        scope="堂食单点",
        summary=s,
        products=prods,
        sections=[block],
        bands=bands,
        tables=[dict(name="1–2 人", orders=20, people=40, avgDishes=5, perPerson=2.5, products=prods, sections=[block])],
        abc={k: dict(a=1 / 12, b=1 / 16, n=16, super=[]) for k in ("revenue", "profit")},
        pairs=[dict(a="0", b="1", orders=4, rate=0.2, aToB=4 / 9, bToA=4 / 9)],
        warnings=[],
        exclusions=[dict(reason="外带", impact="堂食范围", rows=1, qty=1, income=3, label="菜")],
    )


class Diagnosis(unittest.TestCase):
    def render(self, f, fail=False):
        with tempfile.TemporaryDirectory() as folder:
            inputs = Path(folder) / "本地事实.json"
            out = Path(folder) / "诊断报告.html"
            import hashlib
            f = dict(f, source="pos", rulesVersion="menu-facts.v2", fingerprint="test-scope")
            file = inputs
            file.write_text(json.dumps(f), encoding="utf-8")
            scope = {k: f[k] for k in ("store", "enterprise", "start", "end", "source")}
            receipt = {k: f[k] for k in ("version", "source", "rulesVersion", "mode", "fingerprint")}
            receipt.update(scope=scope, files={file.name: hashlib.sha256(file.read_bytes()).hexdigest()})
            file.with_name("manifest.json").write_text(json.dumps(receipt), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, str(SCRIPT), "--facts", str(inputs), "--output", str(out)],
                cwd=folder,
                text=True,
                capture_output=True,
            )
            if fail:
                self.assertNotEqual(r.returncode, 0)
                self.assertFalse(out.exists())
                return
            self.assertEqual(r.returncode, 0, r.stderr)
            html = out.read_text(encoding="utf-8")
            self.assertEqual(html.count("<table"), 13)
            self.assertEqual(html.count("<svg"), 4)
            self.assertEqual(html.count("<section "), 9)
            self.assertNotIn("<script>bad()", html)
            self.assertNotIn("http://", html)
            return html

    def test_full(self):
        report = self.render(sample())
        self.assertIn("尾部 8 道，占参评道数 50.0%", report)
        self.assertIn("共现 4 桌，占全部有效桌数 20.0%", report)
        self.assertIn("前 10 道贡献营业额 74.0%", report)
        self.assertIn("2.5 元", report)
        main, footer = report.split('<footer id="quality">')
        self.assertIn("本期经营重点", main)
        self.assertNotIn("评级待核", main)
        self.assertIn("数据口径与排除范围", footer)
        self.assertNotIn("分母为", main)
        self.assertNotIn("无更多数据", main)
        self.assertNotIn("未覆盖", main)

    def test_partial_and_incompatible(self):
        f = sample()
        f["summary"].update(profit=None, cost=None, margin=None, coveredRevenue=0, coveredQty=0, coverage=0)
        for row in f["products"] + f["bands"] + f["sections"]:
            row.update(abc=None, profit=None, margin=None, coveredRevenue=0, coveredQty=0)
        f["abc"] = {}
        report = self.render(f)
        self.assertIn("本期未分档", report)
        self.assertIn("涉及未覆盖营业额 100.0 元", report)
        self.assertIn("成本未覆盖", report)
        f["version"] = 2
        self.render(f, True)

    def test_missing_band_slots_and_partial_profit_use_matched_scope(self):
        f = sample()
        f["bands"] = f["bands"][:1]
        f["summary"].update(
            profit=45.5, cost=45.5, margin=0.5, coveredRevenue=91, coveredQty=91, coverage=0.91, abcProfit=45.5
        )
        f["products"][0].update(coveredRevenue=0, coveredQty=0, margin=None, profit=None, abc=None)
        for b in f["bands"] + f["sections"]:
            b.update(coveredRevenue=91, coveredQty=91, profit=45.5)
        report = self.render(f)
        self.assertIn("90–100 元 · 0 道", report)
        self.assertIn("收入覆盖率 91.0%", report)
        self.assertIn("涉及未覆盖营业额 9.0 元", report)
        self.assertIn("贡献分母为 45.5 元", report)
        self.assertIn("可比价格带的销量占比与毛利额占比一致", report)
        f["products"].pop()
        self.render(f, True)
