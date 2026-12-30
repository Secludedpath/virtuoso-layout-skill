"""Small integer-DBU counterexamples independent of the route generator."""
from pathlib import Path
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout"
sys.path.insert(0, str(SKILL / "scripts"))
try:
    import klayout.db as k
except ModuleNotFoundError:
    k = None
else:
    import ir_verify as verify
    from layout_ir import square


def stack():
    cuts = {"M1:M2": dict(size=80, pitch=160), "M2:M3": dict(size=80, pitch=160)}
    return dict(grid=10, terminals={}, ports={},
                rules=dict(vias=cuts, via_enclosure=dict(M1=30, M2=40, M3=30)),
                segments=[dict(net="A", layer=layer, a=[0,1000], b=[2000,1000], width=160)
                          for layer in ("M1", "M2", "M3")],
                vias=[dict(id="v12", net="A", lower="M1", upper="M2", xy=[1000,1000], size=80)])


def device(layer="M1"):
    """A four-terminal unit with an L-shaped drain and one wider net."""
    pins = dict(zip("DGSB", "DGSB"))
    frame = [0,0,4000,4000]
    unit = dict(device="Q", pins=pins, row=0, group="cell", polarity="n",
                orient="MY", allowed_orients=["R0","MY"], origin_xy=[2200,900],
                box=[1000,900,2200,2100], core_box=[1100,1000,2100,2000],
                slot=[900,800,2300,2200])
    ir = dict(frame=frame, grid=10, dbu_per_um=2000, blocks=dict(cell=frame),
              instances=dict(q=unit), terminals={}, ports={}, segments=[], vias=[],
              rules=dict(min_width=dict(M1=100,M2=100,M3=100),
                         min_space=dict(M1=100,M2=120,M3=150)))
    plan = dict(devices=dict(Q=dict(units=1, pins=pins, block="cell")), match={},
                schematic=dict(ports=list(pins)), nets={})
    for pin,x,y in [("D",1350,2000),("G",1750,2000),("S",1350,1000),("B",1750,1000)]:
        p = [x,y]
        q = [x, 2300 if y == 2000 else 300]
        width = 120 if pin == "D" else 100
        plan["nets"][pin] = dict(layers=[layer])
        ir["terminals"][pin] = dict(unit="q", endpoint="Q."+pin, net=pin, layer=layer,
                                    xy=p, window=square(p,100), access_box=square(p,140))
        ir["segments"].append(dict(id=pin, net=pin, layer=layer, width=width, a=p, b=q))
        if pin == "D":
            plan["nets"][pin]["widths"] = {layer: width}
            end = [1050,2300]
            ir["segments"].append(dict(id="elbow", net=pin, layer=layer, width=width, a=q, b=end))
            q = end
        ir["ports"][pin] = dict(net=pin, layer=layer, xy=q, box=square(q,80), window=square(q,100))
    return ir, plan


