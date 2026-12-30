"""Synthetic diffusion seam checks, including a pair of electrically tied end dummies."""
from copy import deepcopy
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1]/"skills"/"virtuoso-layout"
EX = SKILL/"assets"/"examples"
sys.path.insert(0,str(SKILL/"scripts"))
import diffusion_share as ds
from layout_ir import digest
from plan_source import loads

try:
    import klayout.db
except ImportError:
    klayout = None


def sample():
    return loads((EX/"diffusion-rows.json.example").read_bytes())


def with_mos():
    data = sample()
    r = data["rows"][0]
    # Only the left neighbor owns the contact at each junction. Adjacent
    # process windows meet exactly, so the two dummy OD lengths differ.
    for u in r["units"]:
        u["od"][0] += 10
        u["left"]["contacts"] = []
    for d,x,box in zip(r["dummies"],[10,350],[[-5,20,25,80],[345,20,365,80]]):
        d.update(id=d["side"],kind="mos",tie="TAIL",pins=dict(D="TAIL",G="TAIL",S="TAIL",B="LO"),
                 length=8,model="CORE",well="WELL_A",polarity="n",orient="R0",box=box,
                 left=dict(pin="D",net="TAIL",contacts=[] if x==350 else [[0,40],[0,60]]),
                 right=dict(pin="S",net="TAIL",contacts=[[x+10,40],[x+10,60]]))
    return data


def bind(data):
    r = data["rows"][0]
    plan = dict(devices={},match={"pair":dict(members=["A","B"],rows=["AABBBBAABBAAAABB"])})
    ir = dict(instances={},dbu_per_um=1000,diffusion_rows=data)
    for u in r["units"]+r["dummies"]:
        dummy = u.get("kind")=="mos"
        rec = {k:deepcopy(u[k]) for k in ("orient","model","polarity","pins")}
        if not dummy:
            plan["devices"][u["device"]] = dict(units=8,model=u["model"],pins=deepcopy(u["pins"]))
        ir["instances"][u["id"]] = dict(rec,device=u.get("device",u["id"]),dummy=dummy,
                    box=u.get("box",u.get("od")),resolved_params=dict(nf=len(u["gates"]),m=1,w="60n",l="8n"))
    ir["plan_sha256"] = digest(plan)
    return ir,plan


def series_stack():
    row = dict(id="stack",mode="cross_device",pitch=20,match=[],dummies=[],units=[],allow_sd=True,
               probe_sha256=digest(b"synthetic native seam"),abutment="series")
    row["contactless_ds"] = [dict(units=["u1","u2"],net="MID",native_supported=True,
                                  sd_legal=True,probe_sha256=row["probe_sha256"])]
    for i in (1,2):
        source,drain = ("LO","MID") if i==1 else ("MID","OUT")
        x = (i-1)*20
        row["units"].append(dict(id=f"u{i}",device=f"M{i}",model="CORE",polarity="n",well="W",
            body="LO",orient="R0",od=[x,20,x+20,80],gates=[x+10],length=8,
            pins=dict(D=drain,G=f"G{i}",S=source,B="LO"),
            left=dict(pin="S",net=source,contacts=[[4,40]] if i==1 else []),
            right=dict(pin="D",net=drain,contacts=[[36,40]] if i==2 else [])))
    data = dict(version=1,rows=[row])
    ir,plan = bind(data)
    plan.update(match={},schematic=dict(ports=["G1","G2","LO","OUT"]),
                nets={"MID":dict(endpoints=["M1.D","M2.S"])},collect={})
    for dev in plan["devices"].values():
        dev.update(units=1,kind="M")
    ir.update(plan_sha256=digest(plan),ports={},terminals={},segments=[],vias=[])
    return data,ir,plan


