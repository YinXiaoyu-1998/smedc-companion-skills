import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from decimal import Decimal
from assemble_query_bundle import assemble_bundle, dump_json_exact
from labor import make_plan, summaries
from weekly_dashboard import CONTENT


def render(directory, report_type="weekly", inspect=None, transform=None):
    bundle = json.loads((ROOT / "tests/fixtures" / f"{report_type}_bundle.json").read_text())
    report = bundle["report"]
    stores = [r["store_name"] for r in bundle["resultsByJobId"]["business_current_store_totals"]["rows"]]
    report["storeNames"] = stores
    uid = "11111111-1111-4111-8111-111111111111"
    context = {"enterprises": [{"enterpriseName": "示例", "enterpriseKey": "e",
                                "stores": [{"storeId": uid, "name": stores[0]}]}]}
    plan = make_plan(context, report, "示例")
    job = plan["requests"][0]
    query = job["input"]["request"]
    metrics = {"sales": 600, "orders": 3, "people": 3, "seconds": 21600, "coverage": "partial",
               "salesPerHour": 100, "ordersPerHour": 0.5, "salesPerPerson": 200, "ordersPerPerson": 1}
    row = {**metrics, "storeId": uid, "day": query["endDate"], "source": "lecai", "version": "v1",
           "departmentId": None, "departmentName": None, "bucket": "day", "plannedSeconds": 23400,
           "dueSeconds": None, "locatedSeconds": 18000, "unlocatedSeconds": 3600, "unassignedSeconds": 3600,
           "completePeople": 2, "unassignedSales": None, "salesDifference": 0, "orderDifference": 0,
           "missingTimeOrders": 0, "warnings": ["incomplete_punches"], "externalId": "must-not-leak"}
    response = {"action": "labor_efficiency", "version": 2, "resultRef": "a"*64, "rows": [row], "warnings": [], "nextCursor": None,
                "totals": {**metrics, "storeDays": 7 if report_type == "weekly" else 31, "availableStoreDays": 1}}
    if transform:
        transform(response)
    pages = [{"request": query, "response": response}]
    if inspect:
        inspect(plan, report, json.loads(json.dumps(pages), parse_float=Decimal))
        return
    responses = directory / "responses"
    (responses / "labor").mkdir(parents=True)
    (responses / job["outputFile"]).write_text(json.dumps(pages))
    manifest = {"schemaVersion": 1, "report": report, "coverage": {}, "notices": [], "jobs": [], "labor": plan}
    bundle["localLabor"] = assemble_bundle(manifest, responses, {})["localLabor"]
    source = directory / "source.json"
    source.write_text(dump_json_exact(bundle))
    facts, output = directory / "facts", directory / "report.html"
    importlib.import_module(f"profile_{report_type}_data").profile(source, facts)
    importlib.import_module(f"generate_{report_type}_report_html").render(facts, output)
    return output.read_text()


def unknown_hours(response):
    from datetime import date, timedelta
    known = response["rows"][0]
    known.update(unknownPeople=0, unassigned=False)
    null_rates = dict.fromkeys(("salesPerHour", "ordersPerHour", "salesPerPerson", "ordersPerPerson"))
    for i, (hours, people, missing) in enumerate([(None, None, 2), (0, 0, 0), (3600, 1, 2)], 1):
        day = (date.fromisoformat(known["day"]) - timedelta(days=i)).isoformat()
        response["rows"].append({**known, **null_rates, "day": day, "people": people, "seconds": hours,
                                 "unknownPeople": missing, "unassigned": i == 3,
                                 "warnings": ["unknown_hours" if missing else "zero_hours"]})
    response["totals"].update(**null_rates, unknownPeople=4, people=4, seconds=25200)
    response["warnings"] = ["unknown_hours"]


