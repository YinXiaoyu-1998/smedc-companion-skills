"""Synthetic aggregate fixtures. Run the same CLI as the installed skill."""
from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

CLI = Path(__file__).resolve().parents[1] / "scripts" / "analyze.py"
STORE, OTHER, HOT, COLD = [f"00000000-0000-4000-8000-00000000000{i}" for i in range(1, 5)]
DAY = "2026-12-22"


def row(day=DAY, sales=1080, orders=30, hours=6, **overrides):
    base = dict(storeId=STORE, day=day, departmentId=None, departmentName=None, bucket="day",
                unassigned=False, source="lecai", version="v1.a", coverage="complete",
                seconds=hours * 3600, people=3, plannedSeconds=21600, dueSeconds=None,
                locatedSeconds=hours * 3600, unassignedSeconds=0, unlocatedSeconds=0,
                unknownPeople=0, completePeople=3, unassignedSales=None, salesDifference=None,
                orderDifference=None, missingTimeOrders=0, sales=sales, orders=orders,
                salesPerHour=round(sales/hours, 2), ordersPerHour=round(orders/hours, 2),
                salesPerPerson=round(sales/3, 2), ordersPerPerson=round(orders/3, 2), warnings=[])
    return {**base, **overrides}


def block(rows, departments=False, grain="day", summary=None):
    dates = {r["day"] for r in rows}
    q = dict(enterpriseKey="demo", action="labor_efficiency", storeIds=[STORE],
             byDepartment=departments, grain=grain, startDate=min(dates), endDate=max(dates))
    data = summary or rows[0]
    totals = {k: data[k] for k in ("sales", "orders", "seconds", "people", "unknownPeople",
                                 "coverage", "salesPerHour", "ordersPerHour", "salesPerPerson",
                                 "ordersPerPerson")}
    totals.update(storeDays=len(dates), availableStoreDays=len(dates))
    response = dict(action=q["action"], rows=rows, totals=totals, nextCursor=None,
                    warnings=sorted({w for r in rows for w in r["warnings"]}))
    return {"pages": [{"request": q, "response": response}]}


