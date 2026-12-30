"""Host-only tests. Never invoke Virtuoso, streamout or PDK libraries."""
from copy import deepcopy
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/virtuoso-layout"
sys.path.insert(0, str(SKILL / "scripts"))
import footprints
import ir_to_skill as compiler
import native_site
import pdk_probe
from layout_ir import digest

try:
    import klayout.db as k
except ModuleNotFoundError:
    k = None
else:
    import layout_flow

EX = SKILL / "assets/examples"
PLAN = native_site.read(EX / "ota5.json.example")
SITE = native_site.read(EX / "site.json.example")
FP = native_site.read(EX / "footprints.json.example")


def code(text):
    """Strip SKILL strings and comments. Check quotes, ordering and balance."""
    text = re.sub(r'"(?:[^"\\\n]|\\.)*"|;[^\n]*', "", text)
    if '"' in text:
        raise AssertionError("unterminated literal")
    depth = 0
    for c in text:
        depth += (c == "(") - (c == ")")
        if depth < 0:
            raise AssertionError("unexpected closing parenthesis")
    if depth:
        raise AssertionError("missing closing parenthesis")
    return text


def mock_table():
    specs = pdk_probe.specifications(PLAN)
    rows = [["SOURCE", digest([SITE, specs])], ["DBU", FP["dbu_per_um"], FP["grid"]]]
    r = FP["rules"]
    for layer in SITE["layers"]:
        rows.append(["RULE", layer, r["min_width"][layer], r["min_space"][layer]])
    for name, value in r["min_well_space"].items():
        rows.append(["WELL", name, value])
    for layer in SITE["probe_layers"]["implant"]:
        rows.append(["IMPLANT", layer, 300])
    size = r["vias"]["M1:M2"]["size"]
    space = r["vias"]["M1:M2"]["pitch"] - size
    a,b = (r["via_enclosure"][n] for n in ("M1", "M2"))
    rows.append(["VIA", "M1:M2", size, size, space, space, a, a, b, b])
    for uid, sample in specs.items():
        signature = footprints.signature(sample["model"], sample["params"])
        d = next(d for d in FP["devices"].values()
                 if footprints.signature(d["model"], d["resolved_params"]) == signature)
        for field, value in d["resolved_params"].items():
            rows.append(["PARAM", uid, field, json.dumps(value)])
        rows.append(["BBOX", uid, *d["bbox"]])
        rows.append(["CORE", uid, *d["core_box"]])
        if d["well_box"] is not None:
            rows.append(["WELLBOX", uid, *d["well_box"]])
        for pin, entries in d["terminals"].items():
            for t in entries:
                rows.append(["PIN", uid, pin, SITE["layers"][t["layer"]][0], *t["box"]])
    rows.append(["DONE"])
    return "\n".join("\t".join(map(str, row)) for row in rows)


