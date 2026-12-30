"""Exercise local MOS joins, independent collector sizing and saved observations."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout"
EX = SKILL / "assets/examples"
sys.path.insert(0, str(SKILL / "scripts"))

from layout_ir import digest
from plan_source import loads
import sd_priority as sd
from test_diffusion_share import series_stack


class Priority(unittest.TestCase):
    def setUp(self):
        self.plan = loads((EX / "ota5.json.example").read_bytes())
        self.data = loads((EX / "sd-priority.json.example").read_bytes())
        self.options = self.data["candidates"]
        self.dual = self.options["dual"]

    def check(self, status="PASS", **kw):
        result = sd.check(self.data, self.plan, **kw)
        self.assertEqual(result["status"], status, result)
        self.assertEqual((result["signoff"], result["release"]), (False, "HOLD"))
        return result

    def test_cli_and_current_limit(self):
        cmd = [sys.executable, str(SKILL / "scripts/sd_priority.py"),
               str(EX / "sd-priority.json.example"), "--plan", str(EX / "ota5.json.example")]
        out = subprocess.run(cmd, capture_output=True, cwd=EX)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        result = loads(out.stdout)
        self.assertEqual(result["recommended"], "dual")
        self.assertEqual(result["candidates"]["single"]["issues"], ["CONT_EM"])
        self.assertEqual(result["candidates"]["dual"]["minimum"], {"cont": [3], "via12": [1]})

    def test_shared_source_does_not_eliminate_tail(self):
        t = self.check()["topology"]
        self.assertIn("M5.D", t["all_endpoints"])
        self.assertTrue(t["external_required"])
        self.dual.update(cont_columns=0, cont_count=0, contacts=[], same_m1=False,
                         same_m2=False, via12_count=0, via12=[])
        self.assertIn("dual/EXTERNAL_ACCESS_REQUIRED", self.check("FAIL")["issues"])

    def test_same_gate_is_insufficient(self):
        self.data["endpoints"] = ["M3.D", "M4.D"]
        self.assertIn("INVALID DIFFERENT_NETS", self.check("FAIL")["issues"])

    def test_domain_and_taps(self):
        self.dual["same_domain"] = False
        self.assertIn("dual/DOMAIN_CONFLICT", self.check("FAIL")["issues"])
        self.data["access"] = "separate"
        self.assertIn("INVALID KEEP_SEPARATE", self.check("FAIL")["issues"])

    def test_earlier_trial_required_and_frozen_choice(self):
        del self.options["single"]
        self.assertIsNone(self.check("UNKNOWN")["recommended"])
        self.data["blocked"] = {"OD_SINGLE": "native probe excludes the single column variant"}
        self.check()
        self.data["selected"] = "split"
        self.assertIn("PRIORITY_BYPASS", self.check("FAIL")["issues"])

    def test_no_shortcut_past_missing_budgets_or_probe(self):
        for key in ("R_ohm", "C_fF", "delta_R_ohm", "delta_C_fF", "drop_uV", "via12_uA"):
            with self.subTest(key=key):
                old = self.data["limits"].pop(key)
                self.assertIsNone(self.check("UNKNOWN")["recommended"])
                self.data["limits"][key] = old
        del self.dual["probe"]
        self.check("UNKNOWN")

    def test_known_violations_do_not_get_waived(self):
        for field in sd.METRICS:
            old = self.dual[field]
            self.dual[field] = 15
            self.assertIn("dual/LIMIT_"+field, self.check("FAIL")["issues"])
            self.dual[field] = old
        self.dual["R_ohm"] = 4
        self.assertIn("dual/LIMIT_drop_uV", self.check("FAIL")["issues"])

    def test_no_fixed_via_per_column(self):
        self.data["limits"]["via12_uA"] = 35
        fail = self.check("FAIL")
        self.assertEqual(fail["candidates"]["dual"]["minimum"]["via12"], [3])
        self.dual.update(via12=[3], via12_count=3)
        self.check()
        self.dual.update(via12=[4], via12_count=4)
        self.check("UNKNOWN")
        self.dual["extra_via_reason"] = "symmetric two-by-two return"
        self.check()

    def test_redundancy_minimum(self):
        self.data["limits"]["min_via12"] = 2
        self.assertIn("dual/VIA12_EM", self.check("FAIL")["issues"])
        self.dual.update(via12=[2], via12_count=2)
        self.check()

    def test_m1_local_wins_when_same_join_feasible(self):
        self.options["local"] = dict(self.dual, via12=[], via12_count=0, same_m2=False)
        self.data.pop("selected")
        result = self.check()
        self.assertEqual(result["recommended"], "local")
        self.assertEqual(result["candidates"]["local"]["minimum"]["via12"], [])

    def test_broken_fallback_cannot_kill_valid_dual(self):
        self.options["split"].update(via12_count=1, via12=[1])
        self.assertEqual(self.check()["candidates"]["split"]["issues"], ["SPLIT_OPEN"])

    def test_split_both_arms_and_trunk(self):
        self.dual["capacity_uA"] = self.options["short"]["capacity_uA"] = 50
        self.data["selected"] = "split"
        self.assertEqual(self.check()["recommended"], "split")
        split = self.options["split"]
        split["collector_uA"] = 500
        self.assertIn("split/PATH_EM", self.check("FAIL")["issues"])
        split["collector_uA"] = 90
        self.data["limits"]["via12_uA"] = 45
        result = self.check("FAIL")
        self.assertEqual(result["candidates"]["split"]["minimum"]["via12"], [1, 2])
        split.update(via12=[1, 2], via12_count=3)
        self.check()
        split.update(via12=[2, 1])
        self.assertIn("split/VIA12_EM", self.check("FAIL")["issues"])

    def test_layer_permission_and_reason(self):
        self.dual.pop("m1_limit")
        self.check("UNKNOWN")
        self.plan["nets"]["T"]["layers"] = ["M1"]
        self.data["plan_sha256"] = digest(self.plan)
        self.assertIn("dual/UNAUTHORIZED_M2", self.check("FAIL")["issues"])
        self.dual.update(via12=[], via12_count=0)
        self.assertIn("INVALID VIA_M2_MISMATCH", self.check("FAIL")["issues"])

    def test_inventory_and_hashes(self):
        self.plan["nets"]["T"]["endpoints"].remove("M5.D")
        self.assertIn("INVALID STALE_PLAN", self.check("FAIL")["issues"])
        self.data["plan_sha256"] = digest(self.plan)
        self.assertIn("INVALID INCOMPLETE_ENDPOINTS", self.check("FAIL")["issues"])

    def test_port_is_not_a_multi_unit_collector(self):
        self.data["endpoints"] = ["M3.S", "M4.S"]
        for device in ("M3", "M4"):
            self.plan["devices"][device]["units"] = 1
        t = sd.topology(self.plan, self.data["endpoints"], "normal")
        self.assertTrue(t["external_required"] and t["port"])
        with self.assertRaisesRegex(ValueError, "NOT_MULTI_UNIT"):
            sd.classify(t, dict(self.dual, net="VDD"))

    def test_observation_matches_same_physical_pair(self):
        observed = dict(self.dual, **{k:self.data[k] for k in ("endpoints","units","plan_sha256")},
                        trial_sha256=digest(self.data))
        self.check(observed=observed)
        observed["contacts"] = [1,3]
        self.assertIn("OBSERVED_contacts", self.check("FAIL", observed=observed)["issues"])
        observed["units"] = observed["units"][::-1]
        self.assertIn("INVALID STALE_OBSERVATION", self.check("FAIL", observed=observed)["issues"])

    def test_bad_physical_count_and_bad_limit(self):
        self.dual["contacts"] = [2, True, 1]
        self.check("FAIL")
        self.dual["contacts"] = [2,2]
        self.data["limits"]["via12_uA"] = 0
        self.check("FAIL")

    def stack(self):
        rows, ir, self.plan = series_stack()
        for d in self.plan["devices"].values():
            d["params"] = dict(w="60n", l="8n")
        self.plan["nets"]["MID"].update(layers=["M1","M2"])
        self.plan["nets"]["MID"]["class"] = "signal"
        self.data.update(endpoints=["M1.D","M2.S"],units=["u1","u2"],selected="hidden")
        self.data["plan_sha256"] = ir["plan_sha256"] = digest(self.plan)
        self.data["candidates"] = {"hidden":dict(self.dual, net="MID", same_m1=False,
            same_m2=False, cont_columns=0, cont_count=0, contacts=[], via12=[], via12_count=0,
            sd_approval="synthetic bilateral model")}
        return ir

    def test_internal_series_requires_verified_native_ir(self):
        ir = self.stack()
        self.check("UNKNOWN")
        result = self.check(ir=ir)
        self.assertEqual(result["candidates"]["hidden"]["local"], "OD_ONLY")
        ir["segments"].append({"net":"MID"})
        self.check("FAIL", ir=ir)

    def test_tap_port_gate_body_and_passive_forbid_hidden(self):
        for kind in ("tap","port","G","B","R","finger"):
            with self.subTest(kind=kind):
                ir = self.stack()
                if kind == "tap":
                    self.data["access"] = "tap"
                elif kind == "port":
                    self.plan["schematic"]["ports"].append("MID")
                elif kind == "finger":
                    self.plan["devices"]["M1"]["units"] = 2
                else:
                    pin = "PLUS" if kind == "R" else kind
                    self.plan["devices"]["X"] = dict(pins={pin:"MID"},units=1)
                    self.plan["nets"]["MID"]["endpoints"].append("X."+pin)
                self.data["plan_sha256"] = ir["plan_sha256"] = digest(self.plan)
                self.assertIn("hidden/EXTERNAL_ACCESS_REQUIRED", self.check("FAIL", ir=ir)["issues"])
                self.data["access"] = "normal"

    def test_frozen_seam_rejects_displaced_cut_and_extra_via(self):
        ir = self.stack()
        candidate = self.data["candidates"]["hidden"]
        record = dict(candidate, units=self.data["units"], endpoints=self.data["endpoints"],
                      plan_sha256=digest(self.plan),trial_sha256=digest(self.data),
                      cont_xy=[],via12_xy=[])
        ir["sd_priority"] = {"s":self.data}
        def result(**change):
            return sd.review_rows(ir,self.plan,{"s":dict(record, **change)})
        self.assertEqual(result()["status"], "PASS")
        self.assertIn("INVALID EDGE_CONTACTS s",result(cont_xy=[[20,40]])["issues"])
        self.assertIn("INVALID EDGE_VIAS s",result(via12_xy=[[1,1]])["issues"])
        self.assertIn("INVALID EDGE_DOMAIN_OR_OD s",result(continuous_od=False)["issues"])

    def test_omitted_pair_cannot_hide_in_matching_receipts(self):
        ir = self.stack()
        row = ir["diffusion_rows"]["rows"][0]
        extra = deepcopy(row)
        for u in extra["units"]:
            u["id"] += "_new"
        ir["diffusion_rows"]["rows"].append(extra)
        ir["sd_priority"] = {"s":self.data}
        record = dict(self.data["candidates"]["hidden"],units=self.data["units"],
                      endpoints=self.data["endpoints"],plan_sha256=digest(self.plan),
                      trial_sha256=digest(self.data),cont_xy=[],via12_xy=[])
        r = sd.review_rows(ir,self.plan,{"s":record})
        self.assertTrue(any("UNREVIEWED_PAIRS" in s for s in r["issues"]), r)
