"""Public CLI checks with temporary synthetic records. No credentials or network."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/smedc-site-selection"
BASE = dict(mode="higher", unit="month", quote=30000, rate=8, sales=400000, margin=55,
            fees=5000, labor=95000, overhead=60000, target=40000, days=30, ticket=50,
            extraDays=22, extraTicket=50, extraMargin=55, extraCapacity=15,
            usable=126, gross=180, lost=10000)
CASH = dict(months=36, free=2, step=5, prepay=3, outlay=400000, deposit=60000,
            ramp=[0, 55, 80], exit=-30000, budget=500000)


def sample():
    return dict(
        site="河西广场 · 东门铺位", enterprise="示例餐饮", address="示例路 12 号一层", date="2026-12-01",
        decision="negotiate", reason="降底租仍需支付 [[rent]] 元月租。若只靠工作日午市补差，每天要多接 [[more]] 单，超过出餐余量。",
        refs=[1, 2], actions=["同时谈低保底与扣点，按达标上限 [[cap]] 元复核。",
                             "工作日午市分段记录可见人流、进店与后厨峰值。",
                             "取得物业出具的排烟与配电条件书面说明。"],
        checks=[dict(status="unknown", item="专用排烟", note="门头照片不能证明烟道可用。", refs=[1])],
        findings=[dict(title="午市增量受出餐限制", observation="现有动线还需留出外卖取餐位置。",
                       refs=[1], impact="先核实午峰出餐能力，再决定是否增设第二个取餐口。")],
        challenge="若周末能够稳定承接家庭客群，增长未必依赖午市，应重新测算。",
        basis="按首年报价与可比店结构模拟，试算条件尚待核对。", basisRefs=[1, 2],
        params={**BASE, **CASH},
        cases=[dict(name="低需求", changes=dict(sales=320000), reason="假定午市增量没有兑现。", refs=[2]),
               dict(name="调整合同", changes=dict(quote=20000, rate=5), reason="底租与扣点共同下调。", refs=[2])],
        sources=[dict(kind="user", note="本次门头与报价"), dict(kind="assumption", note="试算用经营与合同假设")])


class SiteSelection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.source = self.directory / "选址 资料.json"
        self.out = self.directory / "报告.html"

    def cli(self, data, only=False, fail=False):
        self.source.write_text(json.dumps(data), encoding="utf-8")
        run = subprocess.run(["node", SKILL / "scripts/report.cjs", self.source, "--check" if only else self.out],
                             cwd=self.directory, capture_output=True, text=True)
        self.assertEqual(run.returncode != 0, fail, run.stderr)
        if not fail:
            return json.loads(run.stdout) if only else self.out.read_text(encoding="utf-8")

    def calc(self, **kw):
        return self.cli(dict(params={**BASE, **kw}), only=True)

    def test_contract_and_meal_constraints(self):
        result = self.calc()
        self.assertEqual([result[k] for k in ("be", "goal", "more", "cap", "profit", "rateCap", "increment")],
                         [345454.55, 425531.92, 24, 20000, 28000, 5, 18000])
        self.assertEqual(self.calc(quote=20000)["due"], 32000)
        self.assertEqual(self.calc(quote=20000, rate=5)["profit"], 40000)
        self.assertEqual(self.calc(mode="plus")["due"], 62000)
        self.assertEqual(self.calc(mode="share", quote=None)["due"], 32000)
        self.assertEqual(self.calc(sales=320000)["profit"], -14000)
        self.assertEqual(self.calc(margin=8)["be"], "无解")
        self.assertTrue(any("指定餐段" in w for w in result["warnings"]))

    def test_partial_and_area(self):
        p = dict(mode="fixed", unit="sqmDay", gross=180, usable=126, quote=5)
        r = self.cli(dict(params=p), True)
        self.assertIsNone(r["due"])
        self.assertEqual(r["usableRate"], 70)
        self.assertIsNone(r["be"])
        self.assertIsNone(r["flow"])
        r = self.cli(dict(params={**p, "area": 180}), True)
        self.assertEqual(r["due"], 27375)
        self.assertEqual(self.calc(mode="fixed", rate=0, unit="year", quote=360000)["due"], 30000)
        self.assertEqual(self.calc(labor=None)["fixedLimit"], 188000)
        self.assertEqual(self.calc(margin=None)["neededMargin"], 48)
        self.assertIsNone(self.calc(sales=None)["profit"])
        self.assertEqual(self.calc(sales=None)["beOrders"], 231)
        self.assertEqual(self.calc(sales=0)["profit"], -190000)
        for bad in (dict(usable=200), dict(rate=200), dict(days=0), dict(target="0"), dict(free=13, months=12)):
            self.cli(dict(params={**BASE, **bad}), True, fail=True)

    def test_channels_and_cash(self):
        d = dict(params={k: v for k, v in BASE.items() if k not in ("sales", "margin")},
                 channels=[dict(name="堂食", sales=300000, volumeCost=120000),
                           dict(name="外卖", sales=100000, volumeCost=60000)])
        self.assertEqual(self.cli(d, True)["profit"], 28000)
        d["params"]["sales"] = 400000
        self.cli(d, True, fail=True)
        r = self.calc(**CASH)["flow"]
        self.assertEqual(r["balances"][:4], [-460000, -620000, -659000, -733000])
        self.assertEqual(r["need"], 749000)
        self.assertEqual(r["rows"][2]["paid"], 90000)
        self.assertEqual(r["rows"][3]["paid"], 2000)
        self.assertEqual(r["rows"][-1]["recovery"], 30000)
        self.assertEqual(r["rows"][-1]["balance"], r["end"])
        flow = self.calc(**{**CASH, "months": 13, "free": 0, "prepay": 1, "sales": 300000})["flow"]
        self.assertEqual(flow["rows"][-1]["paid"], 31500)
        self.assertIsNone(flow["payback"])
        self.assertIsNone(self.calc(**{**CASH, "step": None})["flow"])

    def test_report_and_guards(self):
        d = sample()
        d["site"] = "</script><script>bad()</script>"
        d["photos"] = [dict(path=str(SKILL / "assets/smedc-seahorse.png"), caption="测试图", refs=[1])]
        html = self.cli(d)
        self.assertIn("32,000", html)
        self.assertIn("data:image/png;base64,", html)
        self.assertNotIn(str(SKILL), html)
        self.assertNotIn("<script>bad()", html)
        self.assertNotIn("[[", html)
        self.cli(d, fail=True)  # no overwrite
        self.out.unlink()
        self.cli({**d, "refs": [3]}, fail=True)
        self.cli({**d, "reason": "[[unknown]]"}, fail=True)
        self.cli({**d, "decision": "review"}, fail=True)
        d["checks"][0]["status"] = "blocked"
        self.cli(d, fail=True)
        self.assertIn("放弃当前方案", self.cli({**d, "decision": "stop"}))

    def test_review_needs_a_worse_case_and_verified_conditions(self):
        data = sample()
        data["params"].update(sales=500000, budget=1300000)
        data.update(reason="按现有租金可进入投资复核。", actions=["复核资金占用。"])
        data["checks"][0]["status"] = "clear"
        data["decision"] = "review"
        data["peers"] = "near.json"
        peer = dict(store="乙", daily=16000, days=10, meals={"午市": 6000})
        def write_peer(enterprise):
            (self.directory / data["peers"]).write_text(json.dumps(dict(
                start="2026-10-01", end="2026-10-10", enterprise=enterprise,
                peers=[dict(dict(orders=300, ticket=53.33, weekday=15000, weekend=17000, delivery=10), **peer)])))
        write_peer("其他")
        self.cli(data, fail=True)
        write_peer(data["enterprise"])
        self.cli({**data, "cases": data["cases"][1:]}, fail=True)
        html = self.cli(data).split("</main>")[0]
        self.assertIn("进入投资复核", html)
        self.assertIn("收入和扣点变动后的月结余", html)

    def test_sparse_report(self):
        d = sample()
        d.update(params=dict(mode="fixed", unit="month", quote=15500, usable=120, gross=160),
                 decision="hold", reason="先确认使用面积。", actions=["核对租赁条件。"], cases=[])
        html = self.cli(d).split("</main>")[0]
        self.assertIn("129.17", html)
        self.assertNotIn("累计净现金流 · 元", html)
        self.assertNotIn("NaN", html)

    def test_live_contract_shape_and_isolation(self):
        part = self.directory / "smedc-partition-extracts/extract-x"
        part.mkdir(parents=True)
        csv = part / "x.csv"
        csv.write_text("营业日期,门店名称,订单营业收入,正向订单量,外卖营业收入,餐段\n"
                       "2026-10-01,甲,100,2,10,午市\n2026-10-01,甲,200,3,20,晚市\n", encoding="utf8")
        spec = dict(fileName=csv.name, businessDate="2026-10-01", storeName="甲", rowCount="2",
                    byteSize=csv.stat().st_size, checksumSha256=hashlib.sha256(csv.read_bytes()).hexdigest())
        meta = dict(dataset="business", enterpriseName="示例餐饮", startDate=spec["businessDate"],
                    endDate=spec["businessDate"], partitionCount=1, totalRowCount="2", files=[spec])
        (part / "manifest.json").write_text(json.dumps(meta))
        response = dict(meta, files=[csv.name], localDirectory=str(part))
        self.source.write_text(json.dumps({"structuredContent": response}))
        registry = SKILL.parent / "smedc-business-analysis/tests/fixtures/registry_response.json"
        args = [sys.executable, SKILL / "scripts/peers.py", "--registry", registry, "--download", self.source,
                "--start", "2026-10-01", "--end", "2026-10-01", "--enterprise", meta["enterpriseName"],
                "--out", self.out]
        subprocess.run(args, check=True)
        result = json.loads(self.out.read_text())
        peer = result["peers"][0]
        self.assertEqual((peer["daily"], peer["delivery"], peer["ticket"], peer["weekend"]), (300, 10, 60, None))
        self.assertEqual(peer["meals"], {"午市": 100, "晚市": 200})
        self.out.unlink()
        for extra in (["--store", "乙"], ["--download", self.source], ["--enterprise", "其他"]):
            self.assertNotEqual(subprocess.run(args + extra, capture_output=True).returncode, 0)
        csv.write_text("tampered")
        self.assertNotEqual(subprocess.run(args, capture_output=True).returncode, 0)
        self.assertFalse(self.out.exists())
