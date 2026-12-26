"""Compose the daily checkpoint with the phase-1 download Guard.

Synthetic only: same-second list rows, a late file after cutoff, and a lost
dispatch response.  No browser or service is involved.
"""

from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
import unittest

from dsh.daily import journal, plan as plan_mod, workspace, inputs
from dsh.guard import Guard
from dsh.download import Download, Observation, Target
from dsh.tests import business_fixture, daily_fixture

ROOT = Path(__file__).resolve().parents[2]
SCOPE = "business"
DAY = "2026-12-27"


class FakePort:
    def __init__(self, target):
        self.event = Observation(target, "export", task_ids=("old",))
        self.calls = []
        self.path = None

    def observe(self):
        return self.event

    def capture(self, event, path, wait_seconds):
        self.calls.append(("capture", event.kind, wait_seconds))
        self.path = path
        return True

    def dispatch(self, event, method, deadline, permit):
        self.calls.append(("click", event.kind, method))
        return "dispatched"


class DailyRecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.tmp.chmod(0o700)
        self.frozen = inputs.validate(daily_fixture.draft(datasets=["business"], weekly=None))
        self.plan = plan_mod.build(self.frozen)
        self.item = self.plan["items"][0]
        self.now = [1000.0]
        self.clock = lambda: self.now[0]

    def test_same_second_conflict_then_unique_inventory_then_late_completion(self):
        root = self.tmp / "download-root"
        root.mkdir(mode=0o700)
        target = Target("chrome-observation", "window-1", self.item["scopeHash"])
        port = FakePort(target)
        download = Download(root, target, "business.xlsx", 1600, clock=self.clock)
        guard = Guard(1600, lambda: True, wall=self.clock, monotonic=self.clock)
        host = FakePort(target)
        with guard:
            bounded = guard.wrap(host)
            self.now[0] = 1000.75
            self.assertEqual(download.step(bounded), "waiting")
            for ids in (None, ("old",), ("old", "new", "other")):
                host.event = Observation(target, "ready", task="new", created=1000, task_ids=ids)
                with self.assertRaisesRegex(ValueError, "unbound_task"):
                    download.step(bounded)
            host.event = Observation(target, "ready", task="new", created=1000,
                                     task_ids=("old", "new"))
            self.assertEqual(download.step(bounded), "waiting")
            # The native panel is bound to the exact window/panel before input.
            host.event = Observation(target, "save", task="new", created=1000, panel="native")
            self.assertEqual(download.step(bounded), "waiting")
            # A file arriving after the deadline is still verified read-only.
            self.now[0] = 1700
            self.assertFalse(guard.allowed())
            business_fixture.write_book(host.path, daily_fixture.business_baseline(DAY), "complete")
            host.event = Observation(target, "complete", task="new", created=1000)
            receipt = download.step(bounded)
            self.assertEqual(receipt["sha256"], __import__("hashlib").sha256(
                download.dest.read_bytes()).hexdigest())
            self.assertEqual(sum(1 for call in host.calls if call[0] == "click"), 3)
        # No input was dispatched after expiry.
        self.assertEqual(guard.reason, "deadline")

    def test_lost_dispatch_is_unknown_on_restart_and_never_reclicked(self):
        root = self.tmp / "download-root2"
        root.mkdir(mode=0o700)
        target = Target("chrome-observation", "window-1", "scope-fingerprint")
        port = FakePort(target)
        download = Download(root, target, "business.xlsx", 3000, clock=self.clock)
        guard = Guard(3000, lambda: True, wall=self.clock, monotonic=self.clock)
        attempts = {"n": 0}
        with guard:
            wrapped = guard.wrap(port)
            original = port.dispatch
            def lost(*_args):
                attempts["n"] += 1
                raise ConnectionError("receipt lost")
            port.dispatch = lost
            with self.assertRaises(ConnectionError):
                download.step(wrapped)
            port.dispatch = original
            # Restart resolves to unknown; the dispatch counter did not increase.
            self.assertEqual(download.step(wrapped), "unknown")
        self.assertEqual(attempts["n"], 1)

    def test_checkpoint_write_ahead_blocks_a_second_dispatch(self):
        private = self.tmp / "private"
        private.mkdir(mode=0o700)
        created = workspace.init_run(private, ROOT, self.frozen, self.plan,
                                     budget_seconds=4000, now=1000.0)
        run_dir = Path(created["runDir"])
        journal.init_items(run_dir, self.plan, 1000.0)
        journal.begin(run_dir, SCOPE, now=1010.0)
        journal.register_export(run_dir, SCOPE, export_id="attempt-1", now=1011.0)
        # Crash after the write-ahead: state is awaiting_download with the ID recorded.
        record = journal.load_item(run_dir, SCOPE)
        self.assertEqual(record["state"], "awaiting_download")
        self.assertEqual(record["exportId"], "attempt-1")
        with self.assertRaises(Exception) as ctx:
            journal.begin(run_dir, SCOPE, now=1012.0)
        self.assertIn("reconcile", str(ctx.exception).lower() + ctx.exception.code)
        # The only allowed follow-up is readback/reconciliation, never a new click.
        evidence = {"ok": True, "sha256": "c" * 64, "bytes": 1}
        journal.unknown(run_dir, SCOPE, now=1013.0, reason="dispatch response lost")
        journal.record_verification(run_dir, SCOPE, now=1014.0, evidence=evidence)
        self.assertEqual(journal.load_item(run_dir, SCOPE)["state"], "verified")


if __name__ == "__main__":
    unittest.main()
