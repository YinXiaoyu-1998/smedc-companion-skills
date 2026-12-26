"""Offline tests for the DSH daily control plane (05a) and business readback."""

from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from dsh.daily import cleanup, inputs, journal, plan as plan_mod, readback, validate, workspace, zero
from dsh.daily.budget import Budget
from dsh.daily.util import DailyError
from dsh.tests import business_fixture, daily_fixture

ROOT = Path(__file__).resolve().parents[2]
SCOPE = "business"
DAY = "2026-12-27"


def frozen_doc(**kwargs):
    return inputs.validate(daily_fixture.draft(**kwargs))


def only_business(**kwargs):
    return frozen_doc(datasets=["business"], weekly=None, **kwargs)


class InputAndPlanTests(unittest.TestCase):
    def test_dynamic_denominator_and_weekly_states(self):
        due = plan_mod.build(frozen_doc())
        self.assertEqual(due["counts"]["scopes"], 78)
        self.assertEqual(due["counts"]["ready"], 78)
        by_dataset = {}
        for item in due["items"]:
            by_dataset[item["dataset"]] = by_dataset.get(item["dataset"], 0) + 1
        self.assertEqual(by_dataset["business"], 1)
        self.assertEqual(by_dataset["item_sales"], 12)
        self.assertEqual(by_dataset["coupon_redemptions"], 24)
        self.assertEqual(by_dataset["coupon_redemptions_partial"], 12)
        self.assertEqual(by_dataset["store_dish_catalog"], 12)
        self.assertEqual(by_dataset["store_cost_cards"], 12)
        self.assertEqual(len(by_dataset), 11)
        self.assertNotIn("upload", {s for i in due["items"] for s in i["states"]})
        self.assertEqual(due["outOfScopeStages"], ["upload", "verify_published", "cleanup_confirmed_files"])

        confirmed = plan_mod.build(frozen_doc(weekly="confirmed"))
        self.assertEqual(confirmed["counts"]["ready"], 54)
        self.assertEqual(confirmed["counts"]["weeklySkipped"], 24)
        self.assertTrue(all(i["planState"] == "skipped_weekly_confirmed"
                            for i in confirmed["items"] if i["weeklyUpdate"]))
        pending = plan_mod.build(frozen_doc(weekly="pending"))
        self.assertEqual(pending["counts"]["weeklyPending"], 24)
        # Missing weekly readback blocks only the weekly scopes; it is never
        # treated as "due" and never crashes on a None weeklyUpdate.
        missing = plan_mod.build(inputs.validate(daily_fixture.draft(weekly=None)))
        self.assertEqual(missing["counts"]["blocked"], 24)
        self.assertEqual(missing["counts"]["ready"], 54)

    def test_optional_erp_identifier_does_not_allow_ambiguous_sources(self):
        draft = daily_fixture.draft()
        mappings = draft["integration"]["storeMappings"]
        for row in mappings:
            del row["source"]["sourceStoreId"]
        self.assertEqual(plan_mod.build(inputs.validate(draft))["counts"]["readyWithAdapter"], 78)
        mappings[1]["source"]["sourceStoreName"] = mappings[0]["source"]["sourceStoreName"]
        with self.assertRaisesRegex(DailyError, "store_mapping_not_unique"):
            inputs.validate(draft)

    def test_scope_count_is_not_a_constant(self):
        small = plan_mod.build(frozen_doc(stores=5))
        self.assertEqual(small["counts"]["scopes"], 36)
        self.assertNotEqual(small["counts"]["scopes"], 78)

    def test_input_versions_are_required_and_digest_is_bound(self):
        doc = daily_fixture.draft()
        for field in ("configurationVersion", "integrationVersion"):
            bad = deepcopy(doc)
            bad.pop(field)
            with self.assertRaises(DailyError) as ctx:
                inputs.validate(bad)
            self.assertEqual(ctx.exception.code, (field == "configurationVersion" and "configuration_version_missing")
                             or "integration_version_missing")
        bad = deepcopy(doc)
        bad["workflowType"] = "meituan-review-operations"
        with self.assertRaises(DailyError):
            inputs.validate(bad)
        frozen = inputs.validate(doc)
        self.assertEqual(inputs.check_frozen(frozen)["frozenDigest"], frozen["frozenDigest"])
        tampered = deepcopy(frozen)
        tampered["snapshot"]["configuration"]["storeNames"].pop()
        with self.assertRaises(DailyError):
            inputs.check_frozen(tampered)

    def test_wecom_notification_is_accepted_but_never_used_and_non_erp_mapping_is_ignored(self):
        doc = daily_fixture.draft()
        self.assertTrue(doc["configuration"]["wecomNotification"]["enabled"] is False)
        doc["configuration"]["wecomNotification"] = {"enabled": True, "targets": ["synthetic-chat"]}
        doc["integration"]["sourceAccounts"].append({
            "product": "meituan_reviews", "accountRef": "review", "displayName": "合成评价",
            "sourceEnterpriseName": "合成企业"})
        doc["integration"]["storeMappings"].append({
            "storeName": "不相关评价店",
            "source": {"product": "meituan_reviews", "channel": "meituan", "accountRef": "review",
                       "sourceStoreId": "poi-1", "sourceStoreName": "评价来源店"}})
        frozen = inputs.validate(doc)
        plan = plan_mod.build(frozen)
        business = next(i for i in plan["items"] if i["scopeId"] == "business")
        self.assertEqual(business["adapterScope"]["sourceStoreNames"],
                         [m["source"]["sourceStoreName"] for m in doc["integration"]["storeMappings"]
                          if m["source"]["product"] == "meituan_erp"])
        self.assertNotIn("评价来源店", business["adapterScope"]["sourceStoreNames"])
        # No delivery/email action exists in the local plan or its item states.
        self.assertNotIn("wecom", json.dumps(plan).lower())
        self.assertNotIn("email", json.dumps(plan).lower())

    def test_non_erp_only_extra_store_is_not_part_of_projection(self):
        doc = daily_fixture.draft(stores=2)
        doc["integration"]["storeMappings"].append({
            "storeName": "仅评价店", "source": {"product": "meituan_reviews", "channel": "dianping",
                "accountRef": "x", "sourceStoreId": "p", "sourceStoreName": "x"}})
        # accountRef x is not a meituan_erp account: the non-ERP mapping must not need it.
        frozen = inputs.validate(doc)
        self.assertEqual(plan_mod.build(frozen)["counts"]["scopes"], 18)


