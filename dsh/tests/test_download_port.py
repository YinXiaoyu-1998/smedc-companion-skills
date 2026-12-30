"""A real process restart must not turn an uncertain action into a fresh click."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = """
import os, sys
from pathlib import Path
from dsh.download import Download, Observation, Target

root = Path(sys.argv[1])
scope = Target("browser", "window", "sample")
class Port:
    def observe(self):
        return Observation(scope, "export")
    def capture(self, event, incoming, timeout):
        return True
    def dispatch(self, event, method, deadline, permit):
        assert permit()
        with (root / "clicks").open("a") as out:
            out.write("export")
        os._exit(27)
print(Download(root, scope, "sample.xlsx", 300, clock=lambda: 100).step(Port()))
"""


class RestartTests(unittest.TestCase):
    def test_process_exit_during_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()
            command = [sys.executable, "-B", "-c", SCRIPT, str(path)]
            first = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(first.returncode, 27, first.stderr)
            second = subprocess.run(command, capture_output=True, text=True, timeout=10, check=True)
            self.assertEqual(second.stdout.strip(), "unknown")
            self.assertEqual((path / "clicks").read_text(), "export")
