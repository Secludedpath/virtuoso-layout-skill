"""Execute the same public smoke test as a standalone skill user."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout/scripts/quick_regression.py"


try:
    import klayout.db
except ImportError:
    klayout = None


@unittest.skipUnless(klayout, "requires klayout.db")
class QuickRegressionTest(unittest.TestCase):
    def test_public_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            cmd = [sys.executable, str(SCRIPT), "--out", str(out)]
            first = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            data = json.loads((out / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(data["scope"], "SYNTHETIC_OFFLINE")
            self.assertTrue(data["passed"])
            self.assertEqual(len(data["cases"]), 44)
            self.assertEqual({r["suite"] for r in data["cases"]}, {"devices", "ota", "ldo", "spacing", "packing", "ir", "sd"})
            self.assertEqual(len(list(out.glob("*.svg"))), 5)
            self.assertEqual(subprocess.run(cmd, cwd=tmp, capture_output=True).returncode, 2)
