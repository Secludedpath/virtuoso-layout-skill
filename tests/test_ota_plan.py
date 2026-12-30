"""Exercise a five-MOS planner with independent, renamed and invalid sources."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout"
sys.path.insert(0, str(SKILL / "scripts"))
import ota_plan
import plan_gate
import plan_source

RAW = (SKILL / "assets/examples/ota5.cdl.example").read_bytes()
MODELS = {"N": "n", "P": "p"}
OTHER = b"""
.SUBCKT AMPLIFIER sink y minus plus source bias_in
Mout y node source source hi W=2u L=1u M=2
Msrc link bias_in sink sink lo W=2u L=400n M=3
Ma y minus link sink lo W=5u L=400n M=6
Mz node plus link sink lo W=5u L=400n M=6
Mzref node node source source hi W=2u L=1u M=2
.ENDS
"""


class OTATest(unittest.TestCase):
    def test_example_preserves_source(self):
        ref = plan_source.constraints(RAW, "OTA5")
        frozen = deepcopy(ref)
        plan = ota_plan.make_plan(ref, MODELS)
        self.assertEqual(ref, frozen)
        self.assertIsNone(plan_gate.check(plan, ref)["first_blocked_gate"])
        self.assertEqual(plan["match"]["pair:M1|M2"]["rows"], ["ABBA", "BAAB"])
        self.assertEqual(plan["collect"]["M4.D"]["taps_um"], [1, 3])
        self.assertEqual(plan["nets"]["VDD"]["return"], "VSS")
        self.assertEqual(plan["nets"]["VSS"]["return"], "VDD")
        self.assertGreaterEqual(plan["frame"][0], 4 * 4 + 8)
        spread = plan["alternatives"][1]["blocks"]
        self.assertLess(spread["tail"][1], plan["blocks"]["tail"][1])

    def test_changed_names_statement_order_ports_sizes_and_models(self):
        policy = {"classes": {"sink": "ground", "source": "power"}}
        ref = plan_source.constraints(OTHER, "AMPLIFIER", policy)
        models = {"hi": "p", "lo": "n"}
        roles = ota_plan.recognize(ref, models)
        self.assertEqual(roles, dict(input=["Mz", "Ma"], load=["Mzref", "Mout"], tail="Msrc",
                                     output="y", ref="node", common="link", bias="bias_in",
                                     vdd="source", vss="sink", inputs=["plus", "minus"]))
        plan = ota_plan.make_plan(ref, models)
        self.assertEqual(plan["devices"]["Msrc"]["units"], 3)
        self.assertEqual(plan["match"]["mirror:Mout|Mzref"]["rows"], ["BA", "AB"])
        self.assertEqual(plan["match"]["pair:Ma|Mz"]["rows"][0].count("B"), 3)
        self.assertGreaterEqual(plan["frame"][0], 6 * 4 + 8)
        self.assertIsNone(plan_gate.check(plan, ref)["first_blocked_gate"])
        with self.assertRaisesRegex(ValueError, "intent.classes"):
            ota_plan.make_plan(plan_source.constraints(OTHER, "AMPLIFIER"), models)

    def test_pmos_pair_places_tail_at_top(self):
        raw = RAW.replace(b"VDD", b"RAIL").replace(b"VSS", b"VDD").replace(b"RAIL", b"VSS")
        ref = plan_source.constraints(raw, "OTA5")
        plan = ota_plan.make_plan(ref, {"N": "p", "P": "n"})
        self.assertGreater(plan["blocks"]["tail"][1], plan["blocks"]["input"][1])
        self.assertEqual(plan["blocks"]["load"][1], 0)
        self.assertGreater(plan["alternatives"][1]["blocks"]["tail"][1],
                           plan["blocks"]["tail"][1])

    def test_intent_not_relaxed(self):
        policy = {"budgets": {"INP": {"R_ohm_max": 1.25}, "OUT": {"C_fF_max": 3}},
                  "collect_limits_um": {"M4.D": 0.5}}
        plan = ota_plan.make_plan(plan_source.constraints(RAW, "OTA5", policy), MODELS)
        self.assertEqual(plan["nets"]["INP"]["R_ohm_max"], 1.25)
        self.assertEqual(plan["nets"]["OUT"]["C_fF_max"], 3)
        self.assertEqual(len(plan["collect"]["M4.D"]["taps_um"]), 4)

    def test_missing_or_inverted_model_map(self):
        ref = plan_source.constraints(RAW, "OTA5")
        for models in ({}, {"N": "n", "P": "n"}, {"N": "p", "P": "n"}):
            with self.subTest(models=models), self.assertRaises(ValueError):
                ota_plan.recognize(ref, models)

    def test_wrong_connectivity_or_asymmetric_pair(self):
        cases = [
            (b"M2 OUT INN", b"M2 NREF INN", "input driving"),
            (b"M4 OUT NREF", b"M4 OUT OUT", "diode load"),
            (b"M1 NREF INP T VSS", b"M1 NREF INP T VDD", "body"),
            (b"M5 T BIAS", b"M5 BREAK BIAS", "tail drain"),
            (b"M5 T BIAS", b"M5 T INP", "distinct"),
            (b"W=2u L=0.5u", b"W=3u L=0.5u", "match"),
            (b"M=4", b"M=6", "equal even"),
        ]
        for before, after, error in cases:
            with self.subTest(change=after), self.assertRaisesRegex(ValueError, error):
                raw = RAW.replace(before, after, 1)
                ota_plan.make_plan(plan_source.constraints(raw, "OTA5"), MODELS)

    def test_no_silent_resizing_or_splitting(self):
        for count in (1, 3, 65):
            with self.subTest(units=count), self.assertRaisesRegex(ValueError, "units"):
                raw = RAW.replace(b"M=4", f"M={count}".encode())
                ota_plan.make_plan(plan_source.constraints(raw, "OTA5"), MODELS)
