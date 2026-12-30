"""Synthetic DBU cases independent of process design kits."""
import copy
import json
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "virtuoso-layout"
EX = SKILL / "assets/examples"
sys.path.insert(0, str(SKILL / "scripts"))
import route_choice as rc
import plan_gate as pg


class RouteChoiceTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((EX / "route-choice.json.example").read_bytes())
        self.g = self.data["gaps"]["input_load"]
        self.b = self.data["branches"]["DRIVE"]
        self.n = self.b["neighbors"]["bias"]

    def test_controlling_section_and_grid(self):
        self.assertEqual(rc.gap(self.g)["required"], 19)
        self.g["grid"] = 4
        self.assertEqual(rc.gap(self.g)["required"], 20)
        self.g["floor"] = 22
        self.assertEqual(rc.gap(self.g)["state"], "TOO_TIGHT")

    def test_one_spare_pitch(self):
        self.g["edges"][1][1] = 46
        self.assertEqual(rc.gap(self.g)["state"], "FIT")
        self.g["edges"][1][1] += 1
        self.assertEqual(rc.gap(self.g)["state"], "REPACK")
        self.g["edges"].reverse()
        self.assertEqual(rc.gap(self.g)["spare_tracks"], 1)

    def test_malformed_section(self):
        self.g["sections"]["via"]["spaces"].pop()
        with self.assertRaises(ValueError):
            rc.gap(self.g)

    def test_offset_and_overlap(self):
        self.g["edges"][1][1] = 15
        self.assertEqual(rc.gap(self.g)["actual"], -5)
        self.g["edges"][1] = [101, 20, 110, 50]
        with self.assertRaises(ValueError):
            rc.gap(self.g)

    def test_use_cross_for_large_saving(self):
        result = rc.choose(self.b)
        self.assertEqual(result["recommended"], "short")
        self.assertEqual(result["threshold"], 25)
        self.assertEqual(result["candidates"]["side"]["detour"], 64)

    def test_keep_clear_for_short_detour(self):
        self.n["box"] = [48, -4, 52, 4]
        for p in self.b["paths"]["side"][1:3]:
            p[1] = 8
        self.assertEqual(rc.choose(self.b)["recommended"], "side")
        self.assertIn(["DRIVE", "REVIEW_SELECTION"], rc.check(self.data)["issues"])

    def test_blocked_even_for_ground(self):
        self.b["blocked"].append([30, -10, 35, 10])
        self.assertEqual(rc.choose(self.b)["recommended"], "side")
        self.b["max_length"] = 150
        self.assertIsNone(rc.choose(self.b)["recommended"])

    def test_no_same_layer_or_partial_cross(self):
        self.n["layer"] = "M2"
        self.assertEqual(rc.choose(self.b)["recommended"], "side")
        self.n.update(layer="M1", box=[48, -1, 52, 15])
        self.assertEqual(rc.choose(self.b)["recommended"], "side")
        self.n.update(box=[48, -24, 52, 24], allow_cross=False)
        self.assertEqual(rc.choose(self.b)["recommended"], "side")

    def test_via_cost_and_clearance(self):
        self.n.update(layer="M2")
        path = [[0, 0, "M2"], [20, 0, "M2"], [20, 0, "M1"], [80, 0, "M1"],
                [80, 0, "M2"], [100, 0, "M2"]]
        self.assertEqual(rc.measure(self.b, path)["cost"], 116)
        self.b["max_vias"] = 1
        self.assertIn("VIAS", rc.measure(self.b, path)["issues"])
        path[1][0] = path[2][0] = 45
        self.assertIn("SPACING:bias", rc.measure(self.b, path)["issues"])

    def test_parallel_projection_and_spacing(self):
        self.n.update(layer="M2", box=[10, 5, 70, 9])
        p = [[0, 0, "M2"], [50, 0, "M2"], [100, 0, "M2"]]
        self.assertEqual(rc.measure(self.b, p)["issues"], ["PARALLEL:bias"])
        self.b["max_parallel"] = 60
        self.assertFalse(rc.measure(self.b, p)["issues"])
        self.n["box"][1] = 4
        self.assertIn("SPACING:bias", rc.measure(self.b, p)["issues"])

    def test_lone_bridge_and_duplicates(self):
        del self.b["paths"]["side"]
        self.assertIsNone(rc.choose(self.b)["recommended"])
        self.b["paths"]["copy"] = copy.deepcopy(self.b["paths"]["short"])
        with self.assertRaises(ValueError):
            rc.choose(self.b)

    def test_malformed_path(self):
        for points in ([[0, 0, "M2"], [100, 0, "M3"]],
                       [[0, 0, "M2"], [99, 0, "M2"]],
                       [[0, 0, "M2"], [50, 5, "M2"], [100, 0, "M2"]]):
            with self.assertRaises(ValueError):
                rc.measure(self.b, points)

    def test_bound_gate(self):
        source = pg.constraints((EX/"plan.cdl.example").read_bytes(), "DEMO")
        plan = pg.loads((EX/"plan.json.example").read_bytes())

        def check():
            result = pg.check(plan, source)
            pg.check_distances(result, plan, json.dumps(self.data).encode())
            return result["first_blocked_gate"]

        self.assertIsNone(check())
        self.g["edges"][1][1] = 55
        self.assertEqual(check(), "G2")
        self.b["selected"] = "side"
        self.assertEqual(check(), "G1")
        del self.b["selected"]
        self.assertEqual(check(), "G1")
        self.b["selected"] = "short"
        plan["nets"]["DRIVE"]["layers"] = ["M1"]
        self.assertEqual(check(), "G1")
        self.b["net"] = "UNKNOWN_NET"
        with self.assertRaises(ValueError):
            check()