class ReadbackTests(unittest.TestCase):
    def setUp(self):
        self.frozen = only_business()
        self.plan = plan_mod.build(self.frozen)
        self.item = next(i for i in self.plan["items"] if i["scopeId"] == SCOPE)
        self.baseline = daily_fixture.business_baseline(DAY)
        self.expected = readback.expectation(self.frozen, self.item, self.baseline)
        self.good = {
            "page": "自助营业取数", "plan": "全量数据",
            "date": {"start": DAY, "end": DAY},
            "stores": [{"id": f"s-{i}", "name": n} for i, n in enumerate(self.baseline["stores"])],
            "fields": list(self.baseline["headers"]),
            "filters": {"退单状态": "全部", "订单分类": "全部", "订单来源": "全部"},
            "loading": False, "queryCompleted": True, "resultCount": self.baseline["rows"],
        }

    def test_complete_readback_can_export(self):
        out = readback.evaluate(self.expected, self.good)
        self.assertTrue(out["ok"], out["codes"])
        self.assertTrue(out["readyToExport"])
        self.assertFalse(out["zeroCandidate"])

    def test_ten_store_shortfall_and_missing_column_are_rejected(self):
        short = deepcopy(self.good); short["stores"] = short["stores"][:10]
        out = readback.evaluate(self.expected, short)
        self.assertIn("MISSING_STORE", out["codes"]); self.assertEqual(out["missingStores"], 2)
        self.assertFalse(out["readyToExport"])
        missing = deepcopy(self.good); missing["fields"] = missing["fields"][:-1]
        out = readback.evaluate(self.expected, missing)
        self.assertIn("MISSING_METRIC", out["codes"]); self.assertEqual(out["missingMetrics"], 1)
        self.assertFalse(out["readyToExport"])

    def test_both_dates_and_ambiguous_duplicate_ids_are_checked(self):
        wrong = deepcopy(self.good); wrong["date"] = {"start": DAY, "end": "2026-12-26"}
        self.assertIn("DATE_MISMATCH", readback.evaluate(self.expected, wrong)["codes"])
        reset = deepcopy(self.good); reset["date"] = {"start": "2025-01-17", "end": "2025-01-17"}
        self.assertIn("DATE_MISMATCH", readback.evaluate(self.expected, reset)["codes"])
        dup = deepcopy(self.good); dup["stores"][1]["id"] = dup["stores"][0]["id"]
        self.assertIn("AMBIGUOUS_STORE", readback.evaluate(self.expected, dup)["codes"])

    def test_loading_zero_and_filter_shortcut(self):
        loading = deepcopy(self.good); loading["loading"] = True
        self.assertIn("QUERY_NOT_COMPLETE", readback.evaluate(self.expected, loading)["codes"])
        zeroed = deepcopy(self.good); zeroed["resultCount"] = 0
        out = readback.evaluate(self.expected, zeroed)
        self.assertTrue(out["ok"]); self.assertTrue(out["zeroCandidate"]); self.assertFalse(out["readyToExport"])
        filtered = deepcopy(self.good); filtered["filters"]["订单来源"] = "外卖"
        self.assertIn("FILTER_MISMATCH", readback.evaluate(self.expected, filtered)["codes"])

    def test_wrong_plan_count_mismatch_and_extra_store(self):
        wrong = deepcopy(self.good); wrong["plan"] = "其他方案"
        self.assertIn("PLAN_MISMATCH", readback.evaluate(self.expected, wrong)["codes"])
        extra = deepcopy(self.good); extra["stores"].append({"id": "s-x", "name": "额外店"})
        self.assertIn("EXTRA_STORE", readback.evaluate(self.expected, extra)["codes"])
        count = deepcopy(self.good); count["resultCount"] += 1
        self.assertIn("COUNT_MISMATCH", readback.evaluate(self.expected, count)["codes"])

    def test_zero_evidence_must_bind_scope_time_and_query(self):
        observed = "2026-12-28T09:30:00+08:00"
        ev = zero.build(self.frozen, self.item, observed_at=observed, query_hash="a" * 64)
        self.assertEqual(zero.check(self.frozen, self.item, ev), [])
        for bad in ({**ev, "rowCount": 1}, {**ev, "complete": False}, {**ev, "observedAt": "2026-12-28T09:30:00"},
                    {**ev, "observedAt": "2026-12-27T09:30:00+08:00"}, {**ev, "storeNames": ["别店"]}):
            self.assertTrue(zero.check(self.frozen, self.item, bad))
        with self.assertRaises(DailyError):
            zero.build(self.frozen, self.item, observed_at=observed, query_hash="a" * 64, row_count=1)
        weekly_item = next(i for i in plan_mod.build(frozen_doc(weekly="due"))["items"]
                           if i["dataset"] == "store_dish_catalog")
        with self.assertRaises(DailyError):
            zero.build(self.frozen, weekly_item, observed_at=observed, query_hash="a" * 64)


class WorkspaceJournalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.private = Path(temp.name).resolve()
        self.private.chmod(0o700)
        self.frozen = only_business()
        self.plan = plan_mod.build(self.frozen)

    def make_run(self, frozen=None, plan=None, now=1000.0, budget=3000):
        frozen = frozen or self.frozen
        return workspace.init_run(self.private, ROOT, frozen, plan or self.plan,
                                  budget_seconds=budget, now=now)

    def test_workspace_mismatch_private_root_and_resume(self):
        ws = workspace.verify_workspace(ROOT, cwd=os.getcwd())
        self.assertEqual(Path(ws["workspace"]), ROOT)
        with self.assertRaises(DailyError):
            workspace.verify_workspace(ROOT / "dsh", cwd=os.getcwd())
        inside = ROOT / "dsh" / "_not_created"
        with self.assertRaises(DailyError):
            workspace.check_private_root(ROOT, ROOT)
        created = self.make_run()
        run_dir = Path(created["runDir"])
        with workspace.run_lock(run_dir):
            journal.init_items(run_dir, self.plan, 1000.0)
        again = self.make_run()
        self.assertFalse(again["created"]); self.assertEqual(again["runDir"], str(run_dir))
        # A different frozen input makes a different run, never overwrites.
        other = inputs.validate({**daily_fixture.draft(datasets=["business"], weekly=None),
                                 "runId": "another-run"})
        second = self.make_run(frozen=other, plan=plan_mod.build(other))
        self.assertTrue(second["created"]); self.assertNotEqual(second["runDir"], str(run_dir))
        self.assertEqual((run_dir.stat().st_mode & 0o777), 0o700)
        for sub in workspace.SUBDIRS:
            self.assertEqual(((run_dir / sub).stat().st_mode & 0o777), 0o700)

    def test_journal_transitions_block_redispatch_and_keep_unknown(self):
        created = self.make_run()
        run_dir = Path(created["runDir"])
        journal.init_items(run_dir, self.plan, 1000.0)
        with workspace.run_lock(run_dir):
            record = journal.begin(run_dir, SCOPE, now=1010.0)
            self.assertEqual(record["state"], "in_progress")
            journal.register_export(run_dir, SCOPE, export_id="export-1", now=1011.0)
            self.assertEqual(journal.load_item(run_dir, SCOPE)["exportId"], "export-1")
            with self.assertRaises(DailyError) as ctx:
                journal.register_export(run_dir, SCOPE, export_id="export-2", now=1012.0)
            self.assertEqual(ctx.exception.code, "dispatch_already_recorded")
            journal.unknown(run_dir, SCOPE, now=1013.0, reason="response lost")
            with self.assertRaises(DailyError) as ctx:
                journal.begin(run_dir, SCOPE, now=1014.0)
            self.assertEqual(ctx.exception.code, "reconcile_before_any_new_click")
            evidence = {"ok": True, "sha256": "b" * 64, "bytes": 10}
            journal.record_verification(run_dir, SCOPE, now=1015.0, evidence=evidence)
            with self.assertRaises(DailyError) as ctx:
                journal.begin(run_dir, SCOPE, now=1016.0)
            self.assertEqual(ctx.exception.code, "item_already_terminal")
        summary = journal.summarize(run_dir, self.plan)
        self.assertTrue(summary["balanced"]); self.assertEqual(summary["counts"]["verified"], 1)

    def test_summary_buckets_blocked_and_independent_scopes(self):
        plan = plan_mod.build(frozen_doc())
        created = self.make_run(plan=plan)
        run_dir = Path(created["runDir"])
        journal.init_items(run_dir, plan, 1000.0)
        self.assertEqual(journal.summarize(run_dir, plan)["counts"]["not_started"], 78)
        journal.block(run_dir, SCOPE, now=1001.0, code="test", reason="blocked on purpose")
        summary = journal.summarize(run_dir, plan)
        self.assertEqual(summary["counts"]["blocked"], 1)
        # Another independent scope still starts after one is blocked.
        order = [i["scopeId"] for i in plan["items"] if i["planState"] == "ready"]
        journal.begin(run_dir, order[1], now=1002.0)
        self.assertEqual(journal.load_item(run_dir, order[1])["state"], "in_progress")

    def test_budget_guard_blocks_after_deadline_but_reads_still_allowed(self):
        created = self.make_run(budget=10)
        doc = created["run"]
        expired = Budget(doc, wall=lambda: 1000.0 + 11, monotonic=lambda: 0.0)
        self.assertFalse(expired.allowed())
        with self.assertRaises(DailyError) as ctx:
            expired.require_input()
        self.assertTrue(ctx.exception.code.startswith("budget_expired"))
        live = Budget(doc, wall=lambda: 1000.0, monotonic=lambda: 0.0)
        self.assertTrue(live.allowed())
        # read JSON still works after expiration; verification is allowed
        journal.init_items(Path(created["runDir"]), self.plan, 1000.0)
        self.assertEqual(journal.load_item(created["runDir"], SCOPE)["state"], "not_started")


class BusinessValidationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name).resolve()
        self.frozen = only_business()
        self.plan = plan_mod.build(self.frozen)
        self.item = next(i for i in self.plan["items"] if i["scopeId"] == SCOPE)
        self.baseline = daily_fixture.business_baseline(DAY)

    def book(self, variant, name):
        path = self.dir / name
        business_fixture.write_book(path, self.baseline, variant)
        return path

    def test_complete_original_passes_and_bad_ones_have_codes(self):
        good = validate.verify_business(self.frozen, self.item, self.book("complete", "good.xlsx"), self.baseline)
        self.assertTrue(good["ok"], good["codes"])
        self.assertEqual(good["scopeHash"], self.item["scopeHash"])
        for variant, code in (("missing-stores", "STORE_SET_MISMATCH"),
                              ("missing-column", "MISSING_COLUMN"),
                              ("empty", "EMPTY_REPORT"),
                              ("duplicate", "DUPLICATE_ROW")):
            bad = validate.verify_business(self.frozen, self.item,
                                           self.book(variant, variant + ".xlsx"), self.baseline)
            self.assertFalse(bad["ok"]); self.assertIn(code, bad["codes"])
            self.assertFalse(bad.get("ok", False))

    def test_baseline_must_describe_frozen_date_and_stores(self):
        wrong_date = dict(self.baseline); wrong_date["date"] = "2026-12-26"
        out = validate.verify_business(self.frozen, self.item, self.book("complete", "good2.xlsx"), wrong_date)
        self.assertFalse(out["ok"]); self.assertIn("BASELINE_DATE_MISMATCH", out["codes"])


class CleanupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.private = Path(temp.name).resolve()
        self.private.chmod(0o700)
        self.frozen = only_business()
        self.plan = plan_mod.build(self.frozen)
        self.created = workspace.init_run(self.private, ROOT, self.frozen, self.plan,
                                          budget_seconds=30000, now=1000.0)
        self.run_dir = Path(self.created["runDir"])
        journal.init_items(self.run_dir, self.plan, 1000.0)

    def xlsx(self, name="report.xlsx"):
        path = self.run_dir / "incoming" / name
        business_fixture.write_book(path, daily_fixture.business_baseline(DAY), "complete")
        return path

    def verify(self, path):
        journal.begin(self.run_dir, SCOPE, now=1001.0)
        journal.register_export(self.run_dir, SCOPE, export_id="export-1", now=1002.0)
        receipt = cleanup.accept_capture(self.run_dir, SCOPE, path, path.name)
        evidence = {"ok": True, "sha256": receipt["sha256"], "bytes": receipt["bytes"]}
        journal.record_verification(self.run_dir, SCOPE, now=1003.0, evidence=evidence)
        return receipt

    def test_cleanup_requires_confirmation_and_only_removes_verified_incoming(self):
        path = self.xlsx()
        cleanup.accept_capture(self.run_dir, SCOPE, path, path.name)
        journal.begin(self.run_dir, SCOPE, now=1001.0)
        with self.assertRaises(DailyError):
            cleanup.cleanup(self.run_dir, confirmed=False)
        kept = cleanup.cleanup(self.run_dir, confirmed=True)
        self.assertTrue(path.exists()); self.assertTrue(any(k["reason"] == "not_verified" for k in kept["kept"]))
        journal.block(self.run_dir, SCOPE, now=1002.0, code="paused", reason="test")
        # A fresh scope is easier: reset fixture directory is not worth it; just use another view.
        # accept_capture/verified was not recorded above, so cleanup is still refused.
        self.assertEqual(len(kept["removed"]), 0)

    def test_reject_destination_escape_and_retain_when_verified_copy_changes(self):
        source = self.xlsx()
        with self.assertRaisesRegex(DailyError, "unsafe_filename"):
            cleanup.accept_capture(self.run_dir, SCOPE, source, str(self.private / "escape.xlsx"))
        self.verify(source)
        (self.run_dir / "verified" / "business" / source.name).write_bytes(b"changed")
        self.assertEqual(cleanup.cleanup(self.run_dir, confirmed=True)["removedCount"], 0)
        self.assertTrue(source.exists())

    def test_successful_verify_then_cleanup_keeps_verified_original(self):
        path = self.xlsx()
        self.verify(path)
        before = cleanup.disk_report(self.run_dir)
        out = cleanup.cleanup(self.run_dir, confirmed=True)
        self.assertEqual(out["removedCount"], 1)
        self.assertFalse(path.exists())
        self.assertTrue((self.run_dir / "verified" / "business" / path.name).exists())
        self.assertEqual(out["after"]["count"], before["count"] - 1)
        # second cleanup is a no-op
        again = cleanup.cleanup(self.run_dir, confirmed=True)
        self.assertEqual(again["removedCount"], 0)

    def test_wrong_directory_is_rejected_and_cross_round_same_name_is_isolated(self):
        other = self.private / "Downloads"
        other.mkdir(mode=0o700)
        p = other / "report.xlsx"
        business_fixture.write_book(p, daily_fixture.business_baseline(DAY), "complete")
        with self.assertRaises(DailyError) as ctx:
            cleanup.accept_capture(self.run_dir, SCOPE, p, p.name)
        self.assertEqual(ctx.exception.code, "capture_outside_run")

        # second round: same filename, own directory, distinct content
        doc2 = deepcopy(daily_fixture.draft(datasets=["business"], weekly=None))
        doc2["runId"] = "synthetic-run-other"
        frozen2 = inputs.validate(doc2)
        plan2 = plan_mod.build(frozen2)
        second = workspace.init_run(self.private, ROOT, frozen2, plan2, budget_seconds=30000, now=2000.0)
        run2 = Path(second["runDir"]); journal.init_items(run2, plan2, 2000.0)
        p1 = self.xlsx("same.xlsx")
        p2 = run2 / "incoming" / "same.xlsx"
        business_fixture.write_book(p2, daily_fixture.business_baseline(DAY), "complete")
        r1 = cleanup.accept_capture(self.run_dir, SCOPE, p1, "same.xlsx")
        r2 = cleanup.accept_capture(run2, SCOPE, p2, "same.xlsx")
        self.assertNotEqual(self.run_dir, run2)
        self.assertTrue((self.run_dir / "verified" / "business" / "same.xlsx").exists())
        self.assertTrue((run2 / "verified" / "business" / "same.xlsx").exists())
        # put a new-round name in the old run's incoming: it is foreign to that run
        stray = run2 / "incoming" / "foreign.xlsx"
        business_fixture.write_book(stray, daily_fixture.business_baseline(DAY), "complete")
        with self.assertRaises(DailyError):
            cleanup.accept_capture(self.run_dir, SCOPE, stray, "foreign.xlsx")

    def test_stray_file_requires_full_proof_and_is_cleaned_safely(self):
        directory = self.private / "Downloads"
        directory.mkdir(mode=0o700)
        old = directory / "same-name-old.xlsx"; old.write_bytes(b"older")
        before = cleanup.directory_listing(directory)
        source = directory / "meituan_business.xlsx"
        business_fixture.write_book(source, daily_fixture.business_baseline(DAY), "complete")
        os.utime(source, (1150.0, 1150.0))
        after = cleanup.directory_listing(directory)
        sha = __import__("hashlib").sha256(source.read_bytes()).hexdigest()
        proof = {"directory": str(directory), "before": before, "after": after,
                 "window": {"startedAt": 1100.0, "finishedAt": 1200.0},
                 "target": {"browser": "chrome", "window": "w", "scope": self.plan["items"][0]["scopeHash"]},
                 "exclusive": True}
        with self.assertRaises(DailyError):
            cleanup.adopt_stray(self.run_dir, SCOPE, source, source.name, expected_sha256=sha,
                                proof={**proof, "exclusive": False})
        self.assertTrue(source.exists())
        receipt = cleanup.adopt_stray(self.run_dir, SCOPE, source, source.name,
                                      expected_sha256=sha, proof=proof)
        self.assertEqual(receipt["sha256"], sha)
        self.assertTrue(old.exists())  # pre-existing same-name-ish file untouched
        self.assertTrue((self.run_dir / "verified" / "business" / source.name).exists())
        journal.begin(self.run_dir, SCOPE, now=1201.0)
        journal.record_verification(self.run_dir, SCOPE, now=1202.0,
                                    evidence={"ok": True, "sha256": sha, "bytes": source.stat().st_size})
        out = cleanup.cleanup(self.run_dir, confirmed=True)
        self.assertEqual(out["removedCount"], 1)  # only the proved stray original
        self.assertFalse(source.exists()); self.assertTrue(old.exists())


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name).resolve()
        self.dir.chmod(0o700)
        self.private = self.dir / "private"; self.private.mkdir(mode=0o700)
        self.draft = self.dir / "draft.json"
        daily_fixture.write_json(self.draft, daily_fixture.draft(datasets=["business"], weekly=None))
        self.env = os.environ | {"PYTHONPATH": str(ROOT)}

    def cli(self, *args):
        completed = subprocess.run(
            [sys.executable, "-m", "dsh.daily", *args], cwd=ROOT, capture_output=True,
            text=True, env=self.env, timeout=120)
        payload = json.loads(completed.stdout.strip().splitlines()[-1]) if completed.stdout.strip() else {}
        return completed.returncode, payload, completed.stderr

    def test_preflight_reads_host_capabilities_and_stops_when_locked(self):
        caps = {"capabilities": {"platform": "macos", "sessionLocked": False,
                                 "permissions": {"accessibility": True, "screenRecording": True},
                                 "systemInput": True, "browser": False, "keyboard": ["app"], "methods": []},
                "apps": [{"id": "com.google.Chrome", "displayName": "Google Chrome", "isRunning": True}]}
        path = self.dir / "caps.json"; path.write_text(json.dumps(caps), encoding="utf-8")
        code, payload, err = self.cli("preflight", "--workspace", str(ROOT), "--private-root",
                                      str(self.private), "--host-caps", str(path))
        self.assertEqual(code, 0, (payload, err)); self.assertTrue(payload["ok"])
        caps["capabilities"]["sessionLocked"] = True
        path.write_text(json.dumps(caps), encoding="utf-8")
        code, payload, _ = self.cli("preflight", "--workspace", str(ROOT), "--private-root",
                                    str(self.private), "--host-caps", str(path))
        self.assertEqual(code, 2); self.assertFalse(payload["ok"])
        self.assertTrue(any("session_locked" in p for p in payload["problems"]))

    def test_plan_tampering_and_pending_or_closed_scopes_cannot_begin(self):
        draft = daily_fixture.draft(weekly="pending")
        daily_fixture.write_json(self.draft, draft)
        _, result, _ = self.cli("init", "--workspace", str(ROOT), "--private-root", str(self.private),
                                "--input", str(self.draft))
        path = Path(result["runDir"])
        plan = json.loads((path / "plan.json").read_text())
        item = next(i for i in plan["items"] if i["dataset"] == "store_cost_cards")
        self.assertEqual(self.cli("begin", "--run-dir", path, "--scope", item["scopeId"])[0], 2)
        self.assertEqual(self.cli("close", "--run-dir", path)[0], 0)
        self.assertEqual(self.cli("begin", "--run-dir", path, "--scope", SCOPE)[0], 2)
        item["local"] = True
        daily_fixture.write_json(path / "plan.json", plan)
        self.assertEqual(self.cli("status", "--run-dir", path)[0], 2)

    def test_business_cli_happy_path_and_rejections(self):
        from dsh.tests.test_primary_verify import base_observation, add_file
        code, out, err = self.cli("init", "--workspace", str(ROOT), "--private-root", str(self.private),
                                  "--input", str(self.draft), "--budget-seconds", "3600")
        self.assertEqual(code, 0, (out, err)); self.assertEqual(out["counts"]["scopes"], 1)
        run = out["runDir"]
        code, _, _ = self.cli("begin", "--run-dir", run, "--scope", SCOPE); self.assertEqual(code, 0)
        baseline = daily_fixture.business_baseline(DAY)
        def confirm_query(directory):
            query = {"page": "自助营业取数", "plan": "全量数据", "date": DAY,
                     "stores": [{"name": n} for n in baseline["stores"]],
                     "fields": baseline["headers"], "filters": readback.BUSINESS_FILTERS,
                     "loading": False, "queryCompleted": True, "resultCount": baseline["rows"]}
            self.assertEqual(self.cli("readback", "--run-dir", directory, "--scope", SCOPE,
                "--input", daily_fixture.write_json(self.dir / "query.json", query),
                "--expect", daily_fixture.write_json(self.dir / "baseline.json", baseline))[0], 0)
        self.assertEqual(self.cli("dispatch", "--run-dir", run, "--scope", SCOPE,
                                  "--export-id", "too-early")[0], 2)
        confirm_query(run)
        code, out, _ = self.cli("dispatch", "--run-dir", run, "--scope", SCOPE, "--export-id", "export-1")
        self.assertEqual(code, 0); self.assertEqual(out["state"], "awaiting_download")
        # second dispatch must be refused before a new click
        code, out, _ = self.cli("dispatch", "--run-dir", run, "--scope", SCOPE, "--export-id", "export-2")
        self.assertEqual(code, 2); self.assertFalse(out["ok"])

        source = Path(run) / "incoming" / "business.xlsx"
        business_fixture.write_book(source, daily_fixture.business_baseline(DAY), "complete")
        code, out, err = self.cli("capture", "--run-dir", run, "--scope", SCOPE,
                                  "--source", str(source), "--filename", "business.xlsx")
        self.assertEqual(code, 0, (out, err))
        baseline = daily_fixture.business_baseline(DAY)
        expect = self.dir / "expect.json"; daily_fixture.write_json(expect, baseline)
        verified = Path(run) / "verified" / "business" / "business.xlsx"
        item = json.loads((Path(run) / "plan.json").read_text())["items"][0]
        obs = base_observation("business", item, baseline["rows"])
        obs.update(exportId="export-1", baseline=baseline)
        daily_fixture.write_json(expect, add_file(obs, verified))
        self.assertEqual(self.cli("verify", "--run-dir", run, "--scope", SCOPE,
                                  "--file", source, "--observation", expect)[0], 2)
        code, out, err = self.cli("verify", "--run-dir", run, "--scope", SCOPE,
                                  "--file", str(verified), "--observation", str(expect))
        self.assertEqual(code, 0, (out, err)); self.assertTrue(out["ok"]); self.assertEqual(out["state"], "verified")
        code, out, _ = self.cli("status", "--run-dir", run)
        self.assertEqual(out["counts"]["verified"], 1); self.assertTrue(out["balanced"])
        code, out, _ = self.cli("cleanup", "--run-dir", run, "--confirmed")
        self.assertEqual(out["removedCount"], 1)
        self.assertFalse(source.exists()); self.assertTrue(verified.exists())

        # Missing column must be rejected and leaves the checkpoint blocked.
        missing = self.dir / "missing.xlsx"
        business_fixture.write_book(missing, baseline, "missing-column")
        bad_run = self.dir / "badrun"
        code, out, _ = self.cli("init", "--workspace", str(ROOT), "--private-root", str(self.private),
                                "--input", str(self.draft)); self.assertEqual(code, 0)
        # The same binding resumes the same run, so use a second input for the negative probe.
        bad_draft = deepcopy(daily_fixture.draft(datasets=["business"], weekly=None)); bad_draft["runId"] = "bad-run"
        bad_input = self.dir / "bad.json"; daily_fixture.write_json(bad_input, bad_draft)
        code, out, err = self.cli("init", "--workspace", str(ROOT), "--private-root", str(self.private),
                                  "--input", str(bad_input)); self.assertEqual(code, 0, (out, err))
        bad_run = out["runDir"]
        self.cli("begin", "--run-dir", bad_run, "--scope", SCOPE)
        confirm_query(bad_run)
        self.cli("dispatch", "--run-dir", bad_run, "--scope", SCOPE, "--export-id", "export-b")
        bsource = Path(bad_run) / "incoming" / "missing.xlsx"; missing.rename(bsource)
        self.cli("capture", "--run-dir", bad_run, "--scope", SCOPE, "--source", str(bsource), "--filename", "missing.xlsx")
        bad_file = Path(bad_run) / "verified" / "business" / "missing.xlsx"
        daily_fixture.write_json(expect, add_file(obs, bad_file))
        self.assertEqual(self.cli("verify", "--run-dir", bad_run, "--scope", SCOPE,
                                  "--file", bad_file, "--observation", expect)[0], 2)
        obs["exportId"] = "export-b"
        daily_fixture.write_json(expect, obs)
        code, out, _ = self.cli("verify", "--run-dir", bad_run, "--scope", SCOPE,
                                "--file", str(bad_file), "--observation", str(expect))
        self.assertEqual(code, 2); self.assertFalse(out["ok"]); self.assertIn("MISSING_COLUMN", out["codes"])
        code, out, _ = self.cli("status", "--run-dir", bad_run)
        self.assertEqual(out["counts"]["blocked"], 1)


if __name__ == "__main__":
    unittest.main()
