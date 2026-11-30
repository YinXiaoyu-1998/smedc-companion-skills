"""The same operating facts should drive the same V4 content in both report modes."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def embedded_json(html, element_id):
    match = re.search(rf'<script\b[^>]*\bid="{element_id}"[^>]*>(.*?)</script>', html, re.S)
    return json.loads(match[1])


class MeetingDashboardParityTests(unittest.TestCase):
    def test_same_facts_and_window_produce_the_same_dashboard_content(self):
        bundle = json.loads((FIXTURES / "monthly_bundle.json").read_text())
        jobs = bundle["resultsByJobId"]
        stores = sorted(row["store_name"] for row in jobs["business_current_store_totals"]["rows"])
        windows = bundle["report"]["windows"]
        jobs["orders_current_dine_in_by_day"] = {"rows": [{
            "store_name": stores[0], "business_date": windows["current"]["end"], "dine_in_headcount": 16,
            "excluded_orders": 1, "excluded_registered_headcount": 1200,
        }]}
        extra = {
            "context": {"organization_name": bundle["metadata"]["organization_name"], "store_names": stores,
                        "windows": {name: windows[name] for name in ("current", "previous")}},
            "orders": [{"store": stores[0], "period": "current", "group": "2人", "records": 8}],
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            extra_path = root / "extra.json"
            extra_path.write_text(json.dumps(extra))
            groups = root / "groups.json"
            groups.write_text(json.dumps({"schemaVersion": 1, "groups": {"大店": [stores[0]], "小店": stores[1:]}}))
            dashboards = []
            for mode, grain in (("weekly", "week"), ("monthly", "month")):
                with self.subTest(mode=mode):
                    bundle["report"]["type"] = mode
                    source, facts, report = root / "bundle.json", root / mode, root / f"{mode}.html"
                    source.write_text(json.dumps(bundle))
                    subprocess.run([
                        sys.executable, str(ROOT / "scripts/run_meeting_report.py"), "--report-type", mode,
                        "--bundle", str(source), "--current-user", str(FIXTURES / "current_user_response.json"),
                        "--output-dir", str(facts), "--report", str(report), "--store-groups", str(groups),
                        "--dashboard-facts", str(extra_path),
                    ], check=True, stdout=subprocess.DEVNULL)
                    html = report.read_text()
                    payload = embedded_json(html, "report-data")
                    self.assertEqual(payload["meta"]["target_windows"], windows)
                    self.assertEqual(payload["meta"]["report_grain"], grain)
                    details = embedded_json(html, "weekly-dashboard-content")["details"]
                    self.assertTrue(details["meals"])
                    self.assertTrue(details["products"])
                    self.assertEqual(details["orders"][0]["group"], "2人")
                    self.assertTrue(any(row["dine_in_headcount"] == 16 for row in details["dining"]["daily"]))
                    structure = embedded_json(html, "report-structure")
                    self.assertEqual(structure["schemaVersion"], 4)
                    details["dining"]["period_totals"] = details["dining"].pop(mode)
                    dashboards.append((structure, details))
            self.assertEqual(dashboards[0], dashboards[1])
