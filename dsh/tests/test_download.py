"""All browser events and all exports in this test module are synthetic."""
from dataclasses import replace
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from dsh import download
from dsh.download import Download, Observation, Target, accept_file


def archive(items):
    data = BytesIO()
    with ZipFile(data, "w") as container:
        for name, content in items:
            container.writestr(name, content)
    return data.getvalue()


# Only the download envelope is tested here, not spreadsheet contents.
BOOK = archive([("[Content_Types].xml", "<Types/>"), ("xl/workbook.xml", "<workbook/>"),
                ("xl/worksheets/sheet1.xml", "<worksheet/>")])
SOURCE = Target("browser-1", "window-1", "query-fingerprint")


class FakePort:
    def __init__(self):
        self.event = Observation(SOURCE, "export")
        self.calls = []
        self.outcome = "dispatched"

    def observe(self):
        return self.event

    def capture(self, event, path, wait_seconds):
        self.calls.append(("capture", event.kind, wait_seconds))
        self.path = path
        return True

    def dispatch(self, event, method, deadline, permit):
        if not permit():
            return "stopped"
        self.calls.append(("click", event.kind, method))
        return self.outcome


class DownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.port = FakePort()
        self.now = 100

    def resume(self, filename="report.xlsx", deadline=300):
        return Download(self.root, SOURCE, filename, deadline, clock=lambda: self.now)

    def test_direct_file_and_delivery_resume_without_clicking(self):
        d = self.resume()
        self.assertEqual(d.step(self.port), "waiting")
        self.assertEqual(self.port.calls, [("capture", "export", 45), ("click", "export", "window")])
        self.assertEqual(self.port.path, d.incoming)
        self.port.path.write_bytes(BOOK)
        self.port.event = Observation(SOURCE, "complete")
        receipt = self.resume().step(self.port)
        self.assertEqual(receipt["sha256"], hashlib.sha256(BOOK).hexdigest())
        self.assertEqual(d.dest.read_bytes(), BOOK)
        self.assertEqual(d.dest.stat().st_mode & 0o777, 0o600)
        self.port.event = None  # confirmed proof no longer needs the browser
        self.assertEqual(self.resume().step(self.port), receipt)
        d.dest.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "destination_changed"):
            self.resume().step(self.port)
        self.assertEqual(len(self.port.calls), 2)

    def test_async_row_age_identity_transfer_and_panel(self):
        d = self.resume()
        d.step(self.port)
        self.now += 5
        for t in (85, 120):
            self.port.event = Observation(SOURCE, "ready", task="task", created=t)
            with self.assertRaisesRegex(ValueError, "unbound_task"):
                d.step(self.port)
        event = Observation(SOURCE, "generating", task="task", created=104)
        self.port.event = event
        self.assertEqual(d.step(self.port), "waiting")
        self.port.event = replace(event, kind="ready", task="newer")
        with self.assertRaisesRegex(ValueError, "task_changed"):
            self.resume().step(self.port)
        self.port.event = replace(event, kind="ready")
        self.resume().step(self.port)
        self.assertEqual(self.port.calls[-2:], [("capture", "ready", 45), ("click", "ready", "window")])
        self.port.event = replace(event, kind="save", panel="panel-A")
        self.resume().step(self.port)
        self.assertEqual(self.port.calls[-1], ("click", "save", "window"))
        self.port.event = replace(self.port.event, panel="panel-B")
        with self.assertRaisesRegex(ValueError, "panel_changed"):
            self.resume().step(self.port)
        self.port.event = replace(event, kind="transferring")
        self.port.path.write_bytes(BOOK[:10])
        self.assertEqual(d.step(self.port), "waiting")
        self.assertFalse(d.dest.exists())
        self.port.path.write_bytes(BOOK)
        self.port.event = replace(event, kind="complete")
        self.assertTrue(d.step(self.port)["ok"])
        self.assertEqual(len(self.port.calls), 5)

    def test_closed_wrong_target_or_lost_focus_before_click(self):
        d = self.resume()
        for event in (None, Observation(replace(SOURCE, browser="unrelated"), "export"),
                      Observation(replace(SOURCE, window="other"), "export"),
                      Observation(replace(SOURCE, scope="other"), "export")):
            self.port.event = event
            with self.assertRaisesRegex(ValueError, "window_closed_or_changed"):
                d.step(self.port)
        self.assertEqual(self.port.calls, [])
        with patch.object(self.port, "observe", side_effect=[Observation(SOURCE, "export"), None]):
            with self.assertRaisesRegex(ValueError, "target_changed"):
                d.step(self.port)
        self.assertEqual(self.port.calls, [("capture", "export", 45)])

    def test_only_proven_non_dispatch_allows_input_upgrade(self):
        d = self.resume()
        self.port.outcome = "not_dispatched"
        self.assertEqual(d.step(self.port), "retry_foreground")
        with self.assertRaisesRegex(ValueError, "focus_required"):
            self.resume().step(self.port)
        self.port.event = replace(self.port.event, focused=True)
        self.assertEqual(self.resume().step(self.port), "retry_system")
        with self.assertRaisesRegex(ValueError, "permission_required"):
            d.step(self.port)
        self.port.event = replace(self.port.event, system_authorized=True)
        self.port.outcome = "timeout"
        self.assertEqual(d.step(self.port), "unknown")
        self.assertEqual(self.resume().step(self.port), "unknown")
        self.assertEqual([c[2] for c in self.port.calls if c[0] == "click"],
                         ["window", "foreground", "system"])

    def test_deadline_while_arming_or_while_awaiting_panel_prevents_input(self):
        d = self.resume()
        with patch.object(self.port, "capture", return_value=False):
            with self.assertRaisesRegex(ValueError, "capture_failed"):
                d.step(self.port)

        def expires(*_):
            self.now = 300
            return True

        with patch.object(self.port, "capture", side_effect=expires):
            self.assertEqual(d.step(self.port), "expired")
        self.port.event = Observation(SOURCE, "save", panel="A")
        self.assertEqual(self.resume().step(self.port), "expired")
        self.assertEqual(self.port.calls, [])

    def test_lost_response_and_deadline_reconcile_the_original_only(self):
        d = self.resume()
        with patch.object(self.port, "dispatch", side_effect=ConnectionError):
            with self.assertRaises(ConnectionError):
                d.step(self.port)
        self.assertEqual(self.resume().step(self.port), "unknown")
        with self.assertRaisesRegex(ValueError, "binding_changed"):
            self.resume(deadline=400).step(self.port)
        self.now = 310
        self.port.event = Observation(SOURCE, "ready", task="id", created=110)
        self.assertEqual(d.step(self.port), "expired")
        self.assertEqual(len(self.port.calls), 1)
        self.port.event = replace(self.port.event, kind="complete")
        with self.assertRaisesRegex(ValueError, "download_not_sent"):
            d.step(self.port)

    def test_transfer_completes_after_cutoff_and_publication_recovers(self):
        d = self.resume("batch.zip")
        d.step(self.port)
        self.now = 350
        self.port.path.write_bytes(archive([("1.xlsx", BOOK), ("dir/2.xlsx", BOOK)]))
        self.port.event = Observation(SOURCE, "complete")
        with patch.object(os, "link", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                d.step(self.port)
        self.assertFalse(d.dest.exists())
        self.assertEqual(self.resume("batch.zip").step(self.port)["files"], 2)
        self.assertEqual(len(self.port.calls), 2)

    def test_conflicts_and_symlinks_are_never_replaced(self):
        d = self.resume()
        for path in (d.dest, d.incoming):
            path.write_bytes(b"old")
            with self.assertRaisesRegex(ValueError, "exists"):
                d.step(self.port)
            self.assertEqual(path.read_bytes(), b"old")
            path.unlink()
        self.assertEqual(self.port.calls, [])
        original = self.root / "old.xlsx"
        original.write_bytes(BOOK)
        d.incoming.symlink_to(original)
        with self.assertRaisesRegex(ValueError, "invalid_source"):
            accept_file(d.incoming, d.dest)
        d.dest.symlink_to(original)
        with self.assertRaisesRegex(ValueError, "destination_exists"):
            accept_file(original, d.dest)
        self.assertEqual(original.read_bytes(), BOOK)

    def test_private_directory_and_collision_during_capture(self):
        d = self.resume()
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink_path"):
            Download(alias / "incoming", SOURCE, "report.xlsx", 300)
        with self.assertRaisesRegex(ValueError, "private_folder_required"):
            self.root.chmod(0o755)
            self.resume()
        self.root.chmod(0o700)

        def collision(*_):
            d.incoming.write_bytes(BOOK)
            return True

        with patch.object(self.port, "capture", side_effect=collision):
            with self.assertRaisesRegex(ValueError, "path_changed"):
                d.step(self.port)
        self.assertEqual(self.port.calls, [])

    def test_same_checkpoint_blocks_a_concurrent_dispatch(self):
        d = self.resume()

        def concurrent(*_):
            with self.assertRaises(BlockingIOError):
                self.resume().step(self.port)
            return "dispatched"

        with patch.object(self.port, "dispatch", side_effect=concurrent):
            self.assertEqual(d.step(self.port), "waiting")
        self.assertEqual(self.resume().step(self.port), "unknown")

    def test_same_second_async_row_requires_a_unique_inventory_delta(self):
        self.now = 100.75
        self.port.event = replace(self.port.event, task_ids=("old",))
        d = self.resume()
        d.step(self.port)
        for ids in (None, ("old",), ("old", "new", "other")):
            self.port.event = Observation(SOURCE, "ready", task="new", created=100, task_ids=ids)
            with self.assertRaisesRegex(ValueError, "unbound_task"):
                d.step(self.port)
        self.port.event = replace(self.port.event, task_ids=("old", "new"))
        self.assertEqual(d.step(self.port), "waiting")
        self.assertEqual([c[1] for c in self.port.calls if c[0] == "click"], ["export", "ready"])

    def test_container_security_crc_and_limits(self):
        source, dest = self.root / "new.zip", self.root / "safe.zip"
        link = ZipInfo("linked.xlsx")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for bad in ["../one.xlsx", "folder/../one.xlsx", "/one.xlsx", r"C:\one.xlsx", link]:
            source.write_bytes(archive([(bad, BOOK)]))
            with self.assertRaisesRegex(ValueError, "unsafe_member"):
                accept_file(source, dest)
        for payload, code in (
            (archive([("a.xlsx", BOOK), ("A.xlsx", BOOK)]), "duplicate_member"),
            (archive([("a.xlsx", BOOK[:-10])]), "corrupt_archive"),
            (archive([("a.xlsx", BOOK.replace(b"Types", b"types"))]), "corrupt_archive"),
            (archive([("a.xlsx", archive([("empty", b"")]))]), "missing_workbook"),
            (archive([("a.xlsx", BOOK)])[:-15], "corrupt_archive"),
        ):
            source.write_bytes(payload)
            with self.assertRaisesRegex(ValueError, code):
                accept_file(source, dest)
        source.write_bytes(archive([("a.xlsx", BOOK)]))
        with patch.object(download, "MAX_EXPANDED", len(BOOK)):
            with self.assertRaisesRegex(ValueError, "archive_limit"):
                accept_file(source, dest)
        self.assertFalse(dest.exists())

    def test_cli_proof_omits_paths_and_refuses_unverified_hash(self):
        source, dest = self.root / "source.xlsx", self.root / "proof.xlsx"
        source.write_bytes(BOOK)
        with self.assertRaisesRegex(ValueError, "checksum_mismatch"):
            accept_file(source, dest, "0" * 64)
        result = subprocess.run([sys.executable, download.__file__, "--source", str(source),
                                 "--dest", str(dest)], capture_output=True, text=True, check=True)
        self.assertNotIn(str(source), result.stdout)
        self.assertEqual(json.loads(result.stdout)["files"], 1)