class DiffusionRows(unittest.TestCase):
    def setUp(self):
        self.data = sample()
        self.r = self.data["rows"][0]
        self.units = self.r["units"]

    def blocked(self, name, *args):
        result = ds.check(*(args or (self.data,)))
        self.assertEqual(result["status"],"FAIL")
        self.assertIn(name,str(result["issues"]))

    def test_native_seams_and_no_double_count(self):
        for data,total,seams in ((sample(),18,7),(with_mos(),22,9)):
            result = ds.check(data)
            self.assertEqual(result["status"],"PASS",result)
            self.assertFalse(result["signoff"])
            self.assertEqual(result["release"],"HOLD")
            row = result["rows"][0]
            self.assertEqual((row["edge_contacts"],row["shared"],row["functional_shared"]),(total,seams,7))
            self.assertEqual(row["matched"][0]["second_moment_delta_dbu2"],0)

    def test_contactless_series_is_bound_and_still_on_hold(self):
        data,ir,plan = series_stack()
        self.assertTrue(ds.pure_internal_ds(ir,plan,"MID",["u2","u1"]))
        result = ds.check(data,ir,plan)
        self.assertEqual(result["status"],"PASS",result)
        self.assertEqual(result["release"],"HOLD")
        self.assertIn("VERIFY_OD_CURRENT_AND_RESISTANCE",result["hold"])
        seam = result["rows"][0]["seams"][0]
        self.assertEqual((seam["contactless_ds"],seam["physical_contacts"]),(True,0))
        self.blocked("FROZEN_ROWS_REQUIRED",data)
        self.blocked("FROZEN_ROWS_REQUIRED",data,ir)
        self.blocked("FROZEN_ROWS_REQUIRED",data,dict(ir,diffusion_rows={}),plan)
        del data["rows"][0]["contactless_ds"]
        self.blocked("UNCONTACTED_EDGE",data,ir,plan)

    def test_contactless_exception_cannot_escape_native_and_geometry_checks(self):
        for field,value in (("probe_sha256","0"*64),("native_supported",1),("sd_legal",False)):
            data,ir,plan = series_stack()
            data["rows"][0]["contactless_ds"][0][field] = value
            self.blocked("CONTACTLESS_DS_PROBE",data,ir,plan)
        data,ir,plan = series_stack()
        row = data["rows"][0]
        row["allow_sd"] = False
        self.blocked("SD_COMPATIBILITY",data,ir,plan)
        row["allow_sd"] = True
        a,b = row["units"]
        b["well"] = "OTHER"
        self.blocked("DOMAIN_CONFLICT",data,ir,plan)
        b["well"] = a["well"]
        a["right"]["contacts"] = [[18,40]]
        self.blocked("CONTACTLESS_DS_GEOMETRY",data,ir,plan)
        a["right"]["contacts"] = a["left"]["contacts"] = []
        self.blocked("UNCONTACTED_EDGE",data,ir,plan)
        row["contactless_ds"] *= 2
        self.blocked("INVALID_CONTACTLESS_PAIR",data,ir,plan)

    def test_diffusion_only_never_means_zero_current_or_a_missing_cut_pass(self):
        import share_electrical as electrical
        rows,ir,plan = series_stack()
        data = electrical.template(ir,plan)
        data.update(contacts=[[4,40],[36,40]],vias=[],finger_peak_uA={"u1":[2],"u2":[2]})
        result = electrical.check(data,ir,plan)
        self.assertEqual(result["sections"]["current"],"UNKNOWN",result)
        self.assertIn("VERIFY_OD_CURRENT_AND_RESISTANCE stack/1",result["unknown"])
        seam = result["stripes"][1]
        self.assertEqual((seam["connection"],seam["peak_uA"]),("diffusion_only",2))
        self.assertIsNone(seam["capacity_uA"])
        self.assertIsNone(seam["via_count"])
        data["finger_peak_uA"]["u1"] = [None]
        self.assertIsNone(electrical.check(data,ir,plan)["stripes"][1]["peak_uA"])
        data["contacts"].append([20,40])
        changed = electrical.check(data,ir,plan)
        self.assertEqual(changed["status"],"FAIL")
        self.assertIn("CONTACT_READBACK_CHANGED stack/1",str(changed["issues"]))

    def test_contactless_blocks_ports_branches_dummy_and_missing_evidence(self):
        changes = [
            lambda i,p:p["schematic"]["ports"].append("MID"),
            lambda i,p:i["ports"].update(alias={"net":"MID"}),
            lambda i,p:p["nets"]["MID"]["endpoints"].append("M3.D"),
            lambda i,p:p["devices"].update(M3={"pins":{"B":"MID"}}),
            lambda i,p:i["instances"].update(u3={"pins":{"G":"MID"}}),
            lambda i,p:i["instances"]["u1"].update(dummy=True),
            lambda i,p:i["instances"]["u2"]["resolved_params"].update(nf=2),
            lambda i,p:i.update(well_domains={u:dict(body_net="LO",well_type="PW",domain=u)
                                             for u in i["instances"]}),
            lambda i,p:p["devices"]["M1"].update(params=dict(nf="2")),
            lambda i,p:p["devices"]["M1"].update(units=2),
            lambda i,p:p["collect"].update({"M1.D":{"net":"MID"}}),
            lambda i,p:i["segments"].append({"net":"MID"}),
            lambda i,p:i["vias"].append({"net":"MID"}),
            lambda i,p:i["terminals"].update(site=dict(net="MID",unit="u1",endpoint="M1.D",layer="M1")),
            lambda i,p:i.pop("segments"),
            lambda i,p:p.pop("schematic"),
        ]
        for j,change in enumerate(changes):
            with self.subTest(index=j):
                data,ir,plan = series_stack()
                change(ir,plan)
                ir["plan_sha256"] = digest(plan)
                self.blocked("CONTACTLESS_DS_ENDPOINTS",data,ir,plan)
        data,ir,plan = series_stack()
        plan["changed"] = True
        self.blocked("CONTACTLESS_DS_ENDPOINTS",data,ir,plan)

    def test_wider_native_contact_seams_keep_internal_and_dummy_pitch(self):
        data = with_mos()
        row = data["rows"][0]

        def shift(u,dx,field):
            u[field][0] += dx
            u[field][2] += dx
            u["gates"] = [x+dx for x in u["gates"]]
            for side in ("left","right"):
                for cut in u[side]["contacts"]:
                    cut[0] += dx

        for i,u in enumerate(row["units"]):
            if i:
                shift(u,i*10,"od")
                u["od"][0] -= 10
                u["left"]["contacts"] = [[u["gates"][0]-10,y] for y in (40,60)]
        shift(row["dummies"][1],70,"box")
        self.blocked("ABUTMENT_PITCH",data)
        row["seam_pitch"] = 19
        self.blocked("INVALID_SEAM_PITCH",data)
        row["seam_pitch"] = 30
        self.blocked("MISSING_SEAM_PROBE",data)
        row["seam_probe_sha256"] = digest(b"wider native contact measurement")
        result = ds.check(data)
        self.assertEqual(result["status"],"PASS",result)
        self.assertEqual(result["rows"][0]["functional_shared"],7)
        single = deepcopy(data)
        single["rows"][0]["units"][1]["left"]["contacts"] = []
        self.blocked("SEAM_CONTACT_COLUMNS",single)
        shifted = deepcopy(data)
        shifted["rows"][0]["units"][1]["left"]["contacts"][0][1] += 1
        self.blocked("MATCH_EDGE_OR_CONTACT",shifted)
        outer = deepcopy(data)
        widened = outer["rows"][0]
        first,last = widened["dummies"]
        shift(first,-10,"box")
        shift(last,10,"box")
        for unit,field in ((widened["units"][0],"od"),(last,"box")):
            unit[field][0] -= 10
            unit["left"]["contacts"] = [[unit["gates"][0]-10,y] for y in (40,60)]
        self.blocked("ABUTMENT_PITCH",outer)
        widened["dummy_seam_pitch"] = 29
        self.blocked("INVALID_DUMMY_SEAM_PITCH",outer)
        widened["dummy_seam_pitch"] = 30
        self.assertEqual(ds.check(outer)["status"],"PASS",ds.check(outer))
        last["left"]["contacts"] = []
        self.blocked("SEAM_CONTACT_COLUMNS",outer)
        row["dummies"][0]["gates"][0] -= 1
        row["dummies"][1]["gates"][0] += 1
        self.blocked("ABUTMENT_PITCH",data)

    def test_independent_and_same_device(self):
        self.r.update(mode="same_device",match=[],units=self.units[1:3],dummies=[])
        self.assertEqual(ds.check(self.data)["status"],"PASS")
        self.r.update(mode="independent")
        self.blocked("SHARE_POLICY")
        self.r.update(units=self.units[:1])
        self.assertEqual(ds.check(self.data)["status"],"PASS")

    def test_equal_gate_net_does_not_allow_shorted_diffusion(self):
        a,b = self.units[:2]
        b["pins"]["G"] = a["pins"]["G"]
        b["pins"]["S"] = b["left"]["net"] = b["right"]["net"] = "OTHER"
        self.blocked("DIFFUSION_SHORT")

    def test_mixed_endpoints_require_approved_mode(self):
        self.r.update(match=[],dummies=[],units=self.units[:2])
        b = self.units[1]
        b["pins"]["D"] = b["pins"]["S"]
        b["left"]["pin"] = b["right"]["pin"] = "D"
        self.blocked("SD_COMPATIBILITY")
        self.r["allow_sd"] = True
        self.assertIn("VERIFY_MIXED_SD_MODEL",ds.check(self.data)["hold"])

    def test_proof_or_identity_missing(self):
        self.r["probe_sha256"] = ""
        self.blocked("MISSING_PROBE")
        self.r["probe_sha256"] = digest(b"sample")
        del self.r["abutment"]
        self.blocked("UNPROBED_ABUTMENT")
        self.r["abutment"] = "synthetic"
        self.units[1]["id"] = self.units[0]["id"]
        self.blocked("INSTANCE_ID")

    def test_domain_isolation(self):
        for key,other in (("well","OTHER"),("polarity","p"),("model","HV"),("body","H")):
            d = sample()
            u = d["rows"][0]["units"][2]
            u[key] = other
            if key=="body":
                u["pins"]["B"] = other
            self.blocked("DOMAIN_CONFLICT",d)

    def test_contacts_and_pitch(self):
        self.units[0]["right"]["contacts"] = self.units[1]["left"]["contacts"] = []
        self.blocked("UNCONTACTED_EDGE")
        self.units[0]["right"]["contacts"] = [[60,40]]
        self.blocked("MATCH_EDGE_OR_CONTACT")
        self.units[0]["right"]["contacts"] = [[50,40]]
        self.blocked("CONTACT_PLACEMENT")
        self.units[0]["gates"][1] -= 1
        self.blocked("GATE_PITCH")

    def test_displaced_or_unmatched_pair(self):
        self.units[2]["orient"] = "MY"
        self.blocked("MATCH_UNIT_OR_ORIENTATION")
        self.units[2]["orient"] = "R0"
        self.units[1]["device"],self.units[0]["device"] = "A","B"
        self.blocked("MATCH_CENTROID")

    def test_dummy_pair_and_false_finger(self):
        self.r["dummies"][0]["box"][0] += 1
        self.blocked("DUMMY_ASYMMETRY")
        self.r["dummies"][0]["box"][2] += 5
        self.blocked("DUMMY_CROSSES_OD")
        self.r["dummies"].pop()
        self.blocked("DUMMY_PAIR")

    def test_tied_dummy_and_partial_contact(self):
        d = with_mos()
        l,r = d["rows"][0]["dummies"]
        r["pins"]["G"] = "other"
        self.blocked("DUMMY_TERMINATION",d)
        r["pins"]["G"] = "TAIL"
        l["left"]["contacts"].pop()
        self.blocked("DUMMY_CONTACT_ASYMMETRY",d)

    def test_lde_asymmetry_preserves_hold(self):
        self.units[0]["lde"] = dict(sa=1)
        for u in self.units[1:]:
            u["lde"] = dict(sa=2)
        result = ds.check(self.data)
        self.assertIn("LDE_INCOMPLETE",result["hold"])
        self.assertIn("LDE_DIFFERENCE",result["hold"])
        self.assertEqual(result["rows"][0]["matched"][0]["lde_differences"],["sa"])

    def test_frozen_instances_and_inventory(self):
        d = with_mos()
        ir,plan = bind(d)
        self.assertEqual(ds.check(d,ir,plan)["status"],"PASS")
        bad = deepcopy(ir)
        bad["instances"]["left"]["pins"]["G"] = "unbound"
        self.blocked("IR_INSTANCE",d,bad,plan)
        bad = deepcopy(ir)
        bad["instances"]["left"]["device"] = "B"
        self.blocked("DUMMY_ALIASES_SOURCE",d,bad,plan)
        bad = deepcopy(ir)
        bad["instances"]["undocumented"] = deepcopy(ir["instances"]["left"])
        self.blocked("DUMMY_INVENTORY",d,bad,plan)
        bad = deepcopy(ir)
        bad["instances"]["F0"]["resolved_params"]["nf"] = 1
        self.blocked("IR_DIMENSIONS",d,bad,plan)
        plan["devices"]["A"]["units"] = 6
        self.blocked("STALE_PLAN",d,ir,plan)

    def test_independent_saved_comparison_and_probe_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            rows,obs,probe = [Path(td)/name for name in ("rows.json","obs.json","probe.bin")]
            rows.write_text(json.dumps(self.data),encoding="utf8")
            obs.write_bytes(rows.read_bytes())
            probe.write_bytes(b"synthetic probe")
            args = [str(rows),"--observed",str(obs),"--probe",str(probe)]
            with redirect_stdout(io.StringIO()):
                self.assertEqual(ds.main(args),0)
                probe.write_bytes(b"changed")
                self.assertEqual(ds.main(args),1)
                probe.write_bytes(b"synthetic probe")
                self.r["id"] = "other"
                obs.write_text(json.dumps(self.data),encoding="utf8")
                self.assertEqual(ds.main(args),1)

    def test_reject_malformed_objects(self):
        for v in (None,{},[],{"version":True,"rows":[]},{"version":1,"rows":[{}]}):
            self.assertEqual(ds.check(v)["status"],"FAIL")

    @unittest.skipUnless(klayout,"requires klayout.db")
    def test_frozen_oa_keeps_dummies_in_compare(self):
        import ir_review
        import layout_flow

        # A small synthetic fixture with the same logical finger counts and
        # one additional physical dummy at each end. No real OA is consumed.
        raw = (EX/"ota5.cdl.example").read_text(encoding="utf8")
        raw = raw.replace("W=2u L=0.5u M=4","W=60n L=8n M=8")
        raw = raw.replace("W=2u L=500n M=4","W=60n L=8n M=8").encode()
        _,_,plan = layout_flow.draft(raw,"OTA5",{},{"N":"n","P":"p"})
        plan["match"]["pair:M1|M2"]["rows"] = ["AABBBBAABBAAAABB"]
        data = with_mos()
        row = data["rows"][0]
        row["match"] = [["M1","M2"]]
        for u in row["units"] + row["dummies"]:
            u.update(model="N",body="VSS")
            u["left"]["net"] = u["right"]["net"] = "T"
            if "device" in u:
                u["device"] = "M1" if u["device"]=="A" else "M2"
                u["pins"] = plan["devices"][u["device"]]["pins"]
            else:
                u.update(tie="T",pins=dict(D="T",G="T",S="T",B="VSS"))
        ir,_ = bind(data)
        for name in ("M3","M4","M5"):
            spec = plan["devices"][name]
            params = spec["params"]
            ir["instances"][name] = dict(model=spec["model"],device=name,pins=spec["pins"],
                resolved_params=dict(l=params["l"],w=params["w"],nf=spec["units"],m=1),
                box=[20,20,380,120],orient="R0")
        for u in ir["instances"].values():
            u["origin_xy"] = u["box"][:2]
        ir.update(scope="NATIVE_CANDIDATE",ir_version=1,top="OTA5",tech="EXAMPLE",grid=1,
            plan_sha256=digest(plan),ports={name:dict(net=name,layer="M1",box=[0,0,4,4],xy=[2,2])
                                      for name in plan["schematic"]["ports"]},
            segments=[dict(net="T",layer="M1",width=4,a=[2,2],b=[300,2])],vias=[],
            terminals={"p":dict(unit="left",endpoint="left.S",layer="M1",access_box=[0,0,4,4])})
        archive = b"mock"
        record = dict(kind="NORMALIZED_OA_V1",ir_sha256=digest(ir),oa_sha256=digest(archive),
                      observed=ir_review.native_measurement(ir))
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            (folder/"plan.json").write_text(json.dumps(plan),encoding="utf8")

            def frozen():
                (folder/"ir.json").write_text(json.dumps(ir),encoding="utf8")
                return layout_flow.review_frozen(folder,digest(ir),raw,"OTA5",{},record,archive)

            result = frozen()
            self.assertEqual(result["observation"],"MATCH")
            self.assertEqual(result["diffusion_rows"]["rows"][0]["dummy_count"],2)
            # The saved child-seam audit is a separate top-level receipt. A
            # passing normalized shape comparison cannot hide a missing trial.
            example = loads((EX/"sd-priority.json.example").read_bytes())
            ir["sd_priority"],record["sd_priority"] = {},{}
            for a,b in zip(row["units"],row["units"][1:]):
                trial = deepcopy(example)
                candidate = trial["candidates"]["single"]
                candidate.update(same_m2=False,via12_count=0,via12=[])
                trial.update(endpoints=[a["device"]+".S",b["device"]+".S"],
                    units=[a["id"],b["id"]],plan_sha256=digest(plan),selected="single",
                    candidates={"single":candidate},left_uA=20,right_uA=20)
                key = a["id"]
                ir["sd_priority"][key] = trial
                record["sd_priority"][key] = dict(candidate,units=trial["units"],endpoints=trial["endpoints"],
                    trial_sha256=digest(trial),plan_sha256=digest(plan),cont_xy=a["right"]["contacts"],via12_xy=[])
            record["ir_sha256"] = digest(ir)
            checked = frozen()
            self.assertEqual(checked["status"],"PASS",checked["issues"])
            self.assertEqual(len(checked["sd_priority"]["seams"]),7)
            record["sd_priority"].pop(key)
            rejected = frozen()
            self.assertEqual((rejected["observation"],rejected["status"]),("MATCH","FAIL"))
            del record["sd_priority"],ir["sd_priority"]
            record["ir_sha256"] = digest(ir)
            del record["observed"]["instances"]["left"]
            self.assertEqual(frozen()["status"],"FAIL")
            del ir["diffusion_rows"]
            with self.assertRaisesRegex(ValueError,"missing frozen diffusion"):
                frozen()
