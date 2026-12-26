"""End-to-end local evidence tests without touching real files or services."""
import tempfile
import unittest
from pathlib import Path

from dsh.daily import cleanup, journal, menu_sources, plan, reconcile, workspace
from dsh.daily.util import DailyError, read_json
from dsh.tests.test_menu_sources import DAY, ITEM_FILTERS, frozen_for, item_sales_book, observation


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.frozen = frozen_for(["item_sales"])
        self.plan = plan.build(self.frozen)
        self.item = self.plan["items"][0]
        self.scope = self.item["scopeId"]
        self.run = Path(workspace.init_run(Path(tmp.name).resolve(), Path.cwd(),
                                           self.frozen, self.plan)["runDir"])
        journal.init_items(self.run, self.plan, 100)
        journal.begin(self.run, self.scope, now=101)

    def observed(self, empty):
        return observation(menu_sources.expected_scope(self.frozen, self.item),
                           title="品项销售明细", filters=ITEM_FILTERS, start=DAY, end=DAY,
                           row_count=0 if empty else 5, empty=empty)

    def verify(self, path, obs):
        return reconcile.verify_scope(self.run, self.frozen, self.plan, self.scope, path, obs)

    def test_zero_proof_is_persisted_and_cannot_be_claimed_after_export(self):
        result = self.verify(None, self.observed(True))
        self.assertEqual(result["state"], "zero")
        proof = read_json(self.run / "evidence" / (result["proof"] + ".json"))
        self.assertEqual(proof["observation"]["page"]["rowCount"], 0)
        self.assertFalse(proof["captured"])
        with self.assertRaises(DailyError):
            journal.begin(self.run, self.scope, now=102)

    def test_unknown_never_replayed_and_wrong_capture_never_counts(self):
        journal.register_export(self.run, self.scope, export_id="local-intent", now=102)
        journal.unknown(self.run, self.scope, now=103, reason="no response")
        with self.assertRaises(DailyError):
            self.verify(None, self.observed(True))
        orig = self.run / "incoming" / "item.xlsx"
        item_sales_book(orig)
        cleanup.accept_capture(self.run, self.scope, orig, orig.name)
        obs = dict(self.observed(False), exportId="local-intent")
        with self.assertRaises(DailyError):
            self.verify(orig, obs)
        file = self.run / "verified" / "item_sales" / orig.name
        self.assertEqual(self.verify(file, obs)["state"], "verified")
        self.assertEqual(cleanup.cleanup(self.run, confirmed=True)["removedCount"], 1)
        self.assertTrue(file.exists())
