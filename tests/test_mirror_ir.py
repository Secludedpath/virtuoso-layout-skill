"""Offline archive fixtures only. No PDK, OA reader or real stream files."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mirror import sample, source, CDL, plan, sha, SCRIPTS
from mirror_ir import export


def table(path, rows):
    path.write_text("".join("\t".join(row) + "\n" for row in rows) + "DONE\n")


def archive(d):
    access, c, tech, site = sample()
    p = plan(access, c, tech, site)
    (d/"layout.json").write_text(json.dumps(p))
    table(d/"source_oa.tsv", source())
    table(d/"access.tsv", access)
    table(d/"probe.tsv", [["MASTER", "layout", "nil", "1000.0"]])

    def rect(b):
        x, y, u, v = [round(x * p["grid"], 9) for x in b]
        return f"(({x} {y}) ({u} {v}))"

    lines = [["BBOX", rect(p["bbox"])]]
    for n, (x, orient) in p["instances"].items():
        lines.append(["LOC", n, f"({x * p['grid']} 0)", orient])
        lines.extend(["PARAM", n, k, v] for role, k, v in access[1:] if role == "PV")
        for pin, net in c["ends"][n].items():
            lines.append(["JOIN", n, pin, net])
            lines.append(["CONTACT", n, pin, rect(p["lands"][n+"."+pin][1])])
    for net, b in p["pins"].items():
        lines.append(["PIN", net, "inputOutput", "M1", rect(b)])
        lines.append(["RECT", "M1", rect(b)])
    lines.extend(["RECT", layer, rect(b)] for _, layer, b, _ in p["shapes"])
    table(d/"saved.tsv", lines)
    bindings = {}
    for name, text in [("source/UNIT.src.net", CDL), ("Mirror_fixture/UNIT/layout/layout.oa", "stub"),
                       ("UNIT.gds", "stub")]:
        f = d/name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        bindings["/example/" + name] = sha(f)
    evidence = {f.name: sha(f) for f in d.iterdir() if f.suffix in {".json", ".tsv"}}
    return dict(action="demo", completed=True, run="/example", layer="M1", circuit=c,
                candidate=["Mirror_fixture", "UNIT", "layout"],
                source=["Mirror_fixture", "UNIT", "schematic"], bindings=bindings,
                technology=dict(dbu=1000, grid=tech["grid"]), evidence=evidence)


class MirrorIRTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)/"archive"
        self.d.mkdir()
        self.manifest = self.d/"result.json"
        self.state = archive(self.d)
        self.manifest.write_text(json.dumps(self.state))

    def test_preserves_actual_grid_transforms_and_raw_rectangles(self):
        ir = export(self.d, sha(self.manifest))
        self.assertEqual(ir["scope"], "NATIVE_MIRROR_RECTANGLES")
        self.assertFalse(ir["signoff"])
        self.assertEqual(ir["grid"], 10)
        self.assertEqual(ir["instances"]["MX"]["orient"], "MY")
        self.assertEqual(ir["instances"]["MY"]["xy"], [-1250, 0])
        self.assertEqual(ir["terminals"]["MX.D"]["window"], [450, 100, 650, 1000])
        self.assertEqual(ir["ports"]["OUT"]["window"], [450, 100, 650, 300])
        self.assertEqual(len(ir["rectangles"]), len(plan(*sample())["shapes"]))
        self.assertNotIn("segments", ir)
        self.assertNotIn("vias", ir)
        self.assertNotIn("layers", ir)

    def test_changed_files_or_manifest(self):
        for path in ("layout.json", "saved.tsv", "Mirror_fixture/UNIT/layout/layout.oa",
                     "UNIT.gds", "source/UNIT.src.net", "probe.tsv", "source_oa.tsv", "access.tsv"):
            f = self.d/path
            original = f.read_bytes()
            f.write_bytes(original + b"\n")
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "changed artifact"):
                export(self.d)
            f.write_bytes(original)
        with self.assertRaisesRegex(ValueError, "manifest changed"):
            export(self.d, "0"*64)

    def test_disagreement_after_updating_manifest(self):
        f = self.d/"saved.tsv"
        f.write_text(f.read_text().replace(")\tMY\n", ")\tR0\n"))
        self.state["evidence"][f.name] = sha(f)
        self.manifest.write_text(json.dumps(self.state))
        with self.assertRaisesRegex(ValueError, "位置或朝向"):
            export(self.d)

    def test_bad_units_and_unfinished_archive(self):
        for key, value in [("completed", False), ("technology", {"dbu": 2000, "grid": 0.01})]:
            self.manifest.write_text(json.dumps({**self.state, key: value}))
            with self.subTest(key=key), self.assertRaises(ValueError):
                export(self.d)

    def test_command_is_non_destructive(self):
        output = self.d.parent/"ir.json"
        args = [sys.executable, "-B", str(SCRIPTS/"mirror_ir.py"), str(self.d), "--out"]
        self.assertEqual(subprocess.run(args + [str(output)], capture_output=True).returncode, 0)
        self.assertEqual(json.loads(output.read_text(encoding="utf8")), export(self.d))
        for dest in (output, self.d/"bad.json"):
            self.assertNotEqual(subprocess.run(args + [str(dest)], capture_output=True).returncode, 0)
        self.assertFalse((self.d/"bad.json").exists())
