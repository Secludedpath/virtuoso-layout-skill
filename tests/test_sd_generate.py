"""Pre-emission tests use real rectangular IR, not a preselected fixture."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

skill = Path(__file__).resolve().parents[1]/"skills/virtuoso-layout"
sys.path.insert(0,str(skill/"scripts"))
from layout_ir import digest
from plan_source import loads
import sd_generate as gen


def build(columns, count):
    rowdata=loads((skill/"assets/examples/diffusion-rows.json.example").read_bytes())
    row=rowdata["rows"][0]
    ir=dict(instances={},segments=[],vias=[],grid=1,dbu_per_um=1000,diffusion_rows=rowdata,
            rules={"vias":{"M1:M2":{"pitch":4,"size":2}},"via_enclosure":{"M1":1,"M2":1}})
    plan=dict(schematic={"ports":[]},devices={},match={"pair":{"members":["A","B"],"rows":["AABBBBAABBAAAABB"]}},
              nets={"TAIL":dict(endpoints=["A.S","B.S"],layers=["M1","M2"])})
    for u in row["units"]:
        dev=u["device"]
        plan["devices"][dev]=dict(units=8,kind="M",params={"l":"8n"},model=u["model"],pins=u["pins"])
        ir["instances"][u["id"]]=dict(device=dev,model=u["model"],orient=u["orient"],polarity=u["polarity"],
            pins=u["pins"],box=u["od"],resolved_params=dict(nf=2,m=1,w="60n",l="8n"))
        for edge in ("left","right"):
            original=u[edge]["contacts"]
            if columns==2:
                u[edge]["contacts"]=[[x+dx,y] for x,y in original for dx in (-2,2)]
    ir["plan_sha256"]=digest(plan)
    ir["segments"].append(dict(layer="M2",net="TAIL",a=[40,90],b=[320,90],width=8))
    for a in row["units"][:-1]:
        xs=sorted({x for x,y in a["right"]["contacts"]})
        mid=(xs[-1]+xs[0])//2
        ir["segments"].append(dict(layer="M1",net="TAIL",a=[mid,30],b=[mid,90],width=10))
        for x in gen.landing(xs,count,4,1):
            ir["vias"].append(dict(net="TAIL",lower="M1",upper="M2",size=2,xy=[x,90]))
    return dict(ir=ir,plan=plan)


class Generation(unittest.TestCase):
    def setUp(self):
        self.limits=dict(cont_uA=60,via12_uA=100,min_cont=1,min_via12=1,
                         R_ohm=5,C_fF=10,delta_R_ohm=.4,delta_C_fF=.3,drop_uV=300)
        self.current=90
        self.skew=.1
        self.cap=5

    def evidence(self,key,seam,artifact):
        g=seam["geometry"]
        return (dict(limits=self.limits,condition="synthetic",access="normal",
                     left_uA=self.current/2,right_uA=self.current/2),
                dict(capacity_uA=300,collector_uA=self.current,extra_via_reason="split test",
                     m1_limit="remote multi-unit rail",R_ohm=1,C_fF=self.cap if g["cont_columns"]==1 else 6,
                     delta_R_ohm=self.skew if g["cont_columns"]==1 else .1,delta_C_fF=.1))

    def verify(self,expected,method=build):
        result,report=gen.generate(method,self.evidence)
        self.assertEqual(report["chosen"],expected,report)
        self.assertFalse(report["signoff"])
        if not expected:
            self.assertIsNone(result)
            return
        self.assertEqual(len(result["ir"]["vias"]),7*int(expected[-1]))
        self.assertEqual(gen.verify_choice(result["ir"],result["plan"]),"PASS")
        return result

    def test_current_actually_changes_ir(self):
        self.verify("c1v1")
        self.current=110
        self.verify("c1v2")
        self.current=140
        self.verify("c2v2")
        self.current=250
        self.verify(None)

    def test_coverage_and_rc_change_selection(self):
        self.limits["min_cont"]=3
        self.verify("c2v1")
        self.limits["min_cont"]=1
        self.skew=.8
        self.verify("c2v1")
        self.skew=.1
        self.cap=11
        self.verify("c2v1")
        self.limits["drop_uV"]=50
        self.verify(None)

    def test_missing_ratings_only_explicit_experiment(self):
        self.limits["via12_uA"]=None
        self.verify(None)
        self.limits["min_via12"]=2
        result,d=gen.generate(build,self.evidence,allow_geometry_trial=True)
        self.assertEqual((d["chosen"],d["status"],d["mode"]),("c1v2","UNKNOWN","GEOMETRY_TRIAL"))
        self.assertEqual(gen.verify_choice(result["ir"],result["plan"]),"UNKNOWN")

    def test_no_duplicate_geometry_for_different_via_counts(self):
        self.limits["min_via12"]=2
        self.verify(None,lambda c,v:build(c,1))

    def test_off_axis_or_displaced_cuts_are_not_ranked(self):
        def unbalanced(c,v):
            a=build(c,v)
            if c==1:
                a["ir"]["vias"][0]["xy"][1]-=1
            return a
        self.verify("c2v1",unbalanced)

    def test_block_substitution_after_selection(self):
        r=self.verify("c1v1")
        ir=deepcopy(r["ir"])
        ir["vias"].pop()
        with self.assertRaisesRegex(ValueError,"GEOMETRY_DRIFT"):
            gen.verify_choice(ir,r["plan"])
        r["ir"]["sd_selection"]["chosen"]="c2v2"
        with self.assertRaisesRegex(ValueError,"CHOICE_DRIFT"):
            gen.verify_choice(r["ir"],r["plan"])

    def test_reject_illegal_centres(self):
        self.assertEqual(gen.landing([40,60],1,20,5),[50])
        self.assertEqual(gen.landing([50],2,20,5),[40,60])
        with self.assertRaisesRegex(ValueError,"OFF_GRID"):
            gen.landing([50],2,15,5)
