"""Physical GDS mutations, independent of the synthetic stream-out path."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/virtuoso-layout/scripts"))
try:
    import klayout.db as k
except ImportError:
    k = None
else:
    import ir_gds


@unittest.skipUnless(k, "KLayout needed")
class IRGdsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "synthetic.gds"
        self.ir = dict(
            top="DEMO", candidate="one", dbu_per_um=1000, frame=[0, 0, 6000, 5000],
            layers=dict(M1=[10, 0], M2=[11, 0], V12=[12, 0], N=[1, 0], P=[2, 0],
                        PIN=[20, 0], LABEL=[21, 0]),
            instances={"X1/U0": dict(device="X1/M", box=[600, 1000, 1600, 1500],
                                     orient="MX", polarity="n"),
                       "X2/U0": dict(device="X2/M", box=[3600, 1000, 4600, 1500],
                                     orient="R90", polarity="p")},
            segments=[dict(id="s1", net="A", layer="M1", width=200, a=[100, 100], b=[100, 800]),
                      dict(id="s2", net="A", layer="M2", width=200, a=[400, 800], b=[100, 800]),
                      dict(id="s3", net="B", layer="M2", width=200, a=[900, 800], b=[1200, 800])],
            terminals={"X1/U0.G": dict(layer="M1", net="A", xy=[100, 100],
                                          window=[50, 50, 150, 150])},
            vias=[dict(id="cut", net="A", xy=[100, 800], lower="M1", upper="M2", size=120)],
            ports={net: dict(net=net, layer="M2", xy=[x, 800], box=[x-50, 750, x+50, 850])
                   for net, x in (("A", 400), ("B", 900))})
        ir_gds.export(self.ir, self.path)

    def alter(self, operation):
        layout = k.Layout()
        layout.read(str(self.path))
        operation(layout, layout.top_cell())
        layout.write(str(self.path))

    def blocked(self, reason):
        result = ir_gds.compare(self.ir, self.path)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertTrue(any(s.startswith(reason) for s in result["issues"]), result)

    def test_hierarchical_roundtrip(self):
        result = ir_gds.compare(self.ir, self.path)
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["instances"], 2)
        self.assertEqual(result["sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        with self.assertRaises(FileExistsError):
            ir_gds.export(self.ir, self.path)

    def test_same_candidate_changed_ir(self):
        self.ir["frame"][2] += 5
        self.blocked("STALE_IR")

    def test_matching_ir_and_stream_can_still_be_open(self):
        self.ir["vias"] = []
        self.path = self.path.with_name("no-cut.gds")
        ir_gds.export(self.ir,self.path)
        self.blocked("PHYSICAL_OPEN:A")

    def test_matching_ir_and_stream_can_still_be_shorted(self):
        self.ir["segments"][1]["a"][0] = 950
        self.path = self.path.with_name("short.gds")
        ir_gds.export(self.ir,self.path)
        self.blocked("PHYSICAL_SHORT:A,B")

    def test_dbu(self):
        self.alter(lambda ly, c: setattr(ly, "dbu", 0.002))
        self.blocked("DBU")

    def test_wrong_member(self):
        self.alter(lambda ly, c: next(c.each_inst()).set_property(2, "X9/M"))
        self.blocked("MEMBER")

    def test_orientation(self):
        self.alter(lambda ly, c: setattr(next(c.each_inst()), "trans", k.Trans.R180))
        self.blocked("ORIENT")

    def test_one_grid(self):
        self.alter(lambda ly, c: next(c.each_inst()).transform(k.Trans(5, 0)))
        self.blocked("CORE")

    def test_missing_cut(self):
        self.alter(lambda ly, c: c.shapes(ly.layer(12, 0)).clear())
        self.blocked("VIA")

    def test_metal_delete(self):
        self.alter(lambda ly, c: c.shapes(ly.layer(11, 0)).clear())
        self.blocked("METAL:M2:A")
        self.blocked("VIA_LANDING")
        self.blocked("PORT_LANDING")

    def test_extra_metal(self):
        self.alter(lambda ly, c: c.shapes(ly.layer(10, 0)).insert(k.Box(0, 0, 10, 10)))
        self.blocked("METAL:M1")

    def test_unauthorized_layer(self):
        self.alter(lambda ly, c: c.shapes(ly.layer(13, 0)).insert(k.Box(0, 0, 10, 10)))
        self.blocked("LAYER")

    def test_swapped_port_names(self):
        def swap(ly, c):
            for s in c.shapes(ly.layer(21, 0)).each():
                s.text_string = "A" if s.text_string == "B" else "B"
        self.alter(swap)
        self.blocked("LABEL")

    def test_route_does_not_meet_unit(self):
        self.ir["segments"][0]["a"][1] = 400
        self.path = self.path.with_name("open.gds")
        ir_gds.export(self.ir, self.path)
        self.blocked("TERMINAL_LANDING:X1/U0.G")

    def test_changed_layer_map(self):
        self.ir["layers"]["M2"] = [13, 0]
        self.blocked("LAYER:")

    def test_corrupt_file(self):
        self.path.write_bytes(b"broken")
        self.blocked("READBACK")
