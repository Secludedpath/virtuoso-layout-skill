"""Text-only integration. The fixture emulates a tiny subset of emitted database calls."""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout"
SCRIPTS = SKILL / "scripts"
EX = SKILL / "assets/examples"
sys.path.insert(0,str(SCRIPTS))

import ir_review
from layout_ir import digest
import native_site
import oa_readback

try:
    import klayout.db
except ImportError:
    klayout = None

SITE = native_site.read(EX / "site.json.example")
FP = native_site.read(EX / "footprints.json.example")
ARCHIVE = b"SYNTHETIC MOCK DATABASE. No OA was created."


def simulated_table(il, top):
    """Decode emitted decimal coordinates plus the fixture's independent cell masters.
    Never pass the IR to the mock database. This tests the emitter, not Virtuoso.
    """
    scale = FP["dbu_per_um"]
    rows = [["OA",SITE["library"],top,SITE["view"],FP["tech"],scale,FP["grid"],digest(SITE)]]
    masters = {v["cell"]:k for k,v in SITE["devices"].items()}
    def values(line):
        return re.findall('"([^"]*)"',line)
    def coordinates(line):
        values = []
        for x,y in re.findall(r"list\(([-.0-9]+) ([-.0-9]+)\)",line):
            for a in (x,y):
                n = Decimal(a)*scale
                if n != int(n):
                    raise ValueError("off DBU")
                values.append(int(n))
        return values

    for line in il.splitlines():
        line = line.strip()
        if line.startswith("master=dbOpen"):
            model = masters[values(line)[1]]
        elif line.startswith("args=list"):
            params = {k:json.loads(v) for k,v in
                      re.findall(r'list\("(\w+)" "\w+" ([^ )]+)\)',line)}
        elif line.startswith("inst=dbCreateParamInst"):
            uid,orient = values(line)
            x,y = coordinates(line)
            spec, = [d for d in FP["devices"].values()
                     if d["model"]==model and d["resolved_params"]==params]
            def world(box):
                a,b,c,d = box
                if orient in ("MY","R180"):
                    a,c = -c,-a
                if orient in ("MX","R180"):
                    b,d = -d,-b
                return [x+a,y+b,x+c,y+d]
            rows.append(["INST",uid,model,orient,x,y,*world(spec["bbox"])])
            for k,v in params.items():
                rows.append(["CDF",uid,k,json.dumps(v)])
            for pin,windows in spec["terminals"].items():
                for w in reversed(windows):
                    rows.append(["ACCESS",uid,pin,SITE["layers"][w["layer"]][0],*world(w["box"])])
        elif "dbCreateConnByName(" in line:
            net,pin = values(line)[:2]
            rows.append(["END",uid,pin,net])
        elif line.startswith("viaDef=techFind"):
            via_name, = values(line)
        elif line.startswith("fig=dbCreateVia"):
            n,m = re.findall(r'"cut\w+" (\d+)',line)
            fig = ["VIA",via_name,n,m,*coordinates(line)]
        elif line.startswith("fig=dbCreateRect"):
            fig = ["RECT",*values(line),*coordinates(line)]
        elif line.startswith("dbAddFigToNet("):
            net, = values(line)
            rows.append([fig[0],net,*fig[1:]])
        elif "dbCreatePin(" in line:
            rows.append(["PORT",values(line)[0],net,*fig[1:]])
        elif "dbCreateLabel(" in line:
            layer,purpose,name = values(line)[:3]
            rows.append(["LABEL",name,layer,purpose,*coordinates(line)])
    return "\n".join("\t".join(map(str,row)) for row in rows+[["DONE"]])+"\n"