@unittest.skipUnless(k, "requires klayout.db")
class NativeVerification(unittest.TestCase):
    def test_third_layer_projection_needs_its_own_cut(self):
        ir = stack()
        self.assertEqual(verify.continuity(ir), ["OPEN A"])
        ir["vias"].append(dict(id="v23", lower="M2", upper="M3", net="A", xy=[1000,1000], size=80))
        self.assertEqual(verify.continuity(ir), [])
        del ir["segments"][1]
        self.assertIn("OPEN A", verify.continuity(ir))

    def test_both_landings_cover_the_full_cut_array(self):
        ir = stack()
        ir["segments"].pop()
        ir["segments"][0].update(a=[1000,0], b=[1000,2000], width=460)
        ir["segments"][1]["width"] = 320
        cut = ir["vias"][0]
        cut.update(rows=2, cols=3)
        self.assertEqual(verify.continuity(ir), [])
        for delta in (dict(rows=3), dict(cols=4), dict(rows=True), dict(cols=0),
                      dict(xy=[1005,1000]), dict(upper="M3"), dict(size=60)):
            with self.subTest(delta=delta):
                ir["vias"] = [dict(cut, **delta)]
                self.assertIn("OPEN_VIA v12", verify.continuity(ir))
        ir["vias"] = [cut]
        ir["rules"]["via_enclosure"]["M2"] += 10
        self.assertIn("OPEN A", verify.continuity(ir))

    def test_orthogonal_bends_on_authorized_layers(self):
        for layer in ("M1","M2","M3"):
            with self.subTest(layer=layer):
                ir, plan = device(layer)
                self.assertEqual(verify.verify(ir,plan)["issues"], [])
        ir, plan = device("M3")
        plan["nets"]["D"]["layers"] = ["M1","M2"]
        issues = verify.verify(ir,plan)["geometry"]["issues"]
        self.assertIn(["LAYER", 1, "D", "M3"], [i[:4] for i in issues])

    def test_pin_access_does_not_authorize_crossing_core(self):
        ir, plan = device()
        ir["segments"].append(dict(id="bad", net="D", layer="M1", width=120,
                                   a=[1350,2000], b=[1350,1200]))
        issues = verify.verify(ir,plan)["geometry"]["issues"]
        self.assertIn(["CROSS", 5, "D", "M1", "q"], [i[:5] for i in issues])

    def test_rule_and_plan_widths_grid_and_spacing(self):
        for field in [dict(width=80), dict(width=121), dict(width=140),
                      dict(b=[1060,2330]), dict(b=[1055,2300]), dict(b=[1350,2300])]:
            with self.subTest(field=field):
                ir, plan = device()
                ir["segments"][1].update(field)
                self.assertIn("WIRE elbow", verify.verify(ir,plan)["issues"])
        ir, plan = device()
        ir["rules"]["min_space"]["M1"] = 300
        self.assertIn("SPACING D/G 290", verify.verify(ir,plan)["issues"])

    def test_minimum_access_inside_real_window(self):
        ir, plan = device()
        ir["terminals"]["D"]["access_box"][2] -= 30
        self.assertIn("ACCESS D", verify.verify(ir,plan)["issues"])

    def test_wider_access_metal_spacing_across_devices(self):
        ir, plan = device()
        terminals = ir["terminals"]
        terminals["D"]["access_box"][2] = 1500
        terminals["G"]["access_box"][0] = 1600
        self.assertEqual(verify.verify(ir,plan)["issues"], [])
        terminals["D"]["access_box"][2] += 10
        self.assertEqual(verify.verify(ir,plan)["issues"], ["ACCESS_SPACING D/G 90"])
        terminals["G"]["unit"] = "neighbor"
        spaces = ir["rules"]["min_space"]
        self.assertEqual(verify.check_access_spacing(terminals,spaces), ["ACCESS_SPACING D/G 90"])
        terminals["G"]["layer"] = "M2"
        self.assertEqual(verify.check_access_spacing(terminals,spaces), [])
        terminals["G"].update(layer="M1", net="D")
        self.assertEqual(verify.check_access_spacing(terminals,spaces), [])

    def test_array_to_single_cut_spacing_even_on_same_net(self):
        ir, plan = device()
        plan["nets"]["D"]["layers"].append("M2")
        ir["segments"].append(dict(ir["segments"][1], id="parallel", layer="M2"))
        ir["rules"].update(vias={"M1:M2":dict(size=80, pitch=140)},
                           via_enclosure=dict(M1=20, M2=20))
        cut = dict(id="single", size=80, net="D", lower="M1", upper="M2", xy=[1070,2300])
        ir["vias"] = [cut, dict(cut,id="array",xy=[1280,2300],cols=2)]
        self.assertEqual(verify.verify(ir,plan)["issues"], [])
        cut["xy"][0] += 10
        self.assertEqual(verify.verify(ir,plan)["issues"], ["VIA_SPACING single/array 50"])

    def test_device_cannot_be_reassigned_to_another_block(self):
        ir, plan = device()
        plan["devices"]["Q"]["block"] = "other"
        self.assertIn("DEVICE_BLOCK q", verify.verify(ir,plan)["issues"])

    def test_illegal_cut_duplicate_or_array_mismatch(self):
        ir, plan = device()
        ir["segments"][1]["layer"] = ir["ports"]["D"]["layer"] = "M2"
        plan["nets"]["D"]["layers"].append("M2")
        ir["rules"].update(vias={"M1:M2":dict(size=80, pitch=140)},
                           via_enclosure=dict(M1=20, M2=20))
        cut = dict(id="v", size=80, net="D", lower="M1", upper="M2", xy=[1350,2300])
        ir["vias"] = [cut]
        self.assertEqual(verify.verify(ir, plan)["issues"], [])
        ir["vias"].append(dict(cut,id="duplicate"))
        self.assertIn("VIA duplicate", verify.verify(ir, plan)["issues"])
        ir["vias"].pop()
        plan["nets"]["D"]["via_array"] = [2, 1]
        self.assertIn("VIA v", verify.verify(ir, plan)["issues"])

    def test_parallel_exposure_uses_axis_and_actual_width(self):
        ir = dict(segments=[dict(id="a", layer="M1", net="x", a=[20,0], b=[420,0], width=180),
                            dict(id="b", layer="M1", net="y", a=[520,310], b=[220,310], width=140)])
        near = verify.interactions(ir)["close_parallel"]
        self.assertEqual([(s["space"],s["parallel"]) for s in near], [(150,200)])

    def test_orthogonal_reflections_and_frozen_permissions(self):
        match = dict(members=["A","B"], rows=["AB","BA"], pitch_um=[0.6,0.5])
        plan = dict(match=dict(pair=match), devices={n:dict(block="p") for n in "AB"})
        ir = dict(instances={}, blocks=dict(p=[0,0,2400,2000]), dbu_per_um=2000, grid=10)
        for i, orientation in enumerate(["R0","MY","MX","R180"]):
            x, y = i%2*1200, i//2*1000
            ir["instances"][str(i)] = dict(device="ABBA"[i], group="p", orient=orientation,
                                           slot=[x,y,x+1200,y+1000],
                                           allowed_orients=["R0","MY","MX","R180"])
        self.assertEqual(verify.check_slots(ir, plan), [])
        match["allowed_orients"] = ["R0","MY"]
        self.assertIn("ORIENT 3", verify.check_slots(ir, plan))
        del match["allowed_orients"]
        ir["instances"]["1"]["orient"] = "R0"
        self.assertIn("ORIENT_SYMMETRY pair", verify.check_slots(ir, plan))
        for unit in ir["instances"].values():
            unit["orient"] = "MY"
        self.assertEqual(verify.check_slots(ir, plan), [])
        ir["instances"]["1"]["orient"] = "R90"
        self.assertIn("ORIENT 1", verify.check_slots(ir, plan))

    def test_shared_or_insufficiently_separated_wells(self):
        units = {key:dict(polarity="p",pins=dict(B=key)) for key in "AB"}
        a = dict(well_type="W", well_box=[0,0,500,500], body_net="A")
        b = dict(well_type="W", well_box=[400,0,900,500], body_net="B")
        ir = dict(instances=units, well_domains=dict(A=a,B=b), rules=dict(min_well_space=dict(W=80)))
        for edge in (400,500,570):
            b["well_box"][0] = edge
            self.assertEqual(verify.check_wells(ir), ["WELL_BODY_CONFLICT A/B"])
        b["well_box"][0] = 580
        self.assertEqual(verify.check_wells(ir), [])
        a["domain"] = b["domain"] = "shared"
        self.assertEqual(verify.check_wells(ir), ["WELL_BODY_CONFLICT A/B"])
        a["well_box"] = b["well_box"] = None
        self.assertEqual(verify.check_wells(ir), ["WELL_BODY_CONFLICT A/B"])
        b["body_net"] = units["B"]["pins"]["B"] = "A"
        self.assertEqual(verify.check_wells(ir), [])

    def test_disjoint_same_net_well_spacing(self):
        units = {key:dict(polarity="p",pins=dict(B="V")) for key in "AB"}
        a = dict(well_type="W",well_box=[0,0,500,500],body_net="V")
        b = dict(a,well_box=[510,0,1000,500])
        ir = dict(instances=units,well_domains=dict(A=a,B=b),rules=dict(min_well_space=dict(W=80)))
        self.assertEqual(verify.check_wells(ir),["WELL_SPACING A/B"])
        b["well_box"][0] = 500
        self.assertEqual(verify.check_wells(ir),[])

    def test_body_domain_claim_must_match_device(self):
        ir, plan = device()
        ir["well_domains"] = dict(q=dict(well_type="W", body_net="D", well_box=None))
        self.assertIn("WELL_BODY_MISMATCH q", verify.verify(ir,plan)["issues"])
        ir["well_domains"].clear()
        self.assertIn("WELL_INVENTORY q", verify.verify(ir,plan)["issues"])


if __name__ == "__main__":
    unittest.main()
