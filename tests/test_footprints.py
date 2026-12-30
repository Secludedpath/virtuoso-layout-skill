"""Measured placement and routing failures must not fall back to synthetic geometry."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout"
EX = SKILL / "assets/examples"
sys.path.insert(0,str(SKILL/"scripts"))
import footprints
import layout_ir
from layout_ir import digest
import native_site

try:
    import klayout.db
    import ir_to_skill
    import layout_flow as flow
except ImportError:
    klayout = None

RAW = (EX/"ota5.cdl.example").read_bytes()
FP = native_site.read(EX/"footprints.json.example")
SITE = native_site.read(EX/"site.json.example")
MODELS = {"N":"n","P":"p"}


def seal(fp):
    fp["probe_sha256"] = digest({k:v for k,v in fp.items() if k!="probe_sha256"})
    return fp


class Protocol(unittest.TestCase):
    def test_binding_and_conflicting_specs(self):
        fp = deepcopy(FP)
        fp["grid"] *= 2
        with self.assertRaisesRegex(ValueError,"probe_sha256"):
            footprints.validate(fp)
        fp = deepcopy(FP)
        fp["devices"]["copy"] = fp["devices"]["pair_n"]
        with self.assertRaisesRegex(ValueError,"duplicate"):
            footprints.validate(seal(fp))

    def test_malformed_or_shorting_access(self):
        for bad in ("off_grid","overlap","missing","tiny","multiplicity","numeric","orientation"):
            with self.subTest(case=bad):
                fp = deepcopy(FP)
                d = fp["devices"]["pair_n"]
                if bad=="off_grid":
                    d["core_box"][0] += 1
                elif bad=="overlap":
                    d["terminals"]["D"][0]["box"][2] += 1480
                elif bad=="missing":
                    d["terminals"].pop("B")
                elif bad=="tiny":
                    d["terminals"]["D"][0]["box"][2] -= 200
                elif bad=="multiplicity":
                    d["resolved_params"]["m"] = 4
                elif bad=="numeric":
                    d["resolved_params"]["w"] = .000002
                else:
                    d["allowed_orients"] = ["R90"]
                with self.assertRaises(ValueError):
                    footprints.validate(seal(fp))

    def test_transform_signed_origin(self):
        r = [-20,30,110,270]
        for orient,box in [("R0",[80,230,210,470]), ("MY",[-10,230,120,470]),
                           ("MX",[80,-70,210,170]), ("R180",[-10,-70,120,170])]:
            self.assertEqual(footprints.transform(r,orient,[100,200]),box)


@unittest.skipUnless(klayout,"requires klayout.db")
class FootprintFlow(unittest.TestCase):
    def draft(self,fp=FP,policy=None):
        return flow.draft(RAW,"OTA5",policy or {},MODELS,footprints=fp)[1:]

    def checked(self,fp=FP,plan=None):
        roles,initial = self.draft(fp)
        ir,rc,geo = flow.calculate(plan or initial,roles,MODELS,"measured",{},"right",{},footprints=fp)
        self.assertFalse(geo["issues"], geo["issues"][:2])
        self.assertNotEqual(rc["status"],"FAIL")
        return ir

    def test_actual_origin_windows_and_row_pitch(self):
        ir = self.checked()
        self.assertEqual(ir["footprints_sha256"],digest(FP))
        self.assertEqual(ir["dbu_per_um"],2000)
        pitches = set()
        for key,u in ir["instances"].items():
            dev = FP["devices"][u["spec_key"]]
            self.assertEqual(u["box"], footprints.transform(dev["bbox"],u["orient"],u["origin_xy"]))
            self.assertNotEqual(u["origin_xy"],u["box"][:2])
            pitches.add(u["slot"][2]-u["slot"][0])
            t = ir["terminals"][key+".G.0"]
            self.assertEqual(t["access_box"],footprints.transform(
                dev["terminals"]["G"][0]["box"],u["orient"],u["origin_xy"]))
        self.assertEqual(len(pitches),3)
        self.assertEqual({u["orient"] for u in ir["instances"].values()},{"MY","R0"})
        self.assertTrue(any(s["layer"]=="M1" and s["id"].startswith("local.")
                            and s["a"][1]==s["b"][1] for s in ir["segments"]))

    def test_measured_not_blocked_by_synthetic_intermediate(self):
        _,p = self.draft(policy={"limits":{"gap_frac":.01}})
        self.assertEqual(p["limits"]["gap_frac"],.01)

    def test_resize_scale_and_missing_spec(self):
        ir = self.checked()
        fp = deepcopy(FP)
        fp["dbu_per_um"] *= 2
        fp["devices"]["load_p"]["bbox"][2] += 1200
        larger = self.checked(seal(fp))
        self.assertGreater(larger["frame"][2],ir["frame"][2])
        del fp["devices"]["pair_n"]
        with self.assertRaisesRegex(ValueError,"missing measured"):
            self.draft(seal(fp))

    def test_m2_access_and_flipped_rows(self):
        fp = deepcopy(FP)
        fp["devices"]["pair_n"]["terminals"]["D"][0]["layer"] = "M2"
        for dev in fp["devices"].values():
            dev["allowed_orients"] = ["MX","R180"]
        ir = self.checked(seal(fp))
        self.assertEqual({u["orient"] for u in ir["instances"].values()},{"MX","R180"})
        self.assertTrue(any(v["id"].startswith("transition.") for v in ir["vias"]))

    def test_supply_width_and_grid(self):
        _,plan = self.draft()
        plan["nets"]["VSS"]["widths"] = {"M1":280,"M2":280}
        ir = self.checked(plan=plan)
        self.assertEqual({s["width"] for s in ir["segments"] if s["net"]=="VSS"},{280})
        for width in (True,0,200,241):
            plan["nets"]["VSS"]["widths"]["M1"] = width
            with self.assertRaisesRegex(ValueError,"illegal"):
                self.checked(plan=plan)

    def test_array_export_and_readback(self):
        fp = deepcopy(FP)
        # Expand the local landing along with the 2x2 cut group.
        dev = fp["devices"]["bias_n"]
        a,b,c,d = dev["terminals"]["G"][0]["box"]
        dev["terminals"]["G"][0]["box"] = [a-180,b-240,c+180,d+40]
        dev["core_box"][3] -= 100
        roles,p = self.draft(seal(fp))
        p["nets"]["BIAS"]["via_array"] = [2,2]
        footprints.fit(p,roles,fp)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"run"
            for review in [False,True]:
                r = flow.run(out,RAW,"OTA5",supplied=p,footprints=fp,reviewing=review)
                self.assertEqual(r["status"],"PASS",r["issues"])
            ir_path = out/"c00/ir.json"
            ir = native_site.read(ir_path)
            v = next(v for v in ir["vias"] if v["net"]=="BIAS")
            self.assertEqual(len(list(layout_ir.cut_centers(ir,v))),4)
            text,_ = ir_to_skill.compile_package(ir_path,SITE)
            self.assertIn('list("cutRows" 2) list("cutColumns" 2)',text)

    def test_insufficient_collectors(self):
        fp = deepcopy(FP)
        fp["devices"]["load_p"]["terminals"]["D"].pop()
        with self.assertRaisesRegex(ValueError,"insufficient measured collector"):
            self.checked(seal(fp))

    def test_supplied_block_pitch_and_finger_width(self):
        for case,reason in [("pitch","pitch"),("block","different blocks"),("width","finger width")]:
            with self.subTest(case=case):
                _,p = self.draft()
                if case=="pitch":
                    p["channels"]["rails"].update(pitch=.005,width=.05)
                elif case=="block":
                    p["devices"]["M2"]["block"]="load"
                else:
                    p["collect"]["M4.D"].update(finger_um=.4,taps_um=[.2])
                with self.assertRaisesRegex(ValueError,reason):
                    self.checked(plan=p)

    def test_no_silent_mirror_or_synthetic_fallback(self):
        raw = (EX/"mirror2.cdl.example").read_bytes()
        with self.assertRaisesRegex(ValueError,"five"):
            flow.draft(raw,"MIRROR2",{},MODELS)
        with self.assertRaises(ValueError):
            flow.draft(raw.replace(b"OUT IREF",b"OUT OUT"),"MIRROR2",{},MODELS,footprints=FP)