class TestLabor(unittest.TestCase):
    def test_null_zero_known_subtotal_and_unassigned_are_distinct(self):
        for mode in ["weekly", "monthly"]:
            with tempfile.TemporaryDirectory() as root:
                html = render(Path(root), mode, transform=unknown_hours)
                group = json.loads(CONTENT.search(html)[1])["details"]["labor"][0]
                self.assertEqual([(r["seconds"], r["people"], r["unknownPeople"]) for r in group["rows"]],
                                 [(21600, 3, 0), (None, None, 2), (0, 0, 0), (3600, 1, 2)])
                self.assertTrue(group["rows"][-1]["unassigned"])
                self.assertEqual(group["totals"]["unknownPeople"], 4)

    def test_dashboard_uses_authorized_service_results_for_both_report_types(self):
        for mode in ["weekly", "monthly"]:
            with tempfile.TemporaryDirectory() as root:
                html = render(Path(root), mode)
                self.assertIn('<meta name="smedc-local-only" content="labor-efficiency">', html)
                self.assertNotIn("must-not-leak", html)
                facts = json.loads(CONTENT.search(html)[1])["details"]["labor"][0]
                self.assertEqual(len(facts["stores"]), 1)
                self.assertEqual(facts["rows"][0]["unassignedSeconds"], 3600)
                self.assertEqual(facts["totals"]["ordersPerHour"], 0.5)
                self.assertEqual(facts["rows"][0]["salesPerHour"], 100)
                self.assertEqual(facts["warnings"], ["incomplete_punches"])
                self.assertIn("px-labor-value", html)

    def test_filtered_subtotal_does_not_collide_with_unassigned_row(self):
        def inspect(plan, report, pages):
            job = plan["requests"][0]
            query = job["input"]["request"]
            query["departmentIds"] = ["22222222-2222-4222-8222-222222222222"]
            rows = pages[0]["response"]["rows"]
            rows[0]["unassigned"] = False
            rows.append({**rows[0], "sales": 80, "unassigned": True, "unassignedSales": 80})
            page = {**pages[0], "request": query}
            group, = summaries(plan, report, {job["outputFile"]: [page]})
            self.assertTrue(group["filteredDepartments"])
            self.assertEqual([r["unassigned"] for r in group["rows"]], [False, True])
            self.assertEqual(group["totals"]["sales"], 600)
        render(None, inspect=inspect)

    def test_dashboard_uses_actual_rate_inputs_for_partial_departments(self):
        def partial(response):
            for record in [response["rows"][0], response["totals"]]:
                record.update(sales=1200, orders=2, people=1, seconds=14400, salesPerHour=100,
                              ordersPerHour=0.25, salesPerPerson=400, ordersPerPerson=1,
                              rateBases={k: dict(numerator=v, seconds=14400, people=1, units=1, excludedUnits=1, excludedReasons=["zero_hours"],
                                                 privateName="must-not-leak") for k,v in [("sales",400), ("orders",1)]})
        for mode in ["weekly", "monthly"]:
            with tempfile.TemporaryDirectory() as root:
                html = render(Path(root), mode, transform=partial)
                group = json.loads(CONTENT.search(html)[1])["details"]["labor"][0]
                self.assertEqual(group["version"], 2)
                self.assertNotIn("must-not-leak", html)
                for record in [group["rows"][0], group["totals"]]:
                    self.assertEqual(record["sales"], 1200)
                    for field in ("sales", "orders"):
                        base = record["rateBases"][field]
                        self.assertEqual(base["excludedReasons"], ["zero_hours"])
                        self.assertEqual(record[field+"PerHour"], base["numerator"]*3600/base["seconds"])
                        self.assertEqual(record[field+"PerPerson"], base["numerator"]/base["people"])

    def test_legacy_must_be_explicit_and_labeled(self):
        def inspect(plan, report, pages):
            job, = plan["requests"]
            self.assertEqual(job["input"]["request"]["version"], 2)
            pages[0]["response"].pop("version")
            pages[0]["response"].pop("resultRef")
            with self.assertRaisesRegex(ValueError, "version"):
                summaries(plan, report, {job["outputFile"]:pages})
            uid, name = next(iter(plan["storeNames"].items()))
            context = dict(enterprises=[dict(enterpriseKey="e", enterpriseName="示例",
                                             stores=[dict(name=name, storeId=uid)])])
            old = make_plan(context, report, "示例", legacy=True)
            pages[0]["request"].pop("version")
            group, = summaries(old, report, {job["outputFile"]:pages})
            self.assertEqual(group["version"], 1)
        render(None, inspect=inspect)

    def test_pagination_and_authorization(self):
        def inspect(plan, report, pages):
            path = plan["requests"][0]["outputFile"]
            self.assertEqual(summaries(plan, report, {path: [{"request": {}, "error": {}}]}), [])
            self.assertEqual(summaries(plan, report, {}), [])
            payload = pages[0]["response"]
            payload["nextCursor"] = "cursor"
            with self.assertRaisesRegex(ValueError, "final"):
                summaries(plan, report, {path: pages})
            payload["nextCursor"] = None
            other = "22222222-2222-4222-8222-222222222222"
            plan["storeNames"][other] = report["storeNames"][1]
            plan["requests"][0]["input"]["request"]["storeIds"].append(other)
            pages[0]["request"]["storeIds"].append(other)
            visible = summaries(plan, report, {path: pages})
            self.assertEqual(visible[0]["stores"], [report["storeNames"][0]])
            payload["totals"]["storeDays"] *= 2
            with self.assertRaisesRegex(ValueError, "visible"):
                summaries(plan, report, {path: pages})
            payload["rows"][0]["storeId"] = "other"
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                summaries(plan, report, {path: pages})
        render(None, inspect=inspect)


