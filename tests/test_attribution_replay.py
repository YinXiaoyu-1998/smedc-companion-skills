"""Offline round trip of an investigation, deliberately without a baseline in the input."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "smedc-labor-efficiency"
sys.path.insert(0, str(SKILL / "tests"))
from test_coverage import batch, supported, HOT, COLD, candidate


class AttributionReplay(unittest.TestCase):
    def run_skill(self, script, block):
        with TemporaryDirectory() as directory:
            src = Path(directory) / "query.json"
            src.write_text(json.dumps({"current": block}, default=float), encoding="utf-8")
            run = subprocess.run([sys.executable, "-B", str(SKILL / "scripts" / script), str(src)],
                                 text=True, capture_output=True, cwd=directory)
            self.assertEqual(run.returncode, 0, run.stderr)
            return json.loads(run.stdout)

    def test_freeze_portable_evidence_before_scoring(self):
        def delivered(ref, item="紫苏饼", code="a"):
            return supported(ref, proofs=[], channel="外卖甲", item=item, code=code)
        orders = [delivered("a"), delivered("b"), delivered("c", "双份紫苏饼", "b"),
                  delivered("d", "新品", "c"), delivered("e", "香椿叶", "d")]
        data = batch(orders, assigned=[supported("source", "assigned", departmentId=HOT,
                                                 status="assigned", proofs=[candidate()])])
        survey = self.run_skill("attribution.py", data)
        unresolved = [g for g in survey["groups"] if g["status"] == "unresolved"]
        self.assertEqual([g["rows"] for g in unresolved], [2, 1, 1, 1])
        data["decisions"] = []
        for g in unresolved:
            method = {"紫苏饼": "exact", "双份紫苏饼": "similar"}.get(g["item"], "kitchen")
            proof = next(p for p in g["options"] if p["method"] == method)
            data["decisions"].append(dict(resultRef=survey["resultRef"], groupId=g["groupId"],
                                          evidence=[dict(kind=proof["kind"], ref=proof["ref"])],
                                          departmentId=proof["departmentId"], match="department",
                                          reason="已核出品范围", counterexample="对照同店同日其他菜品与跨档出品"))
        frozen = self.run_skill("analyze.py", data)["current"]["local"]
        self.assertEqual(int(frozen["coverage"]["verified"]["sales"]), 108)
        self.assertEqual(frozen["trialGroups"][0]["after"]["orders"], 2)
        self.assertEqual(len(frozen["lines"]), 6)

    def test_specific_item_beats_kitchen_and_no_cross_platform_leak(self):
        lines = [supported("take", proofs=[], channel="外卖甲", code="b", item="红糖水"),
                 supported("other", proofs=[], channel="外卖乙", code="b", item="芋圆")]
        # A different item at the same stall has a stronger own menu reference.
        # Other delivery platforms' sales never establish this platform's kitchen.
        data = batch(lines + [supported("tea", proofs=[candidate(COLD, "红糖水")],
                                        item="红糖水", sourceDepartment="饮品档")],
                     assigned=[supported("source", "assigned", departmentId=HOT,
                                         status="assigned", channel="外卖乙", proofs=[])])
        survey = self.run_skill("attribution.py", data)
        group = next(g for g in survey["groups"] if g["channel"] == "外卖甲")
        self.assertTrue(any(p["departmentId"] == COLD for p in group["options"]))
        self.assertFalse(any(p["method"] == "kitchen" for p in group["options"]))
