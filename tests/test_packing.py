import json
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout"
sys.path.insert(0, str(SKILL / "scripts"))
import packing


class PackingTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((SKILL / "assets/examples/packing.json.example").read_bytes())
        self.cases = self.data["candidates"]

    def test_boundaries(self):
        self.assertEqual([packing.height_action(k) for k in (1.25, 1.5, 2, 3, 3.01)],
                         ["KEEP", "ALIGN", "COMPARE", "STACK", "SPLIT"])
        self.assertEqual([packing.fill_action(k) for k in (.8, .7, .6, .59)],
                         ["KEEP", "EXPLAIN", "COMPARE", "REPACK"])

    def test_low_fill_even_at_equal_height(self):
        self.assertEqual(packing.compare(dict(units={"A":[2,4],"B":[2,4]},
                         candidates={"row":{"A":[0,0],"B":[8,0]}}))["missing"],
                         ["stack"])

    def test_row_ok(self):
        self.assertFalse(packing.compare(dict(units={"A":[2,4],"B":[2,4]},
                         candidates={"row":{"A":[0,0],"B":[2,0]}}))["missing"])

    def test_incomplete(self):
        del self.cases["stack"]["D"]
        self.assertRaises(ValueError, packing.compare, self.data)

    def test_overlap(self):
        self.cases["matrix"]["C"][1] -= 1
        self.assertRaises(ValueError, packing.compare, self.data)

    def test_lock(self):
        d = self.cases["group"]
        d["A"], d["B"] = d["B"], d["A"]
        self.assertRaises(ValueError, packing.compare, self.data)

    def test_no_translation_trick(self):
        self.cases["stack"] = {n: [x+1,y+7] for n,(x,y) in self.cases["matrix"].items()}
        self.assertRaises(ValueError, packing.compare, self.data)

    def test_false_matrix(self):
        self.cases["matrix"] = self.cases["stack"]
        self.assertRaises(ValueError, packing.compare, self.data)

    def test_single_tower(self):
        self.cases["matrix"].update(C=[12,0], D=[12,4], E=[12,8], F=[12,14])
        self.assertRaises(ValueError, packing.compare, self.data)

    def test_invalid_size(self):
        for value in (0, -1, True, 2.5):
            self.data["units"]["A"][1] = value
            self.assertRaises(ValueError, packing.compare, self.data)
