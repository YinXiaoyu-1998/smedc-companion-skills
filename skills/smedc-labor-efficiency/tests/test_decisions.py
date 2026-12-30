from copy import deepcopy
from pathlib import Path
import sys
import json
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from test_analysis import row, block, HOT
from decisions import apply_decisions
from workforce import decode, digest, read_contributions

BATCH = digest("synthetic")


def v2(rows, details, visible=False, grain="day"):
    data = block(rows, True, grain)
    page = data["pages"][0]
    page["request"]["version"] = 2
    page["response"].update(version=2, resultRef=BATCH)
    data["contributions"] = []
    for index, r in enumerate(rows):
        ref = r["metricRef"] = digest(["synthetic", index])
        if f"group-{index}" not in details:
            continue
        q = {k: v for k, v in page["request"].items() if k != "version"}
        q.update(action="labor_contributions", resultRef=BATCH, metricRef=ref)
        total = {k: r[k] for k in ("sales", "orders", "seconds")}
        response = dict(action=q["action"], resultRef=BATCH, metricRef=ref, hoursVisible=visible,
                        total=total, subtotal={**total, "seconds": r["seconds"] if visible else None},
                        rows=details[f"group-{index}"], nextCursor=None)
        data["contributions"].append(dict(request=q, response=response))
    return decode(json.dumps(data))


def sale(ref, amount, order, dept=HOT, spec="标准", qty="1"):
    return dict(reference=ref, kind="sale", amount=str(amount), code="001", item="餐品", unit="份",
                channel="dine", spec=spec, orderCounted=True, orderRef=order, quantity=qty,
                departmentId=dept, status="assigned" if dept else "unresolved")


def example(spec="标准"):
    data = v2([row(departmentId=HOT, sales=40, orders=1, hours=2),
               row(unassigned=True, sales=40, orders=1, hours=1)],
              {"group-0": [sale("a", 40, "o1")], "group-1": [sale("b", 40, "o1", None, spec)]})
    a,b = data["pages"][0]["response"]["rows"]
    d = dict(resultRef=BATCH, reference="b", metricRef=b["metricRef"], targetRef=a["metricRef"],
             basis=["a"], reason="核对同店菜单及工位", counterexample="检查并售规格", match="sku")
    return data, d


class DecisionTests(unittest.TestCase):
    def test_duplicate_decision_rejected(self):
        data, d = example()
        with self.assertRaises(ValueError):
            apply_decisions(data, [d, d])
        result = apply_decisions(data, [d])
        self.assertEqual(result, apply_decisions(data, [d]))
        self.assertEqual(result["groups"][0]["after"], dict(sales=80, orders=1, salesPerHour=40, ordersPerHour=0.5))
        self.assertEqual(result["groups"][0]["deltaSales"], 40)
        self.assertEqual(result["pending"], [])

    def test_same_alias_different_size(self):
        data, d = example("大份")
        with self.assertRaises(ValueError):
            apply_decisions(data, [d])
        d["match"] = "department"
        result = apply_decisions(data, [d])
        self.assertEqual(result["groups"][0]["decisions"][0]["match"], "department")
        self.assertNotIn("cost", str(result))

    def test_stale_unverified_or_excluded(self):
        data, d = example()
        for patch in [dict(resultRef="stale"), dict(basis=["unknown"]), dict(targetRef="other"),
                      dict(reference="a"), dict(reason=""), dict(metricRef="group-0")]:
            with self.assertRaises(ValueError):
                apply_decisions(data, [{**d, **patch}])
        for status in ("conflict", "excluded", "pending", "assigned"):
            data["contributions"][1]["response"]["rows"][0]["status"] = status
            with self.assertRaises(ValueError):
                apply_decisions(data, [d])

    def test_reject_changed_page_or_scope(self):
        data, d = example()
        for patch in [dict(resultRef="stale"), dict(nextCursor="missing"), dict(hoursVisible=True),
                      dict(subtotal=dict(sales=0, seconds=None, orders=1)), dict(isError=True)]:
            bad = deepcopy(data)
            bad["contributions"][0]["response"].update(patch)
            with self.assertRaises(ValueError):
                read_contributions(bad)
        with self.assertRaises(ValueError):
            apply_decisions(dict(pages=data["pages"]), [d])

    def test_other_day_same_store_is_evidence_only(self):
        from test_analysis import DAY, OTHER, STORE
        rows = [row(day="2026-12-21", departmentId=HOT, sales=800, orders=1, hours=8),
                row(day=DAY, departmentId=HOT, sales=0, orders=0, hours=2),
                row(day=DAY, unassigned=True, sales=40, orders=1, hours=1)]
        data = v2(rows, {"group-0":[sale("prior",800,"old")],"group-1":[],
                         "group-2":[sale("today",40,"new",None)]})
        prior, target, source = data["pages"][0]["response"]["rows"]
        choice = dict(resultRef=BATCH, metricRef=source["metricRef"], reference="today",
                      targetRef=target["metricRef"], basis=["prior"], reason="同店档口未变",
                      counterexample="核对两个营业日的营业品类", match="department")
        result = apply_decisions(data, [choice])
        self.assertEqual(result["groups"][0]["after"], dict(sales=40, orders=1, salesPerHour=20, ordersPerHour=0.5))
        self.assertEqual(result["groups"][0]["decisions"][0]["evidence"][0]["day"], "2026-12-21")
        with self.assertRaises(ValueError):
            apply_decisions(data, [{**choice, "targetRef": prior["metricRef"]}])
        prior["storeId"] = OTHER
        for page in [*data["pages"], *data["contributions"]]:
            page["request"]["storeIds"] = [STORE, OTHER]
        data["pages"][0]["response"]["rows"].extend([
            dict(prior,storeId=STORE,metricRef="store-prior"), dict(target,storeId=OTHER,metricRef="other-today")])
        data["pages"][0]["response"]["totals"].update(storeDays=4)
        with self.assertRaisesRegex(ValueError, "同店"):
            apply_decisions(data, [choice])

    def test_refund_sign_is_not_applied_twice(self):
        data, d = example()
        data["pages"][0]["response"]["rows"][1].update(sales=-10,orders=0)
        response = data["contributions"][1]["response"]
        response["rows"][0].update(amount="-10", quantity="-1", orderCounted=False)
        response["total"].update(sales=-10, orders=0)
        response["subtotal"].update(sales=-10, orders=0)
        trial = apply_decisions(data, [d])["groups"][0]
        self.assertEqual(trial["deltaSales"], -10)
        self.assertEqual(trial["after"]["salesPerHour"], 15)
