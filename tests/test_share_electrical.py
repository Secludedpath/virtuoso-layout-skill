"""All fixtures are synthetic. The two byte streams are placeholders for digest tests."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
import sys
import unittest


SKILL = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout"
sys.path.insert(0,str(SKILL/"scripts"))
import share_electrical as se
from layout_ir import digest
from plan_source import loads

ROOT = SKILL/"assets/examples/share-electrical"


class ShareElectrical(unittest.TestCase):
    def setUp(self):
        self.ir,self.plan,self.data = [loads((ROOT/(stem+".json.example")).read_bytes())
                                      for stem in ("ir","plan","measured")]
        self.oa,self.pex = [(ROOT/(stem+".txt.example")).read_bytes() for stem in ("oa","pex")]

    def run_check(self,data=None,**changes):
        kwargs = {"oa":self.oa,"pex":self.pex,**changes}
        return se.check(self.data if data is None else data,self.ir,self.plan,**kwargs)

    def blocked(self,reason,data=None,**changes):
        result = self.run_check(data,**changes)
        self.assertEqual(result["status"],"FAIL",result["issues"])
        self.assertIn(reason,str(result["issues"]))

    def test_full_synthetic_case_reports_each_strip_and_no_signoff(self):
        result = self.run_check()
        self.assertEqual(result["status"],"PASS",result["issues"])
        self.assertEqual(result["release"],"HOLD")
        self.assertFalse(result["signoff"])
        self.assertEqual(result["unique_strip_contacts"],38)
        self.assertEqual(len(result["stripes"]),19)
        shared = result["stripes"][3]
        self.assertEqual(len(shared["members"]),2)
        self.assertEqual((shared["peak_uA"],shared["capacity_uA"]),(2,3))
        self.assertEqual((shared["contacts_per_finger"],shared["vias_per_finger"]),(1,.5))
        self.assertEqual(result["stripes"][1]["peak_uA"],1.1)
        self.assertEqual(len(result["pairs"][0]["paths"]),4)
        self.assertAlmostEqual(result["nets"]["TAIL"]["dummy_ff"],.08)
        self.assertAlmostEqual(result["nets"]["TAIL"]["total_ff"],.595)

    def test_template_cannot_self_certify(self):
        inputs = se.template(self.ir,self.plan)
        self.assertIsNone(inputs["contacts"])
        self.assertIsNone(inputs["vias"])
        self.assertEqual(set(inputs["drains"]),set(self.data["drains"]))
        result = self.run_check(inputs)
        self.assertEqual(result["status"],"UNKNOWN")
        self.assertEqual(set(result["sections"].values()),{"UNKNOWN"})
        self.assertTrue(all(s["capacity_uA"] is None for s in result["stripes"]))
        self.assertIn("UNVERIFIED_PEX",result["unknown"])

    def test_missing_values_never_become_zero(self):
        for field in ["ratings","finger_peak_uA","drains","nets","budgets","contacts","vias","condition"]:
            partial = deepcopy(self.data)
            del partial[field]
            with self.subTest(field=field):
                self.assertEqual(self.run_check(partial)["status"],"UNKNOWN")
        result = self.run_check(oa=None,pex=None)
        self.assertEqual(result["status"],"UNKNOWN")
        self.assertEqual(set(result["sections"].values()),{"UNKNOWN"})

    def test_stale_external_rows_and_artifacts(self):
        for field in ["rows_sha256","ir_sha256","plan_sha256"]:
            stale = dict(self.data,**{field:"1"*64})
            self.blocked("STALE",stale)
        self.blocked("STALE_OA",oa=b"updated OA")
        self.blocked("STALE_PEX",pex=b"changed extraction")
        rows = deepcopy(self.ir["diffusion_rows"])
        rows["rows"][0]["id"] = "changed"
        self.blocked("STALE_ROWS",dict(self.data,rows_sha256=digest(rows)),rows=rows)

    def test_physical_cut_inventory(self):
        for name,reason in (("contacts","CONTACT_READBACK_CHANGED"),("vias","VIA_READBACK_CHANGED")):
            missing = deepcopy(self.data)
            missing[name].pop()
            self.blocked(reason,missing)
            duplicates = deepcopy(self.data)
            duplicates[name].append(duplicates[name][0])
            self.blocked("DUPLICATE_CUT",duplicates)

    def test_shared_load_and_missing_evidence_preserve_real_failure(self):
        self.data["finger_peak_uA"]["F0"] = [0,1.9]
        self.data["finger_peak_uA"]["F1"] = [1.9,0]
        del self.data["nets"]
        self.blocked("input/3/via")
        self.assertEqual(self.run_check()["sections"]["current"],"FAIL")

    def test_ratings_and_finger_count(self):
        self.data["ratings"]["parallel_factor"] = 1.01
        self.blocked("parallel_factor")
        self.data["ratings"]["parallel_factor"] = .5
        self.data["finger_peak_uA"]["F0"] = [1]
        self.blocked("FINGER_COUNT")

    def test_unsupported_route_cannot_claim_local_current_capacity(self):
        self.ir["segments"].pop(3)
        self.data["ir_sha256"] = digest(self.ir)
        result = self.run_check()
        self.assertIn("NONLOCAL_OR_SHARED_ESCAPE input/3",result["unknown"])
        self.assertIsNone(result["stripes"][3]["capacity_uA"])
        self.assertEqual(result["status"],"UNKNOWN")

    def test_only_bound_native_m1_can_restore_continuity(self):
        self.ir["segments"][2]["a"] = [40,74]
        rectangle = dict(unit="F0",endpoint="A.D",net="OA",layer="M1",box=[37,22,43,78])
        self.ir["terminals"] = {"site":dict(rectangle,xy=[40,50],access_box=rectangle["box"])}
        self.rebind()
        self.assertEqual(self.run_check()["status"],"UNKNOWN")
        self.data["native_m1"] = [rectangle]
        self.assertEqual(self.run_check(oa=None)["native_m1_count"],0)
        result = self.run_check()
        self.assertEqual((result["status"],result["native_m1_count"]),("PASS",1),result)
        for change,reason in ((dict(net="OB"),"BINDING"),(dict(endpoint="A.G"),"BINDING"),
                              (dict(layer="M2"),"BINDING"),(dict(box=[37,10,43,78]),"BOUNDS"),
                              (dict(box=[37,64,43,78]),"CONTACT")):
            with self.subTest(change=change):
                self.data["native_m1"] = [dict(rectangle,**change)]
                self.blocked("NATIVE_M1_"+reason)

    def rebind(self):
        self.ir["plan_sha256"] = digest(self.plan)
        self.data.update(plan_sha256=digest(self.plan),ir_sha256=digest(self.ir),
                         rows_sha256=digest(self.ir["diffusion_rows"]))

    def merge_drains(self,columns,keep=()):
        for segment in self.ir["segments"]:
            if segment["a"][0] in columns:
                segment["b"][1] = 104
        self.ir["segments"].append(dict(net="OA",layer="M1",a=[min(columns),104],
                                        b=[max(columns),104],width=6))
        remove = set(columns)-set(keep)
        self.ir["vias"] = [v for v in self.ir["vias"] if v["xy"][0] not in remove]
        self.data["vias"] = [v for v in self.data["vias"] if v[1] not in remove]
        self.rebind()

    def test_only_m1_when_all_endpoints_close_without_upper_layers(self):
        self.plan.update(schematic=dict(ports=[]))
        self.ir.update(ports={},terminals={})
        self.data["ratings"]["m1_uA_per_um"] = 2000
        self.merge_drains([40,160,240,280])
        result = self.run_check()
        self.assertEqual(result["status"],"PASS",result)
        groups = [g for g in result["via_groups"] if g["net"]=="OA"]
        self.assertEqual(len(groups),1)
        local = groups[0]
        self.assertEqual((local["connection"],local["via_count"],local["peak_uA"]),("local_m1",0,8))
        self.assertNotIn("via",local["limits_uA"])
        self.plan["schematic"]["ports"].append("OA")
        self.rebind()
        self.assertEqual(self.run_check()["status"],"UNKNOWN")
        self.ir["ports"]["OA"] = dict(net="OA",layer="M1",xy=[160,104])
        self.rebind()
        self.assertEqual(self.run_check()["status"],"PASS")
        self.ir["segments"].append(dict(layer="M2",net="OA",a=[40,104],b=[280,104],width=6))
        self.rebind()
        self.assertEqual(self.run_check()["status"],"UNKNOWN")

    def test_one_via_is_not_credited_to_two_m1_branches(self):
        self.merge_drains([40,160],[40])
        self.blocked("group/input/2/via")
        self.data["ratings"]["via_uA"] = 10
        result = self.run_check()
        self.assertEqual(result["status"],"PASS",result)
        first,second = [result["stripes"][i] for i in (2,8)]
        self.assertEqual(first["via_group"],second["via_group"])
        self.assertIsNone(first["via_count"])
        self.assertIsNone(second["capacity_uA"])
        group, = [g for g in result["via_groups"] if g["id"]==first["via_group"]]
        self.assertEqual(group["vias"],[[40,90]])
        self.assertEqual((group["peak_uA"],group["capacity_uA"]),(4,6))
        self.assertEqual(sum(g["via_count"] for g in result["via_groups"]),len(self.data["vias"]))
        self.data["finger_peak_uA"]["F0"][0] = None
        measured = self.run_check()
        self.assertEqual(measured["status"],"UNKNOWN")
        self.assertIsNone(next(g for g in measured["via_groups"] if g["id"]==group["id"])["peak_uA"])

    def test_dual_contact_columns_on_one_island_share_one_actual_via(self):
        for index,x in ((6,297),(0,63)):
            cuts = [[x,40],[x,60]]
            self.ir["diffusion_rows"]["rows"][0]["units"][index]["right"]["contacts"].extend(cuts)
            self.data["contacts"].extend(cuts)
            self.ir["segments"].append(dict(net="TAIL",layer="M1",a=[x,25],b=[x,65],width=4))
        self.rebind()
        result = self.run_check()
        self.assertEqual(result["status"],"PASS",result)
        island = result["stripes"][3]
        self.assertEqual((island["contacts"],island["via_count"]),(4,1))
        self.assertEqual(island["capacity_uA"],3)
        self.ir["segments"].pop()
        self.rebind()
        self.assertEqual(self.run_check()["status"],"UNKNOWN")

    def test_disconnected_and_narrow_merges_do_not_inherit_full_capacity(self):
        self.merge_drains([40,160],[40])
        bar = self.ir["segments"][-1]
        bar["a"] = [50,104]
        self.rebind()
        self.assertEqual(self.run_check()["status"],"UNKNOWN")
        bar.update(a=[40,104],width=2)
        self.rebind()
        self.blocked("group/input/2/m1")

    def test_one_column_multiple_vias_and_actual_enclosure(self):
        self.ir["rules"] = dict(vias={"M1:M2":dict(pitch=4,size=2)},via_enclosure={"M1":0})
        self.ir["vias"][2].update(rows=2)
        self.data["vias"] = [v for v in self.data["vias"] if v[1]!=40]+[["OA",40,88],["OA",40,92]]
        self.rebind()
        result = self.run_check()
        self.assertEqual(result["status"],"PASS",result)
        self.assertEqual(result["stripes"][2]["via_count"],2)
        self.assertEqual(result["stripes"][2]["limits_uA"]["via"],6)
        self.ir["rules"]["via_enclosure"]["M1"] = 3
        self.rebind()
        self.assertEqual(self.run_check()["status"],"UNKNOWN")

    def test_opposite_local_mismatches_do_not_cancel(self):
        self.data["drains"]["F0"][0]["length_um"] = .05
        self.data["drains"]["F6"][0]["length_um"] = .09
        self.blocked("delta_um")
        result = self.run_check()["pairs"][0]
        self.assertAlmostEqual(result["max_abs_delta_um"],.02)
        self.assertAlmostEqual(result["sum_abs_delta_um"],.04)
        self.assertEqual([x["uid"] for x in result["paths"][0]["sides"]],["F0","F7"])

    def test_resistance_and_drain_inventory(self):
        self.data["drains"]["F0"][0]["r_ohm"] = .3
        self.blocked("delta_r_ohm")
        self.data["drains"]["F0"].append({"length_um":1,"r_ohm":0})
        self.blocked("EXTRA_DRAIN_SITES")

    def test_full_net_cap_cannot_replace_dummy_model(self):
        self.data["nets"]["TAIL"]["dummy_junction_ff"] = None
        result = self.run_check()
        self.assertEqual(result["status"],"UNKNOWN")
        self.assertIsNone(result["nets"]["TAIL"]["dummy_ff"])
        self.assertIsNotNone(result["nets"]["TAIL"]["total_ff"])
        self.data["nets"]["TAIL"]["dummy_junction_ff"] = .4
        self.blocked("TAIL/dummy_ff")

    def test_coupling_complete_and_reciprocal(self):
        row = self.data["nets"]["TAIL"]["coupling_ff"]
        key = next(iter(row))
        row[key] = .008
        self.blocked("COUPLING_ASYMMETRY")
        del row[key]
        result = self.run_check()
        self.assertEqual(result["status"],"UNKNOWN")
        self.assertIsNone(result["nets"]["TAIL"]["total_ff"])
        self.assertIsNone(result["nets"][key]["total_ff"])

    def test_cli_codes(self):
        args = [str(ROOT/"measured.json.example"),"--ir",str(ROOT/"ir.json.example"),
                "--plan",str(ROOT/"plan.json.example")]
        with redirect_stdout(StringIO()):
            self.assertEqual(se.main(args),3)
            self.assertEqual(se.main(args+["--oa",str(ROOT/"oa.txt.example"),
                                          "--pex",str(ROOT/"pex.txt.example")]),0)
            self.assertEqual(se.main(args+["--oa",str(ROOT/"pex.txt.example")]),1)
