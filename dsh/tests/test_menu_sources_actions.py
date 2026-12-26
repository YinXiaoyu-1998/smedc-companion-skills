"""Run the Node-only simulations for dsh/menu/actions.mjs with the host Node."""

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class MenuActionsNodeTests(unittest.TestCase):
    def test_node_action_simulations(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not on PATH")
        done = subprocess.run([node, "--test", str(ROOT / "dsh/menu/actions.test.mjs")],
                              text=True, capture_output=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
