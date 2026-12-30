"""Cross-stage tests. Never access a native editor or an installed PDK."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout"
sys.path.insert(0, str(SKILL / "scripts"))
try:
    import klayout.db as k
except ModuleNotFoundError:
    k = None
else:
    import layout_flow as flow
    import ir_review
    import ir_verify
    import layout_ir
    import plan_gate

EX = SKILL / "assets/examples"
CDL = (EX / "ota5.cdl.example").read_bytes()
MODEL = json.loads((EX / "early-rc.json.example").read_bytes())
PLAN = json.loads((EX / "ota5.json.example").read_bytes())
POL = {"N":"n","P":"p"}


@unittest.skipUnless(k, "requires klayout.db")
class Integrated(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "job"

    def build(self, **kw):
        return flow.run(self.out, CDL, "OTA5", model=MODEL, **kw)

    def test_cli_from_foreign_cwd(self):
        cmd = [sys.executable, str(SKILL / "scripts/layout_flow.py")]
        args = ["--top","OTA5","--cdl",str(EX / "ota5.cdl.example"),
                "--run",str(self.out),"--rc",str(EX / "early-rc.json.example")]
        for action, code in [("build",0), ("review",0), ("build",2)]:
            res = subprocess.run(cmd+[action]+args,cwd=self.out.parent,capture_output=True)
            self.assertEqual(res.returncode,code,res.stderr)
            if not code:
                self.assertEqual(json.loads(res.stdout)["status"],"PASS")
        self.assertTrue((self.out/"c00/synthetic.gds").is_file())

    def test_trial_tradeoffs_and_ports(self):
        report = self.build()
        self.assertFalse(report["signoff"])
        a,b,c,d = report["trials"]
        self.assertLess(d["crossings_for_review"], c["crossings_for_review"])
        self.assertEqual([a["units"],a["nets"],a["terminals"]],[20,8,88])
        self.assertLess(c["wire_um"],a["wire_um"])
        self.assertIn("input/delta_C_fF",c["worsened"])
        self.assertIn("REVIEW_INCREASES",c["hold"])
        self.assertEqual(len({r["ir_sha256"] for r in (a,b,c,d)}),4)
        self.assertEqual(len({r["gds_sha256"] for r in (a,b,c,d)}),4)
        self.assertEqual(a["geometry"],"PASS")
        self.assertIn("REPACK",a["hold"])

    def test_existing_plan_and_infeasible_rejected_option(self):
        report = self.build(supplied=PLAN)
        self.assertEqual(report["trials"][0]["status"],"PASS")
        self.assertEqual(report["trials"][1]["status"],"BLOCKED")
        self.assertIn("cannot fit",report["trials"][1]["reason"])

    def test_unknown_electrical_not_zero(self):
        result = flow.run(self.out, CDL, "OTA5")
        self.assertIsNone(result["shortest_within_example_budgets"])
        rc = json.loads((self.out/"c00/estimate.json").read_bytes())
        self.assertEqual(rc["status"],"UNKNOWN")
        self.assertIsNone(rc["nets"]["OUT"]["drop_mV"])

    def test_reject_budget_before_export(self):
        plan = deepcopy(PLAN)
        plan["nets"]["INP"]["R_ohm_max"] = .001
        result = self.build(supplied=plan)
        self.assertEqual(result["status"],"FAIL")
        self.assertIn("R_ohm_max",result["first_issue"])
        self.assertFalse((self.out/"c00/synthetic.gds").exists())

    def test_unknown_topology_and_width(self):
        with self.assertRaisesRegex(ValueError,"total width"):
            flow.draft(CDL.replace(b"M=4",b"M=2 NF=2"),"OTA5",{"total_width_models":["N"]},POL)
        with self.assertRaises(ValueError):
            flow.draft(CDL.replace(b"OUT NREF", b"OUT BIAS"),"OTA5",{},POL)
        with self.assertRaisesRegex(ValueError,"planning blocked"):
            flow.draft(CDL.replace(b"2u",b"3u"),"OTA5",{},POL,PLAN)

    def test_renamed_asymmetric_size_and_new_output_side(self):
        src = b""".SUBCKT cell2 LO Y IN2 IN1 HI CTL