class Probe(unittest.TestCase):
    def test_multiplicity_and_equal_si_units(self):
        plan = deepcopy(PLAN)
        plan["devices"]["M2"].update(units=2)
        plan["devices"]["M2"]["params"]["m"] = "2"
        specs = pdk_probe.specifications(plan)
        self.assertEqual(len(specs), 3)
        self.assertEqual(specs["U0"]["source_units"], [(1,2), (1,4)])
        self.assertEqual(specs["U0"]["params"]["m"], 1)
        text = pdk_probe.probe_skill(plan, SITE)
        self.assertEqual(code(text).count("dbCreateParamInst("), 3)
        self.assertNotIn("dbSave(", text)
        self.assertNotIn("geGet", text)
        self.assertIn("techGetMfgGridResolution", text)
        self.assertIn("cdfUpdateInstParam", text)
        self.assertIn("demoCandidate_probe", text)
        self.assertEqual(native_site.batch_argv("probe")[:3], ["virtuoso", "-nocdsinit", "-nograph"])

    def test_probe_integer_normalization(self):
        data = pdk_probe.normalize(PLAN, SITE, mock_table())
        self.assertEqual(len(footprints.resolve(PLAN, data)), 5)
        for key, value in FP["rules"].items():
            self.assertEqual(data["rules"][key], value)
        self.assertTrue(data["rules"]["min_implant_space"])
        for d in data["devices"].values():
            self.assertIn(d["bbox"], [dev["bbox"] for dev in FP["devices"].values()])

    def test_probe_reject_incomplete_stale_or_incompatible(self):
        table = mock_table()
        for bad in (table[:-1], table.replace("SOURCE\t", "SOURCE\t2"),
                    re.sub(r"^PIN\tU0\tD\t.*\n", "", table, flags=re.M),
                    re.sub(r"\tU0\tw\t.*", "\tU0\tw\t10u", table),
                    table.replace("VIA\tM1:M2\t", "VIA\tM1:M2\t9", 1)):
            self.assertNotEqual(bad, table)
            with self.assertRaises(ValueError):
                pdk_probe.normalize(PLAN, SITE, bad)

    def test_site_reject_ambiguous_mappings_and_injection(self):
        for change in ({"library": "../escape"}, {"tech": 'x") exit() ('}, {"shell": True},
                       {"pin_purpose": "drawing"}, {"library": SITE["tech"]},
                       {"layers": {"M1": ["m", "drawing"], "M2": ["m", "drawing"]}}):
            with self.assertRaises(ValueError):
                pdk_probe.probe_skill(PLAN, dict(SITE, **change))
        with self.assertRaises(ValueError):
            native_site.quote("x\nexit()")
        self.assertNotIn("exit", code(native_site.quote('ab\\") exit() (')))

    def test_decimal_no_rounding(self):
        um, _, _ = compiler._coordinates(2000, 10)
        self.assertEqual(um(-390), "-0.195")
        for bad in (True, 0.0, 11, 2**33):
            with self.assertRaises(ValueError):
                um(bad)
        with self.assertRaisesRegex(ValueError, "inexact"):
            compiler._coordinates(3, 1)[0](1)

    def test_stream_template_refuses_lock_or_stale_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / SITE["library"] / "OTA5" / SITE["view"]
            folder.mkdir(parents=True)
            (root / "layers.map").write_bytes(b"example")
            (folder / "layout.oa").write_bytes(b"mock")
            args = [root, SITE, "OTA5", digest(b"mock")]
            self.assertEqual(compiler.stream_argv(*args)[0], "strmout")
            with self.assertRaisesRegex(ValueError, "changed"):
                compiler.stream_argv(*args[:-1], digest(b"stale"))
            (folder / "layout.oa.cdslck").touch()
            with self.assertRaisesRegex(ValueError, "locked"):
                compiler.stream_argv(*args)


