"""Run the DSH accessibility/page-adapter Node tests from the unittest entry."""

from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]


class PrimaryActionsNodeTests(unittest.TestCase):
    def test_node_page_adapter_suite(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not found on PATH")
        completed = subprocess.run(
            [node, "--test", "dsh/primary/actions.test.mjs"],
            cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(completed.returncode, 0,
                         (completed.stdout + completed.stderr)[-4000:])


if __name__ == "__main__":
    unittest.main()
