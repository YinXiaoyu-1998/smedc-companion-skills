import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from execution import plan
from review_policy import task


class ExecutionTests(unittest.TestCase):
    def run_fixture(self, kind):
        fixture = json.loads((ROOT / "tests/fixtures/three-workflows.json").read_text())
        config = next(c for c in fixture["configurations"] if c["type"] == kind)
        return {"runId": "synthetic-run", "snapshot": {
            "workflowType": kind, "configuration": config,
            "window": {"startDate": "2026-11-02", "endDate": "2026-11-03"},
            "integration": fixture["integration"],
        }}

    def evidence(self, item, path):
        return {"scopeHash": item["scopeHash"], "evidence": [{
            "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }]}

    def test_open_run_with_no_business_work_has_concrete_next_stage(self):
        value = plan({"run": self.run_fixture("meituan-daily-ingestion")})
        self.assertEqual(value["next"]["stage"], "collect")
        self.assertGreater(value["remaining"], 0)
        self.assertFalse(value["readyToSummarize"])

    def test_changed_or_cross_run_evidence_cannot_advance_work(self):
        run = self.run_fixture("meituan-daily-ingestion")
        value = plan({"run": run})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "proof.json"
            path.write_text('{"synthetic":true}')
            progress = {"runId": run["runId"], "bindingHash": value["bindingHash"],
                        "completed": {value["next"]["id"]: self.evidence(value["next"], path)}}
            advanced = plan({"run": run, "progress": progress})
            self.assertEqual(advanced["next"]["stage"], "validate_original")
            progress["runId"] = "different-run"
            with self.assertRaisesRegex(ValueError, "another frozen run"):
                plan({"run": run, "progress": progress})
            progress["runId"] = run["runId"]
            path.write_text('{"synthetic":"changed"}')
            with self.assertRaisesRegex(ValueError, "evidence changed"):
                plan({"run": run, "progress": progress})

    def test_blocked_dataset_does_not_hide_independent_remaining_work(self):
        run = self.run_fixture("meituan-daily-ingestion")
        value = plan({"run": run})
        progress = {"runId": run["runId"], "bindingHash": value["bindingHash"],
                    "blocked": {value["next"]["id"]: "Source export unavailable"}}
        after = plan({"run": run, "progress": progress})
        self.assertNotEqual(after["next"]["scope"]["dataset"], value["next"]["scope"]["dataset"])
        self.assertFalse(after["readyToSummarize"])

    def test_review_collection_expands_every_explicit_identity(self):
        run = self.run_fixture("meituan-review-operations")
        value = plan({"run": run})
        collect = [t for t in value["tasks"] if t["stage"] == "collect"]
        config = run["snapshot"]["configuration"]
        mappings = [m for m in run["snapshot"]["integration"]["storeMappings"]
                    if m["source"]["product"] == "meituan_reviews"
                    and m["source"]["channel"] in config["channels"]
                    and m["storeName"] in config["storeNames"]]
        self.assertEqual(len(collect), len(mappings))
        publish = next(t for t in value["tasks"] if t["stage"] == "publish_authorized")
        self.assertEqual(publish["dependsOn"], ["workbook"])

    def test_resume_after_server_masks_only_the_legacy_mail_switch(self):
        for kind, field in [("weekly-business-report", "delivery"),
                            ("meituan-review-operations", "draftNotification")]:
            run = self.run_fixture(kind)
            config = run["snapshot"]["configuration"]
            config[field]["enabled"] = True
            before = plan({"run": run})
            with tempfile.TemporaryDirectory() as tmp:
                proof = Path(tmp).resolve() / "original.json"
                proof.write_text("{}")
                first = before["next"]
                progress = {"runId": run["runId"], "bindingHash": before["bindingHash"],
                            "completed": {first["id"]: self.evidence(first, proof)}}
                config[field]["enabled"] = False
                result = plan({"run": run, "progress": progress})
                self.assertEqual(result["bindingHash"], plan({"run": run})["bindingHash"])
                self.assertNotEqual(result["next"]["id"], first["id"])
                self.assertFalse(config[field]["enabled"])
                self.assertEqual(result["email"]["state"], "not_applicable")
                run["snapshot"]["configurationVersion"] = 999
                with self.assertRaisesRegex(ValueError, "another frozen run"):
                    plan({"run": run, "progress": progress})

    def test_old_enabled_report_mail_does_not_delay_retention_after_verification(self):
        run = self.run_fixture("weekly-business-report")
        run["snapshot"]["configuration"]["delivery"]["enabled"] = True
        value = plan({"run": run})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "proof.json"
            path.write_text('{"synthetic":true}')
            completed = {}
            for item in value["tasks"]:
                if item["stage"] == "deliver_optional":
                    break
                completed[item["id"]] = self.evidence(item, path)
            progress = {"runId": run["runId"], "bindingHash": value["bindingHash"], "completed": completed}
            progress["blocked"] = {"deliver_optional": "Legacy mail login"}
            remaining = plan({"run": run, "progress": progress})
            self.assertEqual(remaining["next"]["stage"], "retain_final_report")
            self.assertFalse(remaining["blocked"])
            self.assertEqual(remaining["email"]["state"], "not_applicable")
            self.assertEqual(run["snapshot"]["configuration"]["delivery"]["enabled"], True)
            self.assertFalse(remaining["readyToSummarize"])

    def test_verified_weekly_report_has_independent_wecom_and_retention_work(self):
        run = self.run_fixture("weekly-business-report")
        run["snapshot"]["configuration"]["wecomDelivery"] = {"enabled": True, "mode": "server"}
        tasks = {item["stage"]: item for item in plan({"run": run})["tasks"]}
        self.assertTrue(tasks["deliver_optional"]["applicable"])
        for stage in ("deliver_optional", "retain_final_report"):
            self.assertEqual(tasks[stage]["dependsOn"], ["verify_final"])

    def test_obsolete_mail_checkpoint_neither_blocks_nor_proves_handoff(self):
        run = self.run_fixture("meituan-review-operations")
        config = run["snapshot"]["configuration"]
        config["wecomNotification"] = {"enabled": True, "rules": [{"storeNames": ["Demo"]}]}
        current = plan({"run": run})
        for bucket in ("blocked", "completed"):
            progress = {"runId": run["runId"], "bindingHash": current["bindingHash"],
                        bucket: {"notify_new_drafts": "legacy evidence"}}
            resumed = plan({"run": run, "progress": progress})
            self.assertFalse(resumed["blocked"])
            self.assertIn("notify_new_drafts", progress[bucket])
            tasks = {t["id"]: t for t in resumed["tasks"]}
            self.assertNotIn("notify_new_drafts", tasks)
            self.assertEqual(tasks["handoff_review_drafts"]["state"], "pending")
            self.assertEqual(tasks["archive_complete_run"]["dependsOn"],
                             ["sync_and_readback", "handoff_review_drafts"])

    def test_only_reply_stores_get_drafts_and_publication(self):
        run = self.run_fixture("meituan-review-operations")
        snapshot = run["snapshot"]
        config = snapshot["configuration"]
        stores = ["A", "B", "C", "D"]
        config["storeNames"] = stores
        config["draftNotification"]["enabled"] = True
        snapshot["integration"]["storeMappings"] = [
            {
                "storeName": store,
                "source": {
                    "product": "meituan_reviews",
                    "accountRef": "demo",
                    "channel": channel,
                    "sourceStoreId": store,
                    "sourceStoreName": store,
                },
            }
            for store in stores for channel in config["channels"]
        ]
        for enabled, selected in [
            (True, stores[:2]), (True, stores[:3]), (True, stores),
            (False, stores), (True, []),
        ]:
            with self.subTest(enabled=enabled, selected=selected):
                config["publication"] = {"enabled": enabled, "storeNames": selected}
                tasks = {t["id"]: t for t in plan({"run": run})["tasks"]}
                reply_stores = selected if enabled else []
                review_task = task({"snapshot": snapshot, "enterpriseName": "Demo"})
                self.assertEqual(review_task["draftStoreNames"], reply_stores)
                self.assertEqual(review_task["replyWhitelist"], reply_stores)
                for stage in ("verify_identity", "workbook", "sync_and_readback"):
                    self.assertEqual(tasks[stage]["scope"]["storeNames"], stores)
                    self.assertTrue(tasks[stage]["applicable"])
                self.assertNotIn("notify_new_drafts", tasks)
                for stage in ("draft", "publish_authorized"):
                    self.assertEqual(tasks[stage]["scope"]["storeNames"], reply_stores)
                    self.assertEqual(tasks[stage]["applicable"], bool(reply_stores))

        config["publication"] = {"enabled": True, "storeNames": stores[:2]}
        config["wecomNotification"] = {"enabled": True, "rules": [
            {"storeNames": ["B", "C"]}, {"storeNames": ["B"]},
        ]}
        config["draftNotification"]["enabled"] = False
        tasks = {t["id"]: t for t in plan({"run": run})["tasks"]}
        self.assertNotIn("notify_new_drafts", tasks)
        self.assertTrue(tasks["handoff_review_drafts"]["applicable"])
        self.assertEqual(tasks["handoff_review_drafts"]["scope"]["storeNames"], ["B"])
        self.assertEqual(tasks["handoff_review_drafts"]["dependsOn"], ["workbook"])
        self.assertTrue(tasks["draft"]["applicable"])
        self.assertTrue(tasks["publish_authorized"]["applicable"])

    def test_disabled_publication_does_not_allow_sync_before_collection(self):
        run = self.run_fixture("meituan-review-operations")
        run["snapshot"]["configuration"]["publication"]["enabled"] = False
        value = plan({"run": run})
        progress = {"runId": run["runId"], "bindingHash": value["bindingHash"],
                    "blocked": {t["id"]: "Source unavailable" for t in value["tasks"] if t["stage"] == "collect"}}
        self.assertIsNone(plan({"run": run, "progress": progress})["next"])


if __name__ == "__main__":
    unittest.main()