@unittest.skipUnless(klayout,"requires klayout.db")
class NativeRoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.out = Path(tmp.name)
        cls.cmd = ["--cdl",EX/"ota5.cdl.example","--top","OTA5",
                   "--rc",EX/"early-rc.json.example","--footprints",EX/"footprints.json.example",
                   "--run",cls.out/"build"]
        cls.ir = cls.out/"build/c00/ir.json"
        cls.il = cls.out/"build_candidate.il"
        cls.oa = cls.out/"mock.bin"
        cls.oa.write_bytes(ARCHIVE)
        cls.obs = cls.out/"observation.json"
        cls.table = cls.out/"readback.tsv"
        cls.build = cls.run_cli("layout_flow","build",*cls.cmd)
        cls.summary = cls.run_cli("ir_to_skill","--ir",cls.ir,"--site",EX/"site.json.example","--out",cls.il)
        cls.table.write_text(simulated_table(cls.il.read_text(encoding="utf8"),"OTA5"),encoding="utf8")
        cls.run_cli("oa_readback","--site",EX/"site.json.example","--top","OTA5","--out",cls.obs,
                    "--table",cls.table,"--oa",cls.oa,"--ir-sha256",cls.summary["ir_sha256"])
        cls.record = native_site.read(cls.obs)

    @classmethod
    def run_cli(cls,script,*args,code=0):
        proc = subprocess.run([sys.executable,"-B",str(SCRIPTS/(script+".py")),*map(str,args)],
                              cwd=cls.out,capture_output=True)
        if proc.returncode != code:
            raise AssertionError((proc.stderr,proc.stdout[-600:]))
        return json.loads(proc.stderr if code == 2 else proc.stdout)

    def test_frozen_comparison_is_separate_and_read_only(self):
        opts = ["--cdl",EX/"ota5.cdl.example","--top","OTA5","--run",self.ir.parent,
                "--oa",self.oa,"--observation",self.obs,"--frozen-ir-sha256",self.summary["ir_sha256"]]
        result = self.run_cli("layout_flow","review",*opts)
        self.assertEqual((result["scope"],result["observation"],result["release"]),
                         ("FROZEN_OA_COMPARISON","MATCH","HOLD"))
        self.assertFalse(result["geometry_replayed"] or result["signoff"])
        for bad in (opts[:-1]+["0"*64], opts+["--rc",EX/"early-rc.json.example"],
                    opts+["--cdl",EX/"mirror2.cdl.example"]):
            self.run_cli("layout_flow","review",*bad,code=2)
        self.run_cli("layout_flow","build",*opts,code=2)
        changed = deepcopy(self.record)
        changed["observed"]["vias"].pop()
        path = self.out/"frozen-change.json"
        path.write_text(json.dumps(changed),encoding="utf8")
        mismatch = self.run_cli("layout_flow","review",*opts,"--observation",path,code=1)
        self.assertIn("MISSING observed/vias",str(mismatch["issues"]))

    def test_frozen_comparison_rejects_wrong_finger_count_even_if_repinned(self):
        dest = self.out/"repinned"
        dest.mkdir()
        (dest/"plan.json").write_bytes((self.ir.parent/"plan.json").read_bytes())
        ir = native_site.read(self.ir)
        next(iter(ir["instances"].values()))["resolved_params"]["nf"] += 1
        (dest/"ir.json").write_text(json.dumps(ir),encoding="utf8")
        proc = subprocess.run([sys.executable,"-B",str(SCRIPTS/"layout_flow.py"),"review",
                               "--cdl",str(EX/"ota5.cdl.example"),"--top","OTA5","--run",str(dest),
                               "--oa",str(self.oa),"--observation",str(self.obs),"--frozen-ir-sha256",
                               digest(ir)],capture_output=True)
        self.assertEqual(proc.returncode,2)
        self.assertIn(b"source unit counts changed",proc.stderr)

    def review(self,mutate=None):
        path = self.obs
        if mutate:
            record = deepcopy(self.record)
            mutate(record["observed"])
            path = self.out/"mutation.json"
            path.write_text(json.dumps(record),encoding="utf8")
        return self.run_cli("layout_flow","review",*self.cmd,"--observation",path,
                            "--oa",self.oa,code=int(mutate is not None))

    def test_cli_ota_reopens_emitted_coordinates_without_ir_in_collector(self):
        self.assertEqual(self.build["scope"],"NATIVE_CANDIDATE")
        self.assertEqual(self.summary["rc"],"PASS")
        self.assertEqual(self.record["kind"],"NORMALIZED_OA_V1")
        self.assertEqual(self.record["oa_sha256"],digest(ARCHIVE))
        self.assertEqual(self.record["ir_sha256"],digest(native_site.read(self.ir)))
        result = self.review()
        self.assertEqual(result["normalized_observation"],"MATCH")
        self.assertEqual(result["native"],"NOT_RUN")
        self.assertEqual(result["release"],"HOLD")
        self.assertFalse(result["signoff"])

    def test_reference_routing_does_not_hide_electrical_increases(self):
        baseline,_,control = self.build["trials"]
        self.assertEqual(control["name"],"all_drops")
        self.assertEqual(baseline["wire_um"],control["wire_um"])
        self.assertLess(baseline["vias"],control["vias"])
        current = native_site.read(self.ir)
        reference = native_site.read(self.out/"build/c02/ir.json")
        for field in ("ports","terminals","instances","frame"):
            self.assertEqual(current[field],reference[field])
        for rail in ("VDD","VSS"):
            self.assertEqual([v for v in current["vias"] if v["net"]==rail],
                             [v for v in reference["vias"] if v["net"]==rail])
        delta = native_site.read(self.out/"build/c02/local-links.json")
        self.assertTrue(delta["rc_complete"])
        self.assertIn("input/delta_neighbor_fF/NREF",delta["increases"])
        self.assertIn("REVIEW_INCREASES",baseline["hold"])

    def test_readonly_batch_template(self):
        text = oa_readback.readback_skill(SITE,"OTA5")
        self.assertIn('"maskLayout" "r"',text)
        for forbidden in ("dbSave(","dbCreate","dbOpenCellView(","ir.json","geGet","input.0.0"):
            self.assertNotIn(forbidden,text)
        for expected in ("cv~>vias","~>instTerms","dbTransformBBox","cdfGetInstCDF","dbClose(cv)"):
            self.assertIn(expected,text)
        self.assertEqual(text.count("("),text.count(")"))
        with self.assertRaises(ValueError):
            oa_readback.readback_skill(SITE,'a") exit()')

    def test_cli_grid_orientation_and_via_tampering(self):
        uid = "input.0.0"
        def move(obs):
            obs["instances"][uid]["origin_xy"][0] += FP["grid"]
        def flip(obs):
            obs["instances"][uid]["orient"] = "MY"
        def lose(obs):
            obs["vias"].pop()
        for mutation,field in [(move,"instances/"+uid+"/origin_xy/0"),
                               (flip,"instances/"+uid+"/orient"),(lose,"vias/")]:
            with self.subTest(field=field):
                report = self.review(mutation)
                self.assertEqual(report["normalized_observation"],"FAIL")
                self.assertIn("observed/"+field,report["first_issue"])

    def test_equivalent_splits_and_si_spelling(self):
        record = deepcopy(self.record)
        data = record["observed"]
        metal = data["shapes"]
        first = metal.pop()
        a,b,c,d = first["box"]
        x = (a+c)//2
        metal.extend([dict(first,box=[a,b,x,d]),dict(first,box=[x,b,c,d])])
        metal.reverse()
        data["vias"].reverse()
        data["instances"]["input.0.0"]["resolved_params"]["w"] = "2e-6"
        ir = native_site.read(self.ir)
        self.assertFalse(ir_review.compare_observation(ir,record,ARCHIVE))
        metal[0]["net"] = "wrong"
        self.assertIn("METAL observed/shapes/",str(ir_review.compare_observation(ir,record,ARCHIVE)))

    def test_cdf_terminal_layer_and_via_count(self):
        ir = native_site.read(self.ir)
        for key,path,new in [
            ("instances",["input.0.0","resolved_params","w"],"3u"),
            ("instances",["input.0.0","pins","G"],"OUT"),
            ("terminals",["input.0.0.D",0,"layer"],"M2"),
            ("vias",[0,"cols"],2), ("shapes",[0,"layer"],"M2"),
            ("ports",["BIAS","box",0],0)]:
            with self.subTest(key=key):
                record = deepcopy(self.record)
                entry = record["observed"][key]
                for k in path[:-1]:
                    entry = entry[k]
                entry[path[-1]] = new
                issues = ir_review.compare_observation(ir,record,ARCHIVE)
                self.assertIn("observed/"+key+"/",str(issues))

    def test_archive_and_capture_binding(self):
        ir = native_site.read(self.ir)
        table = self.table.read_text(encoding="utf8")
        for bad in (table[:-4],table.replace("OA\t","OA\tfake"),table.replace("LABEL\t","BAD\t")):
            with self.assertRaises(ValueError):
                oa_readback.normalize(SITE,"OTA5",bad,ARCHIVE,digest(ir))
        with self.assertRaisesRegex(ValueError,"saved OA"):
            ir_review.compare_observation(ir,self.record,b"different archive")
        with self.assertRaisesRegex(ValueError,"stale"):
            ir_review.compare_observation(ir,dict(self.record,ir_sha256="f"*64),ARCHIVE)

    def test_two_mos_mirror_same_cli_and_emitter(self):
        out = self.out/"mirror"
        cmd = ["--cdl",EX/"mirror2.cdl.example","--top","MIRROR2",
               "--footprints",EX/"footprints.json.example","--run",out]
        report = self.run_cli("layout_flow","build",*cmd)
        self.assertEqual(report["trials"][0]["units"],8)
        self.assertEqual(report["trials"][0]["rc"],"UNKNOWN")
        script = out/"candidate.il"
        meta = self.run_cli("ir_to_skill","--ir",out/"c00/ir.json",
                            "--site",EX/"site.json.example","--out",script)
        self.assertEqual(meta["release"],"HOLD")
        table = simulated_table(script.read_text(encoding="utf8"),"MIRROR2")
        record = oa_readback.normalize(SITE,"MIRROR2",table,ARCHIVE,meta["ir_sha256"])
        self.assertFalse(ir_review.compare_observation(native_site.read(out/"c00/ir.json"),record,ARCHIVE))
