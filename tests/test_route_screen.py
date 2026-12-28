"""Synthetic defects for the geometric preflight. No live CAD calls."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
import subprocess

SKILL = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout"
sys.path.insert(0, str(SKILL / "scripts"))
try:
    import route_screen as rs
except ModuleNotFoundError as e:
    if not e.name.startswith("klayout"):
        raise
    rs = None


@unittest.skipUnless(rs, "requires klayout.db")
class ScreenTest(unittest.TestCase):
    def setUp(self):
        self.demo = json.loads((SKILL / "references/screen.md").read_text(
            encoding="utf-8").split("```json")[1].split("```")[0])
        self.case = dict(self.demo, routes=self.demo["routes"][:1], limits={})

    def test_demo(self):
        out = rs.check(self.demo)
        self.assertEqual([x[0] for x in out["issues"]], ["LAYER", "CROSS"])
        self.assertEqual(out["unknown"], ["OUT.R_ohm"])
        self.assertEqual(out["gap_candidate"], [60, 0, 100, 70])
        self.assertIn("Q1", rs.plot(self.demo, out))

    def test_crossing_after_terminal(self):
        self.assertEqual(rs.check(self.case)["issues"], [])
        self.case["routes"][0][2][2] += 1
        self.assertEqual(rs.check(self.case)["issues"][0][-1], [25, 30, 26, 35])

    def test_identity(self):
        self.case["cores"]["Q2"] = [20, 20, 60, 60]
        self.assertEqual([r[4] for r in rs.check(self.case)["issues"]], ["Q2"])
        self.case["routes"][0][1] = "M2"
        self.assertEqual(len(rs.check(self.case)["issues"]), 2)
        self.case["routes"][0][0] = "N"
        self.assertEqual(len(rs.check(self.case)["issues"]), 3)

    def test_gap_and_budget(self):
        self.case["reserved"] = [self.case["frame"]]
        self.case["limits"] = {"hot": [0, 0], "IR": [2, 1]}
        report = rs.check(self.case)
        self.assertIsNone(report["gap_candidate"])
        self.assertEqual(report["issues"], [["LIMIT", "IR", 2, 1]])
        self.case["limits"]["IR"] = [float("nan"), 1]
        with self.assertRaises(ValueError):
            rs.check(self.case)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td)/"sample.json"
            for data, name, code in [(self.case, "ok", 0), (self.demo, "bad", 1),
                                     (self.case, "ok", 2), ({}, "blank", 2)]:
                inp.write_text(json.dumps(data))
                result = subprocess.run([sys.executable, rs.__file__, str(inp), "--out",
                                         str(Path(td)/name)], capture_output=True)
                self.assertEqual(result.returncode, code)
