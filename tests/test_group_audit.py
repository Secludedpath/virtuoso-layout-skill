"""Synthetic regression cases for the standalone geometry screen."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "virtuoso-layout"
sys.path.insert(0, str(SKILL / "scripts"))
import group_audit as audit


class GroupAuditTest(unittest.TestCase):
    def invoke(self, source, out, expected):
        proc = subprocess.run(
            [sys.executable, "-I", str(SKILL / "scripts/group_audit.py"),
             str(source), "--out", str(out)], capture_output=True, cwd=out.parent)
        self.assertEqual(proc.returncode, expected, proc.stderr)

    def test_documented_examples_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            source = SKILL / "assets/examples/groups.json"
            out = Path(temp) / "result"
            self.invoke(source, out, 0)
            report = out / "groups.json"
            original = report.read_bytes()
            data = json.loads(original)
            self.assertEqual(data["scope"], "GEOMETRY_ONLY")
            self.assertEqual(data["input_sha256"], hashlib.sha256(source.read_bytes()).hexdigest())
            row = data["pairs"]["row"]["A_minus_B"]
            self.assertEqual((row["cx_um"], row["cy_um"], row["rms_x_um"]), (0, 0, 2))
            diag = data["pairs"]["diagonal"]["A_minus_B"]
            self.assertEqual((diag["rms_x_um"], diag["rms_y_um"], diag["cov_xy_um2"]), (0, 0, -2))
            for case, distance, locations in [
                ("one_end", 12, [12]), ("clustered", 10, [12]),
                ("two_ends", 6, [6]), ("distributed", 3, [0, 6, 12])
            ]:
                result = data["stripes"][case]
                self.assertEqual(result["worst_distance_um"], distance)
                self.assertEqual(result["worst_at_um"], locations)
            self.invoke(source, out, 2)
            self.assertEqual(report.read_bytes(), original)

    def test_shifted_weighted(self):
        a = audit.pair({"A": [[2, 1, 1], [6, 5, 3]], "B": [[5, 4, 4]]})["A"]
        self.assertEqual((a["cx_um"], a["cy_um"], a["xy_um2"], a["cov_xy_um2"]), (5, 4, 23, 3))
        self.assertAlmostEqual(a["rms_y_um"]**2, 3)

    def test_unsorted_negative_coordinates(self):
        stripe = audit.stripe({"span_um": [-7, 5], "connected_um": [3, -5]})
        self.assertEqual(stripe["worst_at_um"], [-1])
        self.assertEqual(stripe["max_internal_gap_um"], 8)

    def test_invalid_cases(self):
        for row in [[0, 0, 1], [1, 0, 0], [1, 0, -1], [True, 0, 1],
                    [1, float("nan"), 1], [1, 2], [1, 0, float("inf")]]:
            with self.assertRaises(ValueError):
                audit.pair({"A": [row], "B": [[0, 0, 1]]})
        for points in [[0, 0], [-1], [11], "unknown", [False]]:
            with self.assertRaises(ValueError):
                audit.stripe({"span_um": [0, 10], "connected_um": points})
        for data in [{}, {"pairs": {}}, {"typo": {}}, {"stripes": {"s": {"span_um": [0, 1]}}}]:
            with self.assertRaises(ValueError):
                audit.screen(data)

    def test_unverified_and_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "input.json"
            out = Path(temp) / "result"
            source.write_text(json.dumps({"stripes": {
                "a": {"span_um": [0, 1], "connected_um": None},
                "b": {"span_um": [0, 1], "connected_um": []}}}))
            self.invoke(source, out, 1)
            data = json.loads((out / "groups.json").read_bytes())
            self.assertEqual(data["stripes"], {
                "a": {"status": "UNKNOWN"}, "b": {"status": "NO_TRANSFER"}})
            source.write_text('{"pairs": {}, "pairs": {"p": {"A": [[0,0,1]], "B": [[1,0,1]]}}}')
            self.invoke(source, Path(temp) / "duplicate", 2)
            self.assertFalse((Path(temp) / "duplicate").exists())