@unittest.skipUnless(k, "requires klayout.db")
class Compile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        out = Path(temp.name) / "candidate"
        measured = pdk_probe.normalize(PLAN, SITE, mock_table())
        result = layout_flow.run(out, (EX / "ota5.cdl.example").read_bytes(), "OTA5",
                                 model=native_site.read(EX / "early-rc.json.example"), footprints=measured)
        if result["status"] != "PASS":
            raise AssertionError(result["issues"])
        cls.path = out / "c00" / "ir.json"
        cls.ir = native_site.read(cls.path)

    def test_compile_exact_counts_order_callback_and_determinism(self):
        text, summary = compiler.compile_package(self.path, SITE)
        self.assertEqual(summary["release"], "HOLD")
        self.assertEqual(summary["il_sha256"], digest(text.encode()))
        self.assertEqual(text, compiler.compile_skill(self.ir, dict(reversed(list(SITE.items())))))
        tokens = code(text)
        self.assertLess(tokens.index("ddGetObj(lib)"), tokens.index("ddCreateLib("))
        self.assertLess(tokens.index("ddGetObj(lib cell view)"), tokens.index("dbOpenCellViewByType("))
        self.assertLess(tokens.index("dbSave("), tokens.index("dbClose(cv)"))
        self.assertIn("unwindProtect(", tokens)
        self.assertIn("cdfUpdateInstParam(", tokens)
        self.assertIn('"MY"', text)
        self.assertEqual(tokens.count("dbCreateParamInst("), len(self.ir["instances"]))
        self.assertEqual(tokens.count("dbCreateConnByName("), len(self.ir["instances"])*4)
        self.assertEqual(tokens.count("dbCreatePin("), len(self.ir["ports"]))
        self.assertEqual(tokens.count("dbCreateLabel("), len(self.ir["ports"]))
        self.assertEqual(tokens.count("dbCreateVia("), len(self.ir["vias"]))
        self.assertEqual(tokens.count("dbCreateRect("), len(self.ir["segments"])+len(self.ir["ports"]))

    def test_off_grid_guard_ring_floating_pin_and_scope(self):
        bad = deepcopy(self.ir)
        first = next(iter(bad["instances"].values()))
        first["origin_xy"][0] += 1
        with self.assertRaisesRegex(ValueError, "grid"):
            compiler.compile_skill(bad, SITE)
        for change in (dict(guard_rings=[{}]), dict(scope="SYNTHETIC_OTA"), dict(tech="other")):
            with self.assertRaises(ValueError):
                compiler.compile_skill(dict(self.ir, **change), SITE)
        bad = deepcopy(self.ir)
        bad["ports"]["VSS"]["box"] = [0, 0, 123400, 123400]
        with self.assertRaisesRegex(ValueError, "unbacked"):
            compiler.compile_skill(bad, SITE)

    def test_via_arrays_and_escaped_name(self):
        ir = deepcopy(self.ir)
        ir["vias"][0].update(rows=2, cols=3)
        ir["instances"]['evil\\") exit() ('] = ir["instances"].pop(next(iter(ir["instances"])))
        text = compiler.compile_skill(ir, SITE)
        self.assertIn('list("cutRows" 2) list("cutColumns" 3)', text)
        self.assertEqual(code(text).count("exit()"), 1)

    def test_probe_bound_to_mapping_but_allows_a_fresh_candidate_name(self):
        fp = pdk_probe.normalize(PLAN, SITE, mock_table())
        ir = self.ir
        self.assertEqual(ir["mapping_sha256"], fp["mapping_sha256"])
        self.assertIn("freshCandidate", compiler.compile_skill(ir, dict(SITE, library="freshCandidate")))
        site = deepcopy(SITE)
        site["devices"]["N"]["cell"] = "otherDevice"
        with self.assertRaisesRegex(ValueError, "mapping changed"):
            compiler.compile_skill(ir, site)

    def test_missing_rc_keeps_draft_on_hold(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "draft"
            result = layout_flow.run(out, (EX / "mirror2.cdl.example").read_bytes(), "MIRROR2",
                                     footprints=FP)
            self.assertEqual(result["status"], "PASS")
            text, summary = compiler.compile_package(out / "c00" / "ir.json", SITE)
            self.assertEqual((summary["rc"], summary["release"]), ("UNKNOWN", "HOLD"))
            self.assertIn("dbCreateParamInst(", code(text))

    def test_package_fails_closed_on_stale_or_failed_screen(self):
        for name, change in (("estimate", dict(status="FAIL")), ("geometry", dict(ir_sha256="stale")),
                             ("plan", dict(frame=[0, 0]))):
            with tempfile.TemporaryDirectory() as tmp:
                for file in ("ir", "estimate", "geometry", "plan"):
                    data = native_site.read(self.path.with_name(file+".json"))
                    if file == name:
                        data.update(change)
                    (Path(tmp) / (file+".json")).write_text(json.dumps(data), encoding="utf8")
                with self.assertRaises(ValueError):
                    compiler.compile_package(Path(tmp) / "ir.json", SITE)
