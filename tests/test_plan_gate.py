"""Behavioral tests using synthetic schematic exports, independent of CAD tools."""
from pathlib import Path
import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

SKILL = Path(__file__).resolve().parents[1] / "skills" / "virtuoso-layout"
EX = SKILL / "assets/examples"
sys.path.insert(0, str(SKILL / "scripts"))
import plan_gate as pg
import plan_source as ps


class PlanGateTest(unittest.TestCase):
    def setUp(self):
        self.raw = (EX / "plan.cdl.example").read_bytes()
        self.ref = ps.constraints(self.raw, "DEMO")
        self.p = ps.loads((EX / "plan.json.example").read_bytes())
        self.pair = next(iter(self.p["match"]))
        self.fb = self.p["nets"]["FB"]

    def check(self, first=None):
        report = pg.check(self.p, self.ref)
        self.assertEqual(report["first_blocked_gate"], first, report["issues"])
        if first:
            self.assertFalse(report["gates"][first])
        else:
            self.assertFalse(report["issues"] or report["unknown"])
        return report

    def test_good_plan(self):
        self.assertEqual(self.check()["required"], dict(nets=8, devices=4, match=1, collect=2))
        self.assertEqual(self.ref["devices"]["XIN/M1"]["pins"]["G"], "FB")

    def test_budget_missing_not_green(self):
        del self.fb["C_fF_max"]
        self.assertIn("FB.C_fF_max", self.check("G1")["unknown"])

    def test_invalid_budgets(self):
        for x in (None, "UNKNOWN", "20", 0, True, -1, float("nan"), float("inf")):
            self.fb["R_ohm_max"] = x
            self.check("G1")

    def test_local_layer_authorization(self):
        self.fb["layers"] = ["M3"]
        for x in (None, " ", "UNKNOWN", "false", "undefined", False, [], "待定"):
            self.fb["exception"] = x
            self.check("G1")
        self.fb["exception"] = "Specified M3 endpoint on fixed pad"
        self.check()
        self.fb["layers"] = ["M0"]
        self.check("G1")

    def test_power_requires_evidence_and_return(self):
        v = self.p["nets"]["VDDA"]
        v.update(evidence=None)
        v["return"] = "VDDA"
        self.assertTrue({"HIGH_LAYER_NO_EVIDENCE", "NO_RETURN"} <=
                        {a[1] for a in self.check("G1")["issues"]})

    def test_channels(self):
        self.fb["tracks"] = 2
        self.assertIn("CHANNEL_FULL", {a[1] for a in self.check("G1")["issues"]})
        self.fb.pop("channel")
        self.check("G1")
        self.p["channels"] = {}
        for v in self.p["nets"].values():
            v.pop("channel", None)
        self.check("G1")

    def test_decimal_pitch(self):
        self.p["channels"]["quiet"].update(width=0.5, pitch=0.1)
        self.check()

    def test_alternatives(self):
        alt = self.p["alternatives"][1]
        alt["blocks"] = self.p["blocks"]
        self.check("G2")
        self.p["alternatives"] = [alt]
        self.check("G2")

    def test_overlap_and_bounds(self):
        self.p["blocks"]["AMP"] = [0, 0, 80, 81]
        self.assertTrue({"OUTSIDE_FRAME", "BLOCK_OVERLAP"} <=
                        {a[1] for a in self.check("G2")["issues"]})

    def test_gap_and_aspect(self):
        self.p["frame"] = [300, 80]
        self.assertTrue({"ASPECT", "GAP"} <= {a[1] for a in self.check("G2")["issues"]})

    def test_omissions(self):
        for key, gate in [("match", "G3"), ("collect", "G3"), ("nets", "G0"), ("devices", "G0")]:
            for whole in (False, True):
                saved = copy.deepcopy(self.p)
                if whole:
                    del self.p[key]
                else:
                    self.p[key].popitem()
                self.check(gate)
                self.p = saved

    def test_misbound_pin_or_device(self):
        self.fb["endpoints"] = ["XIN/M2.G"]
        self.check("G0")
        self.fb["endpoints"] = self.ref["nets"]["FB"]["endpoints"]
        self.p["devices"]["MP"]["pins"]["G"] = "FB"
        self.check("G0")

    def test_unplaced_and_missing_return(self):
        del self.p["devices"]["MP"]["block"]
        self.check("G2")
        del self.p["nets"]["VSS"]["return"]
        self.check("G1")

    def test_downgrade_and_relax(self):
        self.fb["class"] = "signal"
        self.check("G0")
        self.fb["class"] = "sensitive"
        self.p["limits"]["signal_max_layer"] = 6
        self.check("G0")

    def test_match_candidate_and_units(self):
        m = self.p["match"][self.pair]
        m["rows"] = ["AABBBBAA"]
        s = self.check("G3")["suggested_match"][self.pair]
        self.assertTrue(s["passes"])
        self.assertEqual("".join(s["rows"]).count("A"), 4)
        m["rows"] = ["AB", "BA"]
        self.check("G3")
        m["members"].reverse()
        self.assertIn("MATCH_MEMBERS", {i[1] for i in self.check("G3")["issues"]})

    def test_unequal_ratio(self):
        # A:B = 1:2, both centroids coincide; non-identical unit counts are allowed.
        raw = self.raw.replace(b"M=4", b"M=2", 1)
        self.ref = ps.constraints(raw, "DEMO")
        self.p["schematic"] = self.ref["schematic"]
        self.p["devices"]["XIN/M1"] = dict(self.ref["devices"]["XIN/M1"], block="AMP")
        self.p["match"][self.pair]["rows"] = ["BABBAB"]
        self.check()
        self.p["match"][self.pair]["rows"] = ["AABBBB"]
        suggestion = self.check("G3")["suggested_match"][self.pair]
        self.assertEqual("".join(suggestion["rows"]).count("B"), 4)

    def test_collect(self):
        c = self.p["collect"]["MP.S"]
        c.update(taps_um=[0, 16])
        self.assertIn("COLLECT_FAR", {a[1] for a in self.check("G3")["issues"]})
        c.update(net="OUT", taps_um=[1, 5, 9, 13])
        self.check("G3")

    def test_independent_intent(self):
        self.ref = ps.constraints(self.raw, "DEMO", {"classes": {"OUT": "power"},
            "match": {"other": ["MB", "MP"]}, "collect": ["MB.D"],
            "budgets": {"FB": {"R_ohm_max": 1}}})
        codes = {r[1] for r in self.check("G0")["issues"]}
        self.assertTrue({"NET_CLASS", "SOURCE_CHANGED", "BUDGET_RELAXED", "MISSING_MATCH",
                         "MISSING_COLLECT"} <= codes)

    def test_equivalent_length_units(self):
        for literal in (b"500n", b"5e-7", b"0.0005m"):
            raw = self.raw.replace(b"0.5u", literal, 1)
            self.assertEqual(ps.constraints(raw, "DEMO")["match"], self.ref["match"])

    def test_power_output_preserves_collectors(self):
        ref = ps.constraints(self.raw, "DEMO", {"classes": {"OUT": "power"}, "collect": ["MB.D"]})
        self.assertEqual(set(ref["collect"]), {"MP.D", "MP.S", "MB.D"})
        self.assertEqual(ref["nets"]["DRIVE"]["class"], "sensitive")

    def test_collector_bounds(self):
        self.ref = ps.constraints(self.raw, "DEMO", {"collect_limits_um": {"MP.D": 3}})
        self.p["schematic"] = self.ref["schematic"]
        self.assertEqual(self.check()["unbound_collect_limits"], ["MP.S"])
        self.p["collect"]["MP.D"].update(taps_um=[0], limit_um=16)
        codes = {i[1] for i in self.check("G3")["issues"]}
        self.assertTrue({"COLLECT_FAR", "COLLECT_LIMIT_RELAXED"} <= codes)
        for bad in ({"MP.X": 2}, {"MP.S": 0}, {"MP.S": True}):
            with self.assertRaises(ValueError):
                ps.constraints(self.raw, "DEMO", {"collect_limits_um": bad})

    def test_xmos_slash(self):
        raw = b".subckt T X Y VSS\nX1 X Y VSS VSS / NM W=1u L=0.5u\n.ends"
        r = ps.constraints(raw, "T", {"x_mos": ["NM"]})
        self.assertEqual(r["devices"]["X1"]["model"], "NM")

    def test_cdl_changed_even_if_name_same(self):
        self.ref = ps.constraints(self.raw.replace(b"M=8", b"M=9"), "DEMO")
        self.check("G0")

    def test_bad_hierarchy(self):
        for raw in (b".subckt T A\nX1 A T\n.ends", b".subckt T A\nX1 A OPAQUE\n.ends",
                    b".subckt T A\n.include foo\n.ends", b".subckt T A\nR1 A 0 1\nR1 A 0 2\n.ends",
                    b".subckt T A\nM1 A A 0 0 n w=1u l=1u m=0\n.ends"):
            with self.assertRaises(ValueError):
                ps.constraints(raw, "T")

    def test_global_and_continuation(self):
        raw = b".global REF\n.subckt L A\nR1 A REF 1k\n+ m=2\nR2 A 0 1k\n.ends\n.subckt T X Y\nX1 X L\nX2 Y / L\n.ends\n"
        result = ps.constraints(raw, "T")
        self.assertEqual(set(result["nets"]), {"X", "Y", "0", "REF"})
        self.assertEqual(result["devices"]["X1/R1"]["units"], 2)

    def test_xmos_total_width(self):
        raw = (b".subckt T IN OUT VSS\nX1 IN IN VSS VSS nfet W=2 L=1 nf=2\n"
               b"X2 OUT IN VSS VSS nfet W=4 L=1 nf=4\n.ends")
        with self.assertRaises(ValueError):
            ps.constraints(raw, "T")
        r = ps.constraints(raw, "T", {"x_mos": ["nfet"], "total_width_models": ["nfet"]})
        self.assertEqual(r["match"]["mirror:X1|X2"]["members"], ["X1", "X2"])

    def test_legacy_blind(self):
        raw = b".SUBCKT T A B\nMM0 A A B B NM w=1u l=400n m=2\n.ENDS"
        ref = ps.constraints(raw, "T")
        legacy = {"source": {"M0": ["nmos", 0.4, 1, 2, ["A", "A", "B", "B"]]},
                  "net": {"A": {"layers": [1, 2], "endpoints": ["M0.G", "M0.D"]},
                          "B": {"endpoints": ["M0.B", "M0.S"]}}}
        p, notes = ps.migrate(legacy, ref)
        self.assertIn("legacy model", notes[0])
        self.assertEqual(p["nets"]["A"]["layers"], ["M1", "M2"])
        self.assertEqual(pg.check(p, ref)["first_blocked_gate"], "G1")
        legacy["net"]["A"]["endpoints"].pop()
        with self.assertRaises(ValueError):
            ps.migrate(legacy, ref)

    def test_old_gate_plan(self):
        d, notes = ps.migrate({"nets": {"FB": {"layers": ["M1"]}}}, self.ref)
        self.assertEqual(d["nets"]["FB"]["layers"], ["M1"])
        self.assertTrue(notes)
        self.assertFalse(pg.check(d, self.ref)["gates"]["G1"])

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = Path(tmp)/"plan.json"
            args = ["--cdl", str(EX/"plan.cdl.example"), "--top", "DEMO"]
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(pg.main(args+["--init", "--out", tmp+"/draft"]), 0)
                self.assertEqual(pg.main(args+["--init", "--out", tmp+"/draft"]), 2)
                self.assertEqual(pg.main(args+[tmp+"/draft/plan.json"]), 1)
                inp.write_text('{"a": 2, "a": 1}')
                self.assertEqual(pg.main(args+[str(inp)]), 2)
                for pitch in (0, -1, None, "bad"):
                    self.p["channels"]["bus"]["pitch"] = pitch
                    inp.write_text(json.dumps(self.p))
                    self.assertEqual(pg.main(args+[str(inp)]), 2)
                self.p["channels"]["bus"]["pitch"] = 2
                self.fb["C_fF_max"] = None
                inp.write_text(json.dumps(self.p))
                self.assertEqual(pg.main(args+[str(inp), "--out", tmp+"/check"]), 1)
                self.assertEqual(ps.loads((Path(tmp)/"check/plan_gate.json").read_bytes())["first_blocked_gate"], "G1")
            cmd = [sys.executable, "-I", "-S", pg.__file__, str(EX/"plan.json.example")]
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)
            self.assertEqual(subprocess.run(cmd+args, capture_output=True).returncode, 0)
