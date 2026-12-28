from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from execution import plan
from lecai import prepare


class LecaiDiscovery(unittest.TestCase):
    def setUp(self):
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        self.stores = [{"type": "门店", "code": f"{i:03}", "path": f"集团/{i}/分店",
                        "departments": [f"集团/{i}/分店/前厅"]} for i in range(12)]
        self.observation = {"discoveredAt": now, "operatorName": "大胖", "organization": self.stores,
                            "visiblePaths": [s["path"] for s in self.stores]}
        self.previous = {"capability": "meituan_erp", "status": "ready", "nextStep": "", "checkedAt": now}
        self.status = {"workflowType": "meituan-daily-ingestion", "workflowId": "wf",
                       "assignedInstallationId": "mac", "observedAt": now, "installations": [{
                           "installationId": "mac", "version": 7, "workflowPackageVersion": "1.4.1", "launcherVersion": "0.41.0",
                           "state": "paused", "firstRunVerification": "verified",
                           "readinessChecks": [self.previous, {"capability": "lecai", "status": "needs_login",
                                                            "checkedAt": "2001-01-01T00:00:00Z"}]}]}
        self.args = {"status": self.status, "installationId": "mac", "observation": self.observation}

    def test_manual_read_before_configuration_uses_only_visible_organization_nodes(self):
        request = prepare(self.args)
        operation = request["operation"]
        self.assertEqual(operation["firstRunVerification"], "verified")
        self.assertEqual(operation["expectedVersion"], 7)
        self.assertEqual(operation["checks"][0], self.previous)
        self.assertEqual(len(operation["checks"]), 2)
        actual = operation["lecaiDiscovery"]
        self.assertEqual(actual["companyName"], "集团")
        self.assertEqual(actual["stores"][0]["code"], "000")
        self.assertEqual(len(actual["stores"]), 12)
        self.assertNotIn("companyRef", actual)
        self.observation["visiblePaths"] = self.observation["visiblePaths"][:3]
        self.assertEqual(len(prepare(self.args)["operation"]["lecaiDiscovery"]["stores"]), 3)
        self.args["observation"] = {"discoveredAt": self.status["observedAt"], "status": "needs_login"}
        logged_out = prepare(self.args)["operation"]
        self.assertNotIn("lecaiDiscovery", logged_out)
        self.assertEqual(logged_out["checks"][1]["status"], "needs_login")
        self.assertEqual(logged_out["expectedVersion"], 7)
        self.status["installations"][0]["readinessChecks"][1]["checkedAt"] = self.status["observedAt"]
        with self.assertRaisesRegex(ValueError, "newer"):
            prepare(self.args)

    def test_malformed_directory_and_unassigned_or_stale_readback_fail_closed(self):
        for change in ({"type": "法人公司"}, {"code": "001"}, {"path": "集团/1/分店"},
                       {"path": "外部/0/分店", "departments": []}, {"departments": ["集团/1/分店/前厅"]},
                       {"path": "集团//分店"}, {"employeeId": "must-not-pass"}, {"code": "1" * 129}):
            value = deepcopy(self.args)
            value["observation"]["organization"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                prepare(value)
        for change in ({"visiblePaths": ["集团/缺失门店"]}, {"discoveredAt": "2001-01-01T00:00:00Z"},
                       {"companyRef": "manual"}, {"cookie": "must-not-pass"}):
            with self.assertRaises(ValueError):
                prepare({**self.args, "observation": {**self.observation, **change}})
        with self.assertRaises(ValueError):
            prepare({**self.args, "installationId": "other"})

    def test_daily_scopes_depend_on_coverage_not_operator_or_unselected_stores(self):
        def readback():
            return {**prepare(self.args)["operation"]["lecaiDiscovery"], "companyRef": "company",
                    "installationId": "mac", "deviceAlias": "电脑"}

        selected = [{"storeId": str(i), "storeName": f"店{i}", "fromDay": "2026-12-28",
                     "paths": [store["path"]], "orgCodes": [store["code"]]} for i, store in enumerate(self.stores[:3])]
        source = {"companyName": "集团", "companyRef": "company", "stores": selected, "departments": []}
        snapshot = {"workflowType": "meituan-daily-ingestion", "workflowPackageVersion": "1.4.0",
                    "window": {"startDate": "2027-01-03", "endDate": "2027-01-03"},
                    "lecaiWindow": {"startDate": "2026-12-28", "endDate": "2027-01-03"},
                    "configuration": {"type": "meituan-daily-ingestion", "storeNames": ["甲店"],
                                      "datasets": ["business"], "lecai": source}}
        run = {"runId": "r", "installationId": "mac", "snapshot": snapshot}

        def checked(directory):
            result = plan({"run": run, "lecaiReady": True, "lecaiDiscovery": directory})
            self.assertEqual(result["next"]["id"], "business/collect")
            task = next(t for t in result["tasks"] if t["id"] == "attendance/collect")
            self.assertEqual(len(task["pendingStoreDays"]), 21)
            self.assertNotIn("accountRef", task["scope"])
            return task["state"]

        self.assertEqual(checked(readback()), "pending")
        self.observation["operatorName"] = "小胖"
        self.observation["visiblePaths"] = self.observation["visiblePaths"][:3]
        self.assertEqual(checked(readback()), "pending")
        self.assertEqual(checked({**readback(), "companyRef": "another"}), "blocked")
        self.assertEqual(checked({**readback(), "installationId": "other"}), "blocked")
        self.assertEqual(checked({**readback(), "discoveredAt": "2001-01-01T00:00:00Z"}), "blocked")
        self.stores[0]["code"] = "new"
        self.assertEqual(checked(readback()), "blocked")
        self.stores[0]["code"] = "000"
        self.observation["visiblePaths"].pop()
        self.assertEqual(checked(readback()), "blocked")