class LaborTests(unittest.TestCase):
    def run_cli(self, current, baseline=None, error=False):
        bundle = dict(current=current)
        if baseline:
            bundle["baseline"] = baseline
        with TemporaryDirectory() as root:
            path = Path(root) / "data.json"
            path.write_text(json.dumps(bundle), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", str(CLI), str(path)],
                                    cwd=root, capture_output=True, text=True)
        if error:
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertNotIn("PRIVATE", result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["current"]

    def test_sales_change_and_private_envelope(self):
        current = block([row()])
        page = current["pages"][0]
        data = page["response"]
        data["rows"][0]["employeeName"] = "PRIVATE"
        page["response"] = {"result": {"content": [{"type": "text", "text": json.dumps(data)}],
                                       "isError": False}}
        output = self.run_cli(current, block([row("2026-12-15", 1200, 24)]))
        self.assertNotIn("PRIVATE", str(output))
        group = output["groups"][0]
        self.assertEqual(group["laborMinutesPerOrder"], 12)
        self.assertEqual(group["change"], dict(salesPerHourChange=-20, orderValueEffect=-63,
                         throughputEffect=43, hoursAtPriorThroughput=7.5, hoursVsPriorThroughput=-1.5))

    def test_multi_day_weighted_rates_and_missing_plan(self):
        records = [row(hours=2, sales=200, orders=8, plannedSeconds=0),
                   row("2026-12-23", 1800, 12, 8)]
        data = block(records, summary=row(hours=10, sales=2000, orders=20, people=6))
        g = self.run_cli(data)["groups"][0]
        self.assertEqual((g["salesPerHour"], g["ordersPerHour"], g["personDays"]), (200, 2, 6))
        self.assertIsNone(g["actualMinusPlanHours"])
        records[1]["source"] = "native"
        self.assertIn("mixed_sources", self.run_cli(data)["groups"][0]["excluded"])

    def test_paginated_shared_order_and_department_workload(self):
        current = block([row(departmentId=HOT, sales=780, hours=2),
                         row(departmentId=COLD, sales=300, hours=2)], True, summary=row())
        first = current["pages"][0]
        second = deepcopy(first)
        first["response"]["nextCursor"] = second["request"]["cursor"] = "500." + "a" * 64
        first["response"]["rows"].pop()
        second["response"]["rows"].pop(0)
        current["pages"].append(second)
        current["workload"] = [dict(storeId=STORE, departmentId=HOT, day=DAY, quantity=45, unit="份")]
        output = self.run_cli(current)
        self.assertEqual(output["serviceDayTotals"]["orders"], 30)
        self.assertEqual([g["orders"] for g in output["groups"]], [30, 30])
        self.assertEqual(output["groups"][0]["workload"]["perLaborHour"], 22.5)
        second["response"]["totals"]["sales"] = 999
        self.run_cli(current, error=True)
        current["pages"].pop()
        self.run_cli(current, error=True)

    def test_filtered_and_unassigned_are_separate(self):
        current = block([row(departmentId=HOT, sales=700, hours=2),
                         row(unassigned=True, sales=380, unassignedSales=380, hours=4)],
                        True, summary=row(sales=700, hours=2))
        current["pages"][0]["request"]["departmentIds"] = [HOT]
        data = self.run_cli(current)
        self.assertEqual(data["serviceDayTotals"]["sales"], 700)
        self.assertTrue(data["groups"][1]["unassigned"])
        self.assertNotIn("salesPerHour", data["groups"][1])

    def test_independent_service_demand_needs_verified_hours(self):
        record = row(departmentId=HOT, coverage="partial", sales=0, orders=0,
                     warnings=["unassigned_sales"], salesPerHour=None, ordersPerHour=None)
        current = block([record], True)
        task = dict(storeId=STORE, departmentId=HOT, day=DAY, quantity=42, unit="桌次")
        current["workload"] = [task]
        g = self.run_cli(current)["groups"][0]
        self.assertNotIn("salesPerHour", g)
        self.assertEqual(g["workload"]["perLaborHour"], 7)
        record.update(unknownPeople=1, warnings=["unknown_hours"])
        self.assertTrue(self.run_cli(current)["groups"][0]["workloadGap"])
        current["workload"].append(task)
        self.run_cli(current, error=True)

    def test_unavailable_zero_and_missing(self):
        for seconds in (0, None, 3600):
            item = row(coverage="partial" if seconds else "unavailable", seconds=seconds,
                       people=0 if seconds == 0 else None, unknownPeople=int(seconds != 0),
                       salesPerHour=None, ordersPerHour=None, bucket="11:00–12:00",
                       warnings=["zero_hours" if seconds == 0 else "unknown_hours"])
            g = self.run_cli(block([item], grain="hour"))["groups"][0]
            self.assertNotIn("hours", g)
            self.assertEqual(g["exceptions"][0]["seconds"], seconds)
            self.assertIsNone(g["exceptions"][0]["salesPerHour"])

    def test_missing_slot_not_zero_and_no_sum_of_bucket_people(self):
        rows = [row(bucket="午市"), row("2026-12-23", bucket="午市"),
                row("2026-12-23", bucket="晚市")]
        groups = self.run_cli(block(rows, grain="meal"))["groups"]
        self.assertNotIn("personDays", groups[0])
        self.assertIn("missing_days", groups[1]["excluded"])

    def test_reject_scope_errors_and_preserve_narrowed_visibility(self):
        current = block([row()])
        page = current["pages"][0]
        page["request"]["storeIds"].append(OTHER)
        self.assertNotIn(OTHER, str(self.run_cli(current)))
        changed = block([row("2026-12-15", storeId=OTHER)])
        changed["pages"][0]["request"]["storeIds"] = [OTHER]
        self.run_cli(current, changed, error=True)
        for invalid in ([row(), row()], [row(storeId=OTHER)], [row(seconds=False)],
                        [row(bucket="午市")], [row(departmentId=HOT)]):
            self.run_cli(block(invalid), error=True)
        page["response"] = {"isError": True, "error": "PRIVATE"}
        self.run_cli(current, error=True)

    def test_same_store_month_cost_and_no_double_count(self):
        current = block([row((date(2026, 2, 1) + timedelta(days=i)).isoformat()) for i in range(28)])
        item = dict(storeId=STORE, period="2026-02", currency="CNY", version="3",
                    accountingBasis="accrual", policyId="demo",
                    lines=[dict(code="labor_cost", amount="4200.00"),
                           dict(code="employee_wages", amount="3600.00"),
                           dict(code="operating_revenue", amount="21000.00")])
        current["finance"] = dict(enterpriseKey="demo", dataset="profit_statements",
                                  items=[item], nextCursor=None)
        cost = self.run_cli(current)["groups"][0]["cost"]
        self.assertEqual((cost["laborCostPct"], cost["costPerLaborHour"]), (20, 25))
        item["lines"].pop()
        self.assertNotIn("cost", self.run_cli(current)["groups"][0])
        item["period"] = "2026-03"
        self.run_cli(current, error=True)

    def test_partial_does_not_hide_all_rates(self):
        from decimal import Decimal
        rows = [row(sales=440, hours=4, coverage="partial", ordersPerHour=None,
                    warnings=["unverified_order"], missingTimeOrders=1),
                row("2026-12-23", sales=950, hours=6),
                row("2026-12-24", sales=170, seconds=0, salesPerHour=None, ordersPerHour=None,
                    warnings=["zero_hours"])]
        result = self.run_cli(block(rows))["groups"][0]
        self.assertEqual(Decimal(str(result["salesPerHour"])), Decimal("139"))
        self.assertEqual(result["metrics"]["salesPerHour"]["numerator"], 1390)
        self.assertEqual(result["metrics"]["salesPerHour"]["denominator"], 36000)
        self.assertEqual(result["metrics"]["ordersPerHour"]["days"], ["2026-12-23"])
        self.assertEqual(result["exceptions"][-1]["sales"], 170)

    def test_same_meal_with_clock_disagreement(self):
        from test_decisions import v2
        def meal(day, **patch):
            sample = v2([row(day, 600, 2, 2, bucket="午市", departmentId=HOT, **patch)], {}, grain="meal")
            return json.loads(json.dumps(sample, default=float))
        prior = meal("2026-12-15")
        complete = dict(state="complete", reasons=[], unlocated=0)
        now = meal(DAY, coverage="partial", warnings=["missing_order_time"],
                   metricCoverage=dict(sales=complete, orders=complete))
        result = self.run_cli(now, prior)
        group = result["groups"][0]
        self.assertEqual(float(group["salesPerHour"]), 300)
        self.assertEqual(float(group["ordersPerHour"]), 1)
        self.assertEqual(group["change"]["salesPerHourChange"], 0)
        for field in ("sales", "orders"):
            self.assertEqual(group["comparison"][field]["growth"], 0)
        now = meal(DAY, coverage="partial", warnings=["unverified_order"], ordersPerHour=None,
                   metricCoverage=dict(sales=complete, orders=dict(state="partial", reasons=["unverified_order"], unlocated=None)))
        group = self.run_cli(now, prior)["groups"][0]
        self.assertEqual(group["change"], {"salesPerHourChange":0})
        self.assertIsNone(group["comparison"]["orders"]["growth"])

    def test_no_growth_for_nonpositive_baseline_or_unmatched_clock(self):
        for old in (row("2026-12-15", 0), row("2026-12-15", source="native"), row("2026-12-14")):
            group = self.run_cli(block([row()]), block([old]))["groups"][0]
            self.assertIsNone(group["comparison"]["sales"]["growth"])