Mload Y gate HI HI hiFet W=2u L=1u M=2
Msrc n2 CTL LO LO lowFet W=3u L=400n M=3
Mfoo Y IN2 n2 LO lowFet W=5u L=400n M=6
Mbar gate IN1 n2 LO lowFet W=5u L=400n M=6
Mdiode gate gate HI HI hiFet W=2u L=1u M=2
.ENDS
"""
        r = flow.run(self.out,src,"cell2",{"classes":{"LO":"ground","HI":"power"}},
                     {"hiFet":"p","lowFet":"n"},output_side="left")
        self.assertEqual(r["status"],"PASS")
        self.assertEqual(r["trials"][0]["units"],19)
        ir = json.loads((self.out/"c00/ir.json").read_bytes())
        self.assertEqual(ir["ports"]["Y"]["xy"][0],800)
        self.assertEqual(r["roles"]["input"],["Mbar","Mfoo"])
        self.assertEqual(r["trials"][0]["rc"],"UNKNOWN")

    def test_gds_swap_under_same_name(self):
        self.build()
        g = self.out/"c00/synthetic.gds"
        g.write_bytes((self.out/"c01/synthetic.gds").read_bytes())
        report = self.build(reviewing=True)
        self.assertEqual(report["status"],"FAIL")
        self.assertTrue(any("STALE_IR" in x for x in report["issues"]))

    def test_missing_and_stale_records(self):
        self.build()
        d = self.out/"c00"
        (d/"estimate.json").write_bytes((self.out/"c02/estimate.json").read_bytes())
        geo = json.loads((d/"geometry.json").read_bytes())
        geo["branches"].pop("spine.0")
        geo["distances"] = {}
        (d/"geometry.json").write_text(json.dumps(geo))
        (d/"readback.json").unlink()
        issue = "\n".join(self.build(reviewing=True)["issues"])
        for field in ("estimate.json/ir_sha256","branches/spine.0","distances/","MISSING readback.json"):
            self.assertIn(field,issue)

    def test_same_candidate_changed_coordinates_or_layer_map(self):
        self.build()
        file = self.out/"c00/ir.json"
        ir = json.loads(file.read_bytes())
        ir["instances"]["input.0.0"]["box"][0] += 5
        ir["layers"]["M2"][0] += 20
        ir["dbu_per_um"] = 1
        file.write_text(json.dumps(ir))
        issues = "\n".join(self.build(reviewing=True)["issues"])
        for f in ("input.0.0/box/0","layers/M2","dbu_per_um"):
            self.assertIn(f,issues)

    def test_failed_geometry_and_missing_cut(self):
        ref,roles,plan = flow.draft(CDL,"OTA5",{},POL)
        ir = layout_ir.route(layout_ir.place(plan,roles,POL,"compact"),roles)
        ir["vias"].pop(0)
        ir["segments"][1]["layer"] = "M3"
        ir["instances"]["input.0.0"]["device"] = "M2"
        ir["instances"]["input.0.1"]["device"] = "M1"
        issue = str(ir_verify.verify(ir,plan)["issues"])
        for field in ("OPEN","LAYER","MEMBERS_OR_PITCH"):
            self.assertIn(field,issue)

    def test_measurement_binding_and_parent_flip(self):
        ref,roles,plan = flow.draft(CDL,"OTA5",{},POL)
        ir = layout_ir.route(layout_ir.place(plan,roles,POL,"compact"),roles)
        parent = dict(origin=[30000,0],orient="MY")
        obs = deepcopy(ir_review.measurement(ir))
        obs["parent_ports"] = ir_review.transformed_ports(ir["ports"],**parent)
        archive = b"synthetic readback unit test, not OA"
        data = dict(kind="NORMALIZED_OA_V1",ir_sha256=layout_ir.digest(ir),
                    oa_sha256=layout_ir.digest(archive),observed=obs)
        self.assertFalse(ir_review.compare_observation(ir,data,archive,parent))
        with self.assertRaisesRegex(ValueError,"OA"):
            ir_review.compare_observation(ir,data,b"newer",parent)
        with self.assertRaises(ValueError):
            ir_review.compare_observation(ir,ir,archive)
        pins = obs["parent_ports"]
        pins["INP"]["box"],pins["INN"]["box"] = pins["INN"]["box"],pins["INP"]["box"]
        obs["instances"]["tail.0.0"]["orient"] = "MX"
        obs["terminals"]["tail.0.1.S.0"]["xy"][1] += 5
        obs["vias"].pop(next(iter(obs["vias"])))
        issues = "\n".join(ir_review.compare_observation(ir,data,archive,parent))
        for field in ("parent_ports/INP/box","parent_ports/INN/box","orient","terminals/","vias/"):
            self.assertIn(field,issues)

    def test_selected_packing_slots(self):
        compare = json.loads((EX/"packing.json.example").read_bytes())
        slots = {k:[x,y,x+compare["units"][k][0],y+compare["units"][k][1]]
                 for k,(x,y) in compare["candidates"]["matrix"].items()}
        record = dict(comparison=compare,selected="matrix")
        self.assertEqual(ir_verify.check_packing(slots,record)["selected"],"matrix")
        record["selected"] = "row"
        with self.assertRaisesRegex(ValueError,"footprint"):
            ir_verify.check_packing(slots,record)
        record["selected"] = "matrix"
        del compare["candidates"]["stack"]
        with self.assertRaisesRegex(ValueError,"missing packing"):
            ir_verify.check_packing(slots,record)

    def test_missing_required_packing(self):
        plan = deepcopy(PLAN)
        plan["match"]["pair:M1|M2"]["pitch_um"][0] = 6.5
        res = self.build(supplied=plan)
        self.assertEqual(res["status"],"FAIL")
        self.assertIn("PACKING_REQUIRED",res["first_issue"])

    def test_unit_guard(self):
        for bad in [0.005001,1.003,"300",True]:
            with self.assertRaises(ValueError):
                layout_ir.dbu(bad)
