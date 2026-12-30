"""Small hand-solvable wire sketches. No dependency on Virtuoso or an extractor."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout"
sys.path.insert(0, str(SKILL / "scripts"))
import early_rc
import mirror_rc


def point(net, layer, x, y):
    return dict(net=net, layer=layer, xy=[x, y])


def line(net, layer, a, b):
    return dict(net=net, layer=layer, a=a, b=b, width=100)


class EarlyRCTest(unittest.TestCase):
    def setUp(self):
        # A via taps the middle of a four-micron horizontal trunk.
        self.ir = dict(dbu_per_um=1000,
                       segments=[line("A", "M1", [0, 0], [0, 1000]),
                                 line("A", "M2", [-1000, 1000], [3000, 1000]),
                                 line("B", "M1", [200, 0], [200, 2000])],
                       vias=[dict(net="A", xy=[0, 1000], lower="M1", upper="M2", size=50)],
                       terminals={"a1": point("A", "M2", -1000, 1000),
                                  "a2": point("A", "M2", 3000, 1000),
                                  "b1": point("B", "M1", 200, 2000)},
                       ports={"A": point("A", "M1", 0, 0), "B": point("B", "M1", 200, 0)})
        self.plan = {"nets": {"A": {"class": "sensitive", "R_ohm_max": 9, "C_fF_max": 6},
                              "B": {"class": "power", "return": "A"}}}
        self.model = dict(layers={m: dict(sheet_ohm=r, ground_fF_per_um=1, parallel_fF=.04)
                                  for m, r in [("M1", .1), ("M2", .2)]},
                          vias={"M1:M2": {"R_ohm": 1, "ground_fF": .2}},
                          cross_fF_per_um2={"M1:M2": 2},
                          nets={"A": dict(current_uA=100, drop_mV_max=1,
                                          sensitivity_uV_per_fF=-2, error_uV_max=12),
                                "B": dict(current_uA=10, drop_mV_max=2, loop_drop_mV_max=1)},
                          pairs={"ab": {"nets": ["A", "B"], "delta_R_ohm_max": 7}})

    def evaluate(self):
        result = early_rc.estimate(self.ir, self.plan, self.model)
        json.dumps(result, allow_nan=False)
        return result

    def test_tap_path_and_capacitances(self):
        result = self.evaluate()
        self.assertEqual(result["status"], "PASS", result)
        a = result["nets"]["A"]
        self.assertEqual(a["R_ohm"], 8)
        self.assertEqual(a["worst_path"], ["port:A", "terminal:a2"])
        self.assertEqual([p["R_ohm"] for p in a["branches"]], [4, 8])
        self.assertAlmostEqual(a["drop_mV"], .8)
        self.assertAlmostEqual(result["nets"]["B"]["loop_drop_mV"], .82)
        self.assertAlmostEqual(a["ground_fF"], 5.2)
        self.assertAlmostEqual(a["coupling_fF"]["B"], .42)
        self.assertAlmostEqual(a["C_fF"], 5.62)
        self.assertAlmostEqual(a["sensitivity_C_fF_max"], 6)
        self.assertEqual(result["pairs"]["ab"]["delta_R_ohm"], 6)

    def test_no_port_uses_terminal_diameter(self):
        del self.ir["ports"]["A"]
        self.ir["terminals"]["a0"] = point("A", "M1", 0, 300)
        a = self.evaluate()["nets"]["A"]
        self.assertAlmostEqual(a["R_ohm"], 8)
        self.assertEqual(a["worst_path"], ["terminal:a1", "terminal:a2"])

    def test_unknown_does_not_mean_zero(self):
        self.model = {}
        result = self.evaluate()
        self.assertEqual(result["status"], "UNKNOWN")
        a = result["nets"]["A"]
        for key in ("R_ohm", "C_fF", "drop_mV", "error_uV"):
            self.assertIsNone(a[key])
        self.assertEqual(result["pairs"], {})

    def test_missing_current_preserves_known_rc(self):
        del self.model["nets"]["A"]["current_uA"]
        result = self.evaluate()
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["nets"]["A"]["R_ohm"], 8)
        self.assertIsNone(result["nets"]["A"]["drop_mV"])
        self.assertIsNone(result["nets"]["B"]["loop_drop_mV"])

    def test_external_return_keeps_local_drop_and_unknown_loop(self):
        self.plan["nets"]["B"].update({"return": "external:testbench", "evidence": "bench rail"})
        result = self.evaluate()
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertIn("external return external:testbench", "\n".join(result["issues"]))
        self.assertAlmostEqual(result["nets"]["B"]["drop_mV"], .02)
        self.assertIsNone(result["nets"]["B"]["loop_drop_mV"])
        self.model["nets"]["B"]["drop_mV_max"] = .01
        self.assertEqual(self.evaluate()["status"], "FAIL")

    def test_undocumented_or_invalid_return_rejected(self):
        self.plan["nets"]["B"]["return"] = "external:testbench"
        self.assertRaisesRegex(ValueError, "invalid return", self.evaluate)
        self.plan["nets"]["B"]["evidence"] = "bench rail"
        for other in ("external:", "missing", "B"):
            with self.subTest(other=other):
                self.plan["nets"]["B"]["return"] = other
                self.assertRaisesRegex(ValueError, "invalid return", self.evaluate)

    def test_partial_calibration(self):
        del self.model["cross_fF_per_um2"]
        result = self.evaluate()
        self.assertEqual(result["status"], "UNKNOWN")
        for net in result["nets"].values():
            self.assertIsNone(net["C_fF"])
            self.assertIsNotNone(net["ground_fF"])

    def test_all_limits_independently_checked(self):
        self.plan["nets"]["A"].update(R_ohm_max=1, C_fF_max=2)
        self.model["nets"]["A"].update(drop_mV_max=.3, error_uV_max=11)
        self.model["nets"]["B"]["loop_drop_mV_max"] = .5
        self.model["pairs"]["ab"]["delta_R_ohm_max"] = 1
        result = self.evaluate()
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(len(result["issues"]), 6, result)

    def test_asymmetric_aggressor_exposed(self):
        self.ir["segments"].append(line("CLOCK", "M1", [-200, 0], [-200, 1000]))
        self.ir["ports"]["CLOCK"] = point("CLOCK", "M1", -200, 0)
        self.ir["terminals"]["ck"] = point("CLOCK", "M1", -200, 1000)
        self.plan["nets"]["CLOCK"] = {"class": "clock"}
        self.model["nets"]["CLOCK"] = dict(current_uA=10, drop_mV_max=2)
        self.model["pairs"]["ab"]["delta_neighbor_fF_max"] = .1
        result = self.evaluate()
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("ab/CLOCK delta_neighbor_fF_max", "\n".join(result["issues"]))

    def test_removed_via_and_dangling_terminal(self):
        original = deepcopy(self.ir)
        self.ir["vias"].clear()
        self.assertEqual(self.evaluate()["status"], "FAIL")
        self.ir = original
        self.ir["terminals"]["a1"]["xy"][1] += 1
        self.assertEqual(self.evaluate()["status"], "FAIL")

    def test_negative_resistance_never_passes(self):
        self.model["layers"]["M2"]["sheet_ohm"] = -.2
        self.assertEqual(self.evaluate()["status"], "FAIL")

    def test_invalid_dbu(self):
        self.ir["dbu_per_um"] = 0
        self.assertRaises(ValueError, self.evaluate)

    def test_unchanged_against_unit_current_solver(self):
        resistors = [("root", "contact", 1.), ("contact", "via", 1.),
                     ("via", "left", 2.), ("via", "right", 6.)]
        self.assertAlmostEqual(self.evaluate()["nets"]["A"]["R_ohm"],
                               mirror_rc.resistance(resistors, "root", "right"))

    def test_no_inferred_zero_mismatch(self):
        del self.model["layers"]["M1"]["parallel_fF"]
        result = self.evaluate()
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertIsNone(result["pairs"]["ab"]["delta_C_fF"])

    def test_stale_model(self):
        self.model["nets"]["old_name"] = dict(drop_mV_max=2)
        self.assertEqual(self.evaluate()["status"], "UNKNOWN")

    def test_reject_mistyped_budget(self):
        self.model["pairs"]["ab"]["delta_Cp_max"] = .01
        self.assertRaises(ValueError, self.evaluate)


class MeshRCTest(unittest.TestCase):
    def setUp(self):
        # 1 ohm per side, measured between adjacent vertices.
        self.a, self.b, self.c, self.d = [0, 0], [1000, 0], [1000, 1000], [0, 1000]
        self.ir = dict(dbu_per_um=1000,
                       segments=[line("P", "M1", a, b) for a, b in (
                           (self.a, self.b), (self.b, self.c), (self.c, self.d), (self.d, self.a))],
                       vias=[], ports={"P": point("P", "M1", *self.a)},
                       terminals={"b": point("P", "M1", *self.b)})
        self.plan = {"nets": {"P": {"class": "power"}}}
        self.model = dict(layers={"M1": dict(sheet_ohm=.1, ground_fF_per_um=1),
                                  "M2": dict(sheet_ohm=.2, ground_fF_per_um=1)},
                          vias={"M1:M2": dict(R_ohm=1, ground_fF=.2)},
                          nets={"P": dict(current_uA=80, drop_mV_max=1)})

    def net(self, status="PASS"):
        result = early_rc.estimate(self.ir, self.plan, self.model)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["status"], status, result)
        return result["nets"]["P"]

    def test_closed_ring_split_and_budget(self):
        p = self.net()
        self.assertEqual(p["topology"], "mesh")
        self.assertLess(abs(p["R_ohm"] - .75), 1e-9)
        self.assertAlmostEqual(p["drop_mV"], .06)
        self.assertEqual(p["ground_fF"], 4.)
        flows = {(tuple(e["a"][1:]), tuple(e["b"][1:])): e["current_uA"]
                 for e in p["worst_currents"]}
        for start, end, value in ((self.a, self.b, 60.), (self.a, self.d, 20.),
                                  (self.d, self.c, 20.), (self.b, self.c, -20.)):
            self.assertLess(abs(flows[tuple(start), tuple(end)] - value), 1e-9)
        self.ir["segments"].reverse()
        self.assertEqual(self.net(), p)
        self.plan["nets"]["P"]["R_ohm_max"] = .74
        self.assertEqual(self.net("FAIL")["worst_path"], ["port:P", "terminal:b"])

    def test_all_pairs_without_port(self):
        self.ir["ports"].clear()
        self.ir["terminals"].update(a=point("P", "M1", *self.a), c=point("P", "M1", *self.c))
        p = self.net()
        self.assertEqual(len(p["branches"]), 3)
        for row, expected in zip(p["branches"], (.75, 1., .75)):
            self.assertLess(abs(row["R_ohm"] - expected), 1e-9)
        self.assertEqual(p["worst_path"], ["terminal:a", "terminal:c"])

    def test_multiple_loops_with_through_junction(self):
        # Three 2 ohm rails crossed by three 2 ohm columns make a 3x3 grid.
        self.ir["segments"] = [line("P", "M1", [0, y], [2000, y]) for y in (0, 1000, 2000)]
        self.ir["segments"] += [line("P", "M1", [x, 0], [x, 2000]) for x in (0, 1000, 2000)]
        self.ir["terminals"]["b"]["xy"] = [2000, 2000]
        p = self.net()
        self.assertLess(abs(p["R_ohm"] - 1.5), 1e-9)
        self.assertEqual(len(p["worst_currents"]), 12)
        incident = [e for e in p["worst_currents"] if ["M1", 1000, 1000] in (e["a"], e["b"])]
        self.assertEqual(len(incident), 4)
        for e in incident:
            self.assertAlmostEqual(abs(e["current_uA"]), 20.)

    def test_parallel_layers_need_both_vias(self):
        self.ir["segments"] = [line("P", layer, self.a, self.b) for layer in ("M1", "M2")]
        self.ir["vias"] = [dict(net="P", lower="M1", upper="M2", xy=p) for p in (self.a, self.b)]
        # Parallel paths of 1 and (1 + 2 + 1) ohms.
        self.assertLess(abs(self.net()["R_ohm"] - .8), 1e-9)
        self.ir["vias"].pop()
        p = self.net()
        self.assertNotIn("topology", p)  # original tree schema
        self.assertEqual(p["R_ohm"], 1.)
        self.ir["vias"].clear()
        self.assertIsNone(self.net("FAIL")["R_ohm"])

    def test_via_array_sums_capacitance_and_shares_current(self):
        self.ir["segments"] = self.ir["segments"][:1]
        self.ir["segments"].append(line("P", "M2", self.b, self.c))
        self.ir["terminals"]["b"] = point("P", "M2", *self.c)
        via = dict(net="P", lower="M1", upper="M2", xy=self.b, rows=2, cols=2)
        self.ir["vias"] = [via]
        p = self.net()
        self.assertLess(abs(p["R_ohm"] - 3.25), 1e-9)
        self.assertAlmostEqual(p["ground_fF"], 2.8)
        contact, = [e for e in p["worst_currents"] if e["cuts"]]
        self.assertEqual(contact["cuts"], 4)
        self.assertAlmostEqual(contact["per_cut_uA"], 20.)
        for bad in (False, 0, -1, 1.5):
            with self.subTest(rows=bad):
                via["rows"] = bad
                self.assertIsNone(self.net("FAIL")["R_ohm"])

    def test_missing_calibration_and_open_component(self):
        del self.model["nets"]["P"]["current_uA"]
        p = self.net("UNKNOWN")
        self.assertLess(abs(p["R_ohm"] - .75), 1e-9)
        self.assertTrue(all(e["current_uA"] is None for e in p["worst_currents"]))
        del self.model["layers"]["M1"]["sheet_ohm"]
        p = self.net("UNKNOWN")
        self.assertEqual(p["topology"], "mesh")
        for field in ("R_ohm", "worst_path", "worst_currents", "drop_mV"):
            self.assertIsNone(p[field])
        self.ir["segments"].append(line("P", "M1", [2000, 0], [3000, 0]))
        self.assertIsNone(self.net("FAIL")["R_ohm"])

    def test_overlap_is_not_parallel_metal(self):
        self.ir["segments"].append(line("P", "M1", [500, 0], [1500, 0]))
        self.assertIsNone(self.net("FAIL")["R_ohm"])
