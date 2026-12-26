"""Offline fixture integrity and selected netlist checks. No PDK or EDA session."""
from collections import Counter
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

try:
    import klayout.db as db
except ModuleNotFoundError:
    db = None
else:
    from examples import measure

EX = Path(__file__).resolve().parents[1] / "examples"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


ROWS = load(EX / "index.json")["cases"]
DIR = {d["id"]: (EX / d["manifest"]).parent for d in ROWS}


def unit_mos(path):
    """Compare these two simple fixtures by model, gate, body, unordered S/D and finger W/L.

    Only for the named flat decks. This does not extract a GDS or check an LVS deck.
    """
    result = Counter()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not re.match(r"^[XM]\w+\s", line):
            continue
        _, drain, gate, source, body, model, *attrs = line.split()
        args = dict(x.lower().split("=", 1) for x in attrs if "=" in x)
        nf = int(args.get("nf", 1))
        w = Decimal(args["w"].removesuffix("u")) / nf
        length = Decimal(args["l"].removesuffix("u"))
        result[model, gate, body, tuple(sorted((drain, source))), w, length] += nf
    return result


class Examples(unittest.TestCase):
    def test_reference_scope(self):
        # Geometry readback alone cannot promote an example to a layout template.
        for row in ROWS:
            self.assertTrue(row["reference_scope"])
            self.assertIn(row["reference_role"], ("technique_only", "topology_only", "layout_template"))
        core = next(r for r in ROWS if r["id"] == "SA-001")
        self.assertEqual(core["reference_role"], "topology_only")
        self.assertEqual(set(core["reference_scope"]), {"器件连接", "预充与再生相位"})
        self.assertIn("StrongARM 仅查拓扑", (EX / "index.html").read_text(encoding="utf-8"))

    def test_archive_and_original_blobs(self):
        self.assertEqual(len(DIR), len(ROWS))
        self.assertTrue({"INV-001", "CM-001", "OTA-001", "SA-001", "SA-002"} <= DIR.keys())
        for row in ROWS:
            with self.subTest(case=row["id"]):
                root = DIR[row["id"]]
                meta = load(root / "manifest.json")
                src = meta["source"]
                self.assertEqual(meta["id"], row["id"])
                self.assertEqual(meta["revision"], row["current_revision"])
                self.assertEqual(meta["status"], "geometry_verified")
                self.assertEqual(meta["verification"]["signoff"], "unverified")
                self.assertEqual(src["commit"], row["commit"])
                self.assertRegex(src["commit"], r"^[0-9a-f]{40}$")
                self.assertEqual(src["license"], row["license"])
                self.assertIn(src["license_file"], meta["files"])
                self.assertIn(src["license"], {"Apache-2.0", "MIT"})
                self.assertEqual((root / meta["layout"]["path"]).resolve(), (EX / row["gds"]).resolve())
                actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
                self.assertEqual(actual, set(meta["files"]) | {"README.md", "manifest.json"})
                for name, info in meta["files"].items():
                    data = (root / name).read_bytes()
                    self.assertEqual(len(data), info["size"], name)
                    self.assertEqual(hashlib.sha256(data).hexdigest(), info["sha256"], name)
                    if "upstream" in info:
                        obj = ("blob %d\0" % len(data)).encode() + data
                        self.assertEqual(hashlib.sha1(obj).hexdigest(), info["blob"], name)
                        self.assertEqual(info["url"], "https://github.com/{}/blob/{}/{}".format(
                            src["repository"], src["commit"], info["upstream"]))
        self.assertTrue((DIR["CM-001"] / "source/NOTICE").is_file())

    def test_docs_and_views(self):
        html = (EX / "index.html").read_text(encoding="utf-8")
        for item in ROWS:
            self.assertIn('id="case-' + item["id"] + '"', html)
            self.assertIn(item["gds"], html)
            for view in ("full", "devices", "routing", "detail"):
                root = ET.parse(DIR[item["id"]] / "preview" / (view + ".svg")).getroot()
                self.assertGreater(len(root.findall(".//{*}path[@id]")), 1)
                self.assertIsNone(root.find(".//{*}script"))
                self.assertIn('data-mode="' + view + '"', html)
        for doc in [EX / "index.html", *EX.rglob("*.md")]:
            regex = r'(?:href|src)="([^"]+)"' if doc.suffix == ".html" else r'\]\(([^)]+)\)'
            for uri in re.findall(regex, doc.read_text(encoding="utf-8")):
                if uri.startswith(("https://", "#")):
                    continue
                path = (doc.parent / uri).resolve()
                self.assertTrue(path.is_relative_to(EX) and path.is_file(), (doc, uri))

    @unittest.skipUnless(db is not None, "optional klayout.db")
    def test_gds_readback_and_label_anchors(self):
        for row in ROWS:
            with self.subTest(case=row["id"]):
                root = DIR[row["id"]]
                spec = load(root / "manifest.json")["layout"]
                stats, regions = measure.read_geometry(EX / row["gds"], spec["layer_map"])
                self.assertEqual(stats, load(root / "geometry/summary.json"))
                self.assertEqual(spec["top"], stats["top"])
                self.assertEqual(spec["sha256"], stats["sha256"])
                self.assertEqual(spec["metal_layers"], stats["metals_present"])
                self.assertEqual(spec["span_um"], stats["span_um"])
                self.assertTrue(set(spec["ports"]) <= {t["text"] for t in stats["top_text"]})
                # Text position only. Well labels are excluded from the conductor test.
                names = {v["gds"].split("/")[0]: k for k, v in stats["layers"].items()
                         if k in ["LI", *stats["metals_present"]]}
                for txt in stats["top_text"]:
                    layer = names.get(txt["layer"].split("/")[0])
                    if layer:
                        xy = db.Point(*[round(x / stats["dbu_um"]) for x in txt["xy_um"]])
                        self.assertTrue(any(p.inside(xy) for p in regions[layer].each()), txt)

    def test_two_flat_device_lists(self):
        cases = [("CM-001", "NMIRROR3_lvs.cdl", "NMIRROR3_lvs.spice", 10),
                 ("SA-001", "strongarm.spice", "strongarm_extracted_clean.spice", 11)]
        for key, net, extract, total in cases:
            src = DIR[key] / "source"
            a = unit_mos(src / net)
            self.assertEqual(sum(a.values()), total)
            self.assertEqual(a, unit_mos(src / extract))

    def test_mirror_centroids_and_direct_clock_caps(self):
        shapes = load(DIR["CM-001"] / "geometry/summary.json")["active_poly_crossings"]
        self.assertEqual(len(shapes), 10)
        x = [(a + c) / 2 for a, _, c, _ in shapes]
        means = [sum(x[i] for i in group) / len(group)
                 for group in [(3, 4), (5, 6), (1, 2, 7, 8)]]
        self.assertEqual([round(m, 3) for m in means], [3.245, 4.805, 4.025])
        net = (DIR["SA-002"] / "source/comparator_pex.spice").read_text(encoding="utf-8")
        top = net.split(".subckt comparator ", 1)[1].split(".ends", 1)[0]
        caps = Counter()
        for _, a, b, value in re.findall(r"^(C\d+)\s+(\S+)\s+(\S+)\s+([\d.]+)f$", top, re.M):
            caps[frozenset((a, b))] += Decimal(value)
        for a, b, delta in [("inn", "inp", "2.963407"), ("dp", "dn", "0.225785"),
                            ("outn_l", "outp_l", "0.207634")]:
            ca, cb = (caps[frozenset(("clk", x))] for x in (a, b))
            self.assertTrue(ca > 0 and cb > 0)
            self.assertEqual(abs(ca - cb), Decimal(delta))
