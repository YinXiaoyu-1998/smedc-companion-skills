"""Cross-check standalone verification, selected installation and frozen workflow recovery."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
FLOW = ROOT / "skills/smedc-workflows"
DOWNLOAD = ROOT / "skills/smedc-download-lecai-attendance"
sys.path.insert(0, str(FLOW / "scripts"))
from attendance import action_id, intent, recheck
from execution import plan
from installation import install
from lifecycle import cleanup, lock
from wecom import report_file
from workflow import digest, readiness


class AttendanceWorkflow(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.run = {"installationId": "mac", "runId": "r", "workflowId": "w", "snapshot": {
            "workflowType": "meituan-daily-ingestion", "executionDate": "2027-01-04",
            "configuration": {"type": "meituan-daily-ingestion", "storeNames": ["甲店"], "datasets": ["business"]},
            "window": {"startDate": "2027-01-03", "endDate": "2027-01-03"},
            "workflowPackageVersion": "1.9.5",
        }}

    def fixture(self):
        folder = self.root / "daily"
        subprocess.run([sys.executable, str(DOWNLOAD / "tests/fixture.py"), str(folder)], check=True,
                       stdout=subprocess.DEVNULL)
        self.manifest_path = next(folder.glob("*.manifest.json"))
        self.manifest = json.loads(self.manifest_path.read_bytes())
        scope = dict(self.manifest["scope"])
        self.run["snapshot"]["lecaiWindow"] = scope.pop("window")
        self.run["snapshot"]["configuration"]["lecai"] = {**scope, "departments": []}

        self.live = {"lecaiReady": True, "lecaiDiscovery": {"companyRef": scope["companyRef"], "companyName": "集团",
            "discoveredAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"), "installationId": "mac",
            "stores": [{"code": "001", "path": "集团/甲店", "departments": []}]}}

    def test_legacy_backfill_and_unsupported_login(self):
        self.assertEqual(len(plan({"run": self.run})["tasks"]), 5)
        self.fixture()
        blocked = plan({"run": self.run})
        self.assertEqual(blocked["next"]["id"], "business/collect")
        self.assertIn("attendance/collect", blocked["blocked"])
        self.assertEqual(len([t for t in blocked["tasks"] if t["stage"] == "import_attendance"]), 7)
        active = plan({"run": self.run, **self.live})
        self.assertNotIn("attendance/collect", active["blocked"])
        snapshot = self.run["snapshot"]
        snapshot["workflowPackageVersion"] = "1.3.9"
        self.assertEqual(len(plan({"run": self.run})["tasks"]), 5)
        snapshot["workflowPackageVersion"] = "1.4.0"
        snapshot["refreshId"] = "m"
        self.assertEqual(len(plan({"run": self.run})["tasks"]), 5)
        snapshot.pop("refreshId")
        snapshot["lecaiWindow"]["startDate"] = "2026-12-29"
        with self.assertRaisesRegex(ValueError, "frozen"):
            plan({"run": self.run})
        snapshot.pop("lecaiWindow")
        self.assertEqual(len(plan({"run": self.run})["tasks"]), 5)

    def test_retry_keeps_effective_dates_and_never_queues_meituan(self):
        self.fixture()
        self.run["mode"] = "scheduled"
        self.run["snapshot"]["configuration"]["lecai"]["stores"][0]["fromDay"] = "2026-12-29"
        observations = [{"status": "confirmed", "dataset": "business", "storeName": "甲店", "date": "2027-01-03"}]
        self.run["snapshot"]["attendanceRetrySourceRunId"] = "original"
        with self.assertRaisesRegex(ValueError, "attendance-only"):
            plan({"run": self.run, **self.live})
        with self.assertRaisesRegex(ValueError, "stalled"):
            plan({"run": {**self.run, "yieldDaily": True}, **self.live})
        self.run["attendanceRetry"] = {"sourceRunId": "original", "observations": observations,
                                       "observationsHash": digest(observations)}
        self.live["lecaiDiscovery"]["stores"][0]["departments"] = ["集团/甲店/小时工"]
        result = plan({"run": self.run, **self.live})
        self.assertTrue(all(t["id"].startswith("attendance/") for t in result["tasks"]))
        task = result["next"]
        self.assertEqual(task["id"], "attendance/collect")
        self.assertEqual(task["attendanceDepartmentPaths"]["小时工"], ["集团/甲店/小时工"])
        self.assertEqual(len(task["pendingStoreDays"]), 6)
        self.assertEqual(task["pendingStoreDays"][0]["day"], "2026-12-29")
        observations[0]["date"] = "2027-01-02"
        with self.assertRaisesRegex(ValueError, "recovery evidence"):
            plan({"run": self.run, **self.live})

    def test_manifest_actions_recovery_and_shared_cleanup(self):
        self.fixture()
        actions = []
        for batch in self.manifest["batches"]:
            args = {**self.live, "run": self.run, "manifestPath": self.manifest_path, "sourceHash": batch["sourceHash"]}
            prepared = intent(args)
            self.assertEqual(prepared["args"]["file"]["encoding"], "path")
            self.assertNotIn("externalId", json.dumps(prepared, ensure_ascii=False))
            receipt = {"action": "import_external_attendance", "receiptId": "verified", "days": [
                {"day": batch["day"], "storeId": uid, "rows": 3, "version": 1, "changed": True}
                for uid in batch["storeIds"]]}
            actions.append({**prepared["intent"], "runId": "r", "state": "confirmed",
                            "receipt": {"state": "confirmed", "attendance": receipt}})
        current = {"run": self.run, "attendanceManifest": self.manifest_path, "attendanceActions": actions}
        resumed = plan(current)
        self.assertEqual([t["stage"] for t in resumed["tasks"] if t["id"].startswith("attendance/")
                          and t["applicable"]], ["cleanup_attendance"])
        owner = self.root / "lock.json"
        owner.write_text(json.dumps({"runId": "r"}))
        book = self.manifest_path.parent / "daily.xlsx"
        proof = {"runId": "r", "workflowId": "w", "actions": actions,
                 "expiresAt": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()}
        request = {**current, "runId": "r", "workflowId": "w", "runRoot": self.root, "lockOwnerPath": owner,
                   "resultPath": self.root / "cleanup.json", "centralProof": proof, "files": [{
                       "path": book, "actionId": actions[0]["actionId"], "sha256": self.manifest["originals"][0]["sha256"]
                   }]}
        actions[-1]["state"] = "unknown"
        self.assertIn("attendance/cleanup", plan(current)["blocked"])
        resumed = plan(current)
        collect = next(t for t in resumed["tasks"] if t["id"] == "attendance/collect")
        self.assertFalse(collect["pendingStoreDays"])
        self.assertEqual(len([t for t in resumed["tasks"] if "confirmedReceipt" in t]), 6)
        with self.assertRaisesRegex(ValueError, "Reconcile"):
            intent({**args, "attendanceActions": actions})
        with self.assertRaisesRegex(ValueError, "missing"):
            cleanup(request)
        self.assertTrue(book.exists())
        actions[-1]["state"] = "confirmed"
        cleanup(request)
        self.assertFalse(book.exists())
        Path(prepared["args"]["file"]["path"]).write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            intent(args)

    def test_file_partial_and_retained_recheck_are_scoped(self):
        self.fixture()
        folder = self.manifest_path.parent
        source = folder / "input.json"
        run = {**self.run, "mode": "scheduled", "lecaiAvailable": True}
        initial = plan({"run": run, **self.live})
        evidence = {"path": str(source), "sha256": sha256(source.read_bytes()).hexdigest()}
        progress = {"runId": "r", "bindingHash": initial["bindingHash"], "completed": {
            t["id"]: {"scopeHash": t["scopeHash"], "evidence": [evidence]}
            for t in initial["tasks"] if t["id"].startswith("business/")}}
        hashes = [sha256(Path(r["file"]).read_bytes()).hexdigest()
                  for r in json.loads(source.read_bytes())["reports"] if r.get("file")]
        for gap in ("incomplete_export", "unstable_export", "missing_header", "invalid_header",
                    "header_conflict", "hours_mismatch", "count_mismatch"):
            invalid = {**self.manifest, "batches": [],
                       "originals": [{"gap": gap, "file": str(folder / "daily.xlsx"), "sha256": hashes[0]}],
                       "days": [{**day, "gap": gap} for day in self.manifest["days"]]}
            path = folder / (digest(invalid) + ".manifest.json")
            path.write_text(json.dumps(invalid))
            args = {**self.live, "run": run, "attendanceManifest": path, "attendanceActions": [],
                    "verifyInput": source, "originalHashes": hashes}
            self.assertNotIn("readyForPartial", plan(args))
            planned = plan({**args, "progress": progress})
            if gap in ("incomplete_export", "unstable_export"):
                self.assertNotIn("readyForPartial", planned)
                continue
            self.assertTrue(planned["readyForPartial"])
            self.assertTrue(planned["partialSummary"]["unresolved"][0]["nextStep"].startswith("[attendance:file] "))
            self.assertFalse(recheck(args)["trigger"])
            self.assertNotIn("readyForPartial", plan({**args, "progress": progress, "run": {**run, "leaseLost": True}}))
        daily = folder / "daily.xlsx"
        original = daily.read_bytes()
        daily.write_bytes(b"changed")
        self.assertNotIn("readyForPartial", plan({**args, "progress": progress}))
        daily.unlink()
        self.assertNotIn("readyForPartial", plan({**args, "progress": progress}))
        daily.write_bytes(original)
        for change in ({"originalHashes": []}, {"attendanceActions": [{"identity": {"kind": "attendance"}}]},
                       {"run": {**run, "finishedAt": "closed"}}, {"attendanceManifest": self.manifest_path}):
            with self.assertRaises(ValueError):
                recheck({**args, **change})

    def test_closed_six_partial_finish_retains_originals_and_rechecks_on_next_schedule(self):
        self.fixture()
        folder = self.manifest_path.parent
        value = json.loads((folder / "input.json").read_bytes())
        value["observedAt"] = "2027-01-04T03:45:00+08:00"
        dates = [d["day"] for d in self.manifest["days"]]
        report = value["reports"][0]
        for view in (report["before"], report["after"]):
            view.update(closed=False, closures=[{"path": "集团/甲店", "day": d, "closed": d != dates[-1]}
                                                for d in dates])
        source = folder / "mixed.json"
        source.write_text(json.dumps(value))
        verified = subprocess.run([sys.executable, str(DOWNLOAD / "scripts/collect.py"), "verify",
                                   str(source), str(folder)], capture_output=True, text=True)
        self.assertEqual(verified.returncode, 1, verified.stderr)
        manifest = folder / (json.loads(verified.stdout)["manifest"] + ".manifest.json")
        saved = json.loads(manifest.read_bytes())
        self.assertEqual(len(saved["batches"]), 6)
        owner = self.root / "lock.json"
        binding = {"path": owner, "runId": "r", "workflowId": "w"}
        lock({**binding, "mode": "acquire"})
        actions = []
        current = {**self.live, "run": self.run, "attendanceManifest": manifest, "attendanceActions": actions}
        initial = plan(current)
        self.assertFalse(next(t for t in initial["tasks"] if t["id"] == "attendance/collect")["pendingStoreDays"])
        self.assertNotIn("readyForPartial", initial)
        for batch in saved["batches"]:
            args = {**current, "manifestPath": manifest, "sourceHash": batch["sourceHash"]}
            prepared = intent(args)
            receipt = {"action": "import_external_attendance", "receiptId": "verified", "days": [
                {"day": batch["day"], "storeId": batch["storeIds"][0], "rows": 3, "version": 1, "changed": True}]}
            actions.append({**prepared["intent"], "runId": "r", "state": "confirmed",
                            "receipt": {"state": "confirmed", "attendance": receipt}})
        self.assertNotIn("readyForPartial", plan(current))  # Independent Meituan work remains.
        evidence = {"path": str(manifest), "sha256": sha256(manifest.read_bytes()).hexdigest()}
        current["progress"] = {"runId": "r", "bindingHash": initial["bindingHash"], "completed": {
            t["id"]: {"scopeHash": t["scopeHash"], "evidence": [evidence]}
            for t in initial["tasks"] if t["id"].startswith("business/")}}
        final = plan(current)
        self.assertTrue(final["readyForPartial"])
        self.assertFalse(final["readyToSummarize"])
        self.assertIsNone(final["next"])
        self.assertEqual(sum("confirmedReceipt" in t for t in final["tasks"]), 6)
        summary = final["partialSummary"]
        self.assertEqual((summary["status"], summary["cleanup"]), ("partial", "retained"))
        self.assertTrue(summary["unresolved"][0]["nextStep"].startswith("[attendance:not_closed] "))
        actions[0]["state"] = "unknown"
        self.assertNotIn("readyForPartial", plan(current))
        actions[0]["state"] = "confirmed"
        book = folder / "daily.xlsx"
        with self.assertRaisesRegex(ValueError, "Retain shared"):
            cleanup({**current, "runId": "r", "workflowId": "w", "runRoot": self.root, "lockOwnerPath": owner,
                     "centralProof": {"actions": actions, "runId": "r", "workflowId": "w"},
                     "files": [{"path": book, "actionId": actions[0]["actionId"]}]})
        self.assertTrue(book.exists())
        with self.assertRaisesRegex(ValueError, "cannot be stolen"):
            lock({**binding, "mode": "acquire", "runId": "next"})
        lock({**binding, "mode": "release"})
        lock({**binding, "mode": "acquire", "runId": "next"})
        self.run.update(runId="next")
        self.run["snapshot"].update(executionDate="2027-01-05",
                                     window={"startDate": "2027-01-04", "endDate": "2027-01-04"},
                                     lecaiWindow={"startDate": "2026-12-29", "endDate": "2027-01-04"})
        next_run = plan({"run": self.run, **self.live})
        collect = next(t for t in next_run["tasks"] if t["id"] == "attendance/collect")
        self.assertEqual([d["day"] for d in collect["pendingStoreDays"]], dates[1:] + ["2027-01-04"])

    def test_resume_only_same_verified_file_after_recovery(self):
        self.fixture()
        batch = self.manifest["batches"][-1]
        base = {**self.live, "run": self.run, "manifestPath": self.manifest_path,
                "attendanceManifest": self.manifest_path, "sourceHash": batch["sourceHash"]}
        prepared = intent(base)
        original = {**prepared["intent"], "runId": "r"}
        key = "attendance/" + batch["day"] + "/" + batch["storeIds"][0]
        for state, receipt, allowed in [
            ("failed", {"state": "failed", "evidence": "request_rejected"}, True),
            ("intent", None, True), ("intent", {"state": "unknown"}, False),
            ("unknown", None, False), ("failed", {"state": "failed", "evidence": "transport_unknown"}, False),
        ]:
            with self.subTest(state=state, receipt=receipt):
                action = {**original, "state": state, "receipt": receipt}
                args = {**base, "attendanceActions": [action]}
                task = next(t for t in plan(args)["tasks"] if t["id"] == key)
                if allowed:
                    self.assertEqual(task["resumeActionId"], original["actionId"])
                    self.assertEqual(task["state"], "pending")
                    self.assertEqual(task["dependsOn"], [])
                    self.assertEqual(intent(args), prepared)
                    with self.assertRaisesRegex(ValueError, "Reconcile"):
                        intent({**args, "run": {**self.run, "leaseLost": True}})
                    action["identity"] = {**action["identity"], "sourceHash": "a" * 64}
                    action["actionId"] = action_id("r", action["identity"])
                    self.assertIn(key, plan(args)["blocked"])
                else:
                    self.assertEqual(task["state"], "blocked")
                with self.assertRaisesRegex(ValueError, "Reconcile"):
                    intent(args)

    def test_selected_dependency_and_readiness_do_not_change_legacy_requirements(self):
        options = {"sourceRevision": "a" * 40, "sourceSkillsRoot": ROOT / "skills",
                   "destinationRoot": self.root / "skills", "selected": ["meituan-daily-ingestion"]}
        self.assertNotIn(DOWNLOAD.name, install(options)["skillHashes"])
        upgraded = install({**options, "lecaiEnabled": True})
        self.assertEqual(upgraded["installed"], [DOWNLOAD.name])
        self.assertFalse(upgraded["tasksCreated"])
        value = {"workflowType": "meituan-daily-ingestion", "checkedAt": "2027-01-04T08:00:00+08:00",
                 "host": "workbuddy", "checks": {}}
        value["checks"] = {x["capability"]: {"status": "ready"} for x in readiness(value)["checks"]}
        self.assertNotIn("lecai", value["checks"])
        value["checks"]["lecai"] = {"status": "needs_login"}
        checked = readiness({**value, "lecaiEnabled": True})
        self.assertTrue(checked["localReady"])
        self.assertEqual(checked["checks"][-1]["status"], "needs_login")

    def test_local_workforce_reports_are_excluded_from_wecom(self):
        report = self.root / "runs/report.html"
        report.parent.mkdir()
        report.write_text('<meta name="smedc-local-only" content="labor-efficiency">')
        with self.assertRaisesRegex(ValueError, "excluded"):
            report_file(self.root, {"reportPath": report})