if __name__ == "__main__":
    unittest.main()


class LaborBatchTests(unittest.TestCase):
    def test_split_dates_before_stores(self):
        from uuid import UUID
        stores = [dict(storeId=str(UUID(int=i+1)), name=f"店{i}") for i in range(14)]
        context = dict(enterprises=[dict(enterpriseKey="demo", enterpriseName="示例", stores=stores)])
        report = dict(type="weekly", storeNames=[s["name"] for s in stores],
                      windows=dict(current=dict(start="2026-12-14", end="2026-12-20")))
        jobs = make_plan(context, report, "示例")["requests"]
        self.assertEqual([len(j["input"]["request"]["storeIds"]) for j in jobs], [14, 14])
        self.assertEqual(jobs[-1]["input"]["request"]["startDate"], "2026-12-20")

    def test_dashboard_has_independent_metric_gaps(self):
        def inspect(plan, report, pages):
            job = plan["requests"][0]
            job["input"]["request"]["grain"] = pages[0]["request"]["grain"] = "meal"
            row = pages[0]["response"]["rows"][0]
            row.update(bucket="午市", warnings=["missing_order_time"], missingTimeOrders=1)
            def select():
                return summaries(plan,report,{job["outputFile"]:pages})[0]["rows"][0]
            self.assertIsNone(select()["salesPerHour"])
            row["metricCoverage"] = {
                "sales":dict(state="complete", unlocated=0, reasons=[]),
                "orders":dict(state="partial", unlocated=1, reasons=["missing_order_time"], employeeName="PRIVATE")}
            projected = select()
            self.assertEqual(projected["salesPerHour"],100)
            self.assertIsNone(projected["ordersPerHour"])
            self.assertEqual(projected["metricCoverage"]["orders"]["unlocated"],1)
            self.assertNotIn("PRIVATE",str(projected))
        render(None, inspect=inspect)

    def test_legacy_timed_rate_bases_do_not_prove_clock_coverage(self):
        def inspect(plan, report, pages):
            job = plan["requests"][0]
            job["input"]["request"]["grain"] = pages[0]["request"]["grain"] = "meal"
            payload = pages[0]["response"]
            record = payload["rows"][0]
            record.update(bucket="午市", warnings=["missing_order_time"], missingTimeOrders=1,
                          sales=100, orders=2, seconds=7200, people=1,
                          salesPerHour=50, ordersPerHour=1, salesPerPerson=100, ordersPerPerson=2,
                          rateBases={k:dict(numerator=n, seconds=7200, people=1, units=1, excludedUnits=0)
                                     for k,n in (("sales",100),("orders",2))})

            def project():
                return summaries(plan, report, {job["outputFile"]:pages})[0]

            block = project()
            for metric in ("sales", "orders"):
                for suffix in ("PerHour", "PerPerson"):
                    self.assertIsNone(block["rows"][0][metric+suffix])
                    self.assertEqual(block["totals"][metric+suffix], payload["totals"][metric+suffix])
            record["metricCoverage"] = {k:dict(state="partial", reasons=["missing_order_time"], unlocated=n)
                                        for k,n in (("sales",500),("orders",1))}
            for basis in record["rateBases"].values():
                basis["excludedUnits"] = 1
            paired = project()["rows"][0]
            self.assertEqual((paired["salesPerHour"], paired["ordersPerHour"]), (50,1))
        render(None, inspect=inspect)
