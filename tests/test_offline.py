"""Exercise the shipped CLIs on synthetic data, without any project files."""
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

try:
    import klayout.db as k
except ImportError:
    k = None

SKILL = Path(__file__).resolve().parents[1] / "skills" / "virtuoso-layout"
EXAMPLES = SKILL / "assets" / "examples"


class CommandTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.out = self.root / "output"

    def invoke(self, script, *args, expected=0):
        command = [sys.executable, "-B", SKILL / "scripts" / script, *args, "--out", self.out]
        result = subprocess.run(command, cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, expected, result.stderr)
        return result

    def report(self, name):
        return json.loads((self.out / name).read_text(encoding="utf-8"))

    def table(self, name):
        with (self.out / name).open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))


class CapacitanceTest(CommandTest):
    def compare(self, old=EXAMPLES / "base.csv", *extra, expected=0):
        self.invoke("coupling.py", "--old", old, "--new", EXAMPLES / "trial.csv",
                    "--pair", "IP", "IN", "--pair", "OP", "ON", *extra, expected=expected)

    def test_polarity_and_unknown_cross_coupling(self):
        self.compare()
        report = self.report("screen.json")
        self.assertEqual(report["scope"], "EXPORTED_SUMS_ONLY")
        self.assertEqual(report["incomplete_between_pairs"], 1)
        self.assertEqual(report["edges"], 7)
        self.assertEqual(report["old_sha256"], hashlib.sha256((EXAMPLES / "base.csv").read_bytes()).hexdigest())
        clk = next(r for r in self.table("neighbors.csv") if r["P"] == "IP" and r["z"] == "CLK")
        self.assertEqual([Decimal(clk[key]) for key in ("old_diff", "new_diff", "dd_if_listed")],
                         [Decimal("0.02"), Decimal("-0.04"), Decimal("-0.06")])
        terms = {r["mode"]: r for r in self.table("between_pairs.csv")}
        self.assertEqual(Decimal(terms["direct"]["dd_if_listed"]), Decimal("0.07"))
        self.assertEqual(terms["cross"]["dd_if_listed"], "")
        for row in self.table("loads_export_sum.csv"):
            self.assertEqual(Decimal(row["residual"]), 0)

    def test_missing_edge_on_one_side_is_not_zero(self):
        old = self.root / "sparse.csv"
        old.write_text("a,b,C_fF\nIP,IN,0.5\nOP,ON,0.3\n", encoding="utf-8")
        self.compare(old)
        self.assertEqual(self.report("screen.json")["edges_missing_a_side"], 5)
        missing = [row for row in self.table("edges.csv") if not row["old"]]
        self.assertEqual(len(missing), 5)
        self.assertTrue(all(row["d_if_listed"] == "" for row in missing))

    def test_rejects_malformed_rows_before_writing(self):
        path = self.root / "invalid.csv"
        for extra in ("CLK,IP,1", "CLK,CLK,1", "IN,X,NaN", "IN,X,-1", "IN,X,"):
            with self.subTest(extra=extra):
                path.write_text((EXAMPLES / "base.csv").read_text(encoding="utf-8") + extra + "\n",
                                encoding="utf-8")
                self.compare(path, expected=2)
                self.assertFalse(self.out.exists())

    def test_refuses_reused_pair_and_absent_net(self):
        for pair in (("IP", "OP"), ("CLK", "MISSING")):
            with self.subTest(pair=pair):
                self.compare(EXAMPLES / "base.csv", "--pair", *pair, expected=2)
                self.assertFalse(self.out.exists())

    def test_existing_directory_is_untouched(self):
        self.out.mkdir()
        marker = self.out / "screen.json"
        marker.write_bytes(b"existing")
        self.compare(expected=2)
        self.assertEqual(marker.read_bytes(), b"existing")
        self.assertEqual(list(self.out.iterdir()), [marker])


@unittest.skipIf(k is None, "Install requirements-gds.txt to run geometry checks")
class ArrayTest(CommandTest):
    plan = ("--origin", "100", "200", "--shape", "3", "2", "--pitch", "60", "80")
    windows = ("--bus", "90/0@96,204,240,216", "--bus", "90/0@96,284,240,296")

    def design(self, *, sites=None, layer_in_child=False, gap=False, rotated=False, no_bus=False):
        layout = k.Layout()
        layout.dbu = 0.001
        parent, tile, leaf = (layout.create_cell(name) for name in ("BANK", "TILE", "LEAF"))
        low, high = layout.layer(42, 0), layout.layer(90, 0)
        leaf.shapes(low).insert(k.Box(2, 4, 16, 18))
        leaf.shapes(high).insert(k.Text("annotation", k.Trans(8, 10)))
        if layer_in_child:
            # Hidden by the parent's bus after flattening.
            leaf.shapes(high).insert(k.Box(3, 7, 13, 13))
        tile.insert(k.CellInstArray(leaf.cell_index(), k.Trans()))
        if sites is None:
            # Enumerate the first axis backwards to check that ordering is immaterial.
            transform = k.Trans(1 if rotated else 0, False, 220, 200)
            parent.insert(k.CellInstArray(tile.cell_index(), transform,
                                          k.Vector(-60, 0), k.Vector(0, 80), 3, 2))
        else:
            for x, y, mirror in sites:
                parent.insert(k.CellInstArray(tile.cell_index(), k.Trans(0, mirror, x, y)))
        if not no_bus:
            for y in (210, 290):
                parent.shapes(high).insert(k.Box(96, y - 6, 240, y + 6))
        if gap:
            parent.shapes(high).insert(k.Box(132, 210, 138, 290))
        gds = self.root / "trial.gds"
        layout.write(str(gds))
        return gds

    def check(self, gds, *extra, orient="R0", dbu="0.001", expected=0):
        self.invoke("array_audit.py", "--gds", gds, "--parent", "BANK", "--unit", "TILE",
                    "--dbu-um", dbu, *self.plan, "--orient", orient, *extra, expected=expected)
        if expected != 2:
            return self.report("array.json")

    def test_documented_example_and_annotation(self):
        report = self.check(self.design(), *self.windows)
        self.assertEqual(report["grid"]["occupied"], 6)
        self.assertEqual(report["layers"]["unit_recursive_layers"], ["42/0"])
        self.assertTrue(report["layers"]["bus_checked"])
        self.assertEqual(report["layers"]["bus_errors"], {})

    def test_rotated_array_without_bus_claim(self):
        report = self.check(self.design(rotated=True), orient="R90")
        self.assertEqual(report["grid"]["worst_origin"]["max_axis_dbu"], 0)
        self.assertFalse(report["layers"]["bus_checked"])

    def test_duplicate_and_mirror_despite_correct_count(self):
        entries = [(100, 200, True), (100, 200, False), (220, 200, False),
                   (100, 280, False), (160, 280, False), (220, 280, False)]
        grid = self.check(self.design(sites=entries), expected=1)["grid"]
        self.assertEqual(grid["actual"], grid["expected"])
        self.assertEqual(grid["errors"], {"duplicate": 1, "missing": 1, "transform": 1})
        self.assertEqual(grid["missing_col_row_examples"], [[1, 0]])

    def test_worst_coordinate_is_not_cancelled(self):
        entries = [(x, y, False) for y in (200, 280) for x in (100, 160, 220)]
        entries[-1] = (218, 283, False)
        grid = self.check(self.design(sites=entries), "--tol-dbu", "2", expected=1)["grid"]
        self.assertEqual(grid["errors"], {"off_site": 1, "missing": 1})
        self.assertEqual(grid["worst_origin"]["delta_dbu"], [-2, 3])

    def test_hidden_child_metal_and_parent_crossing(self):
        layout = self.design(layer_in_child=True, gap=True)
        report = self.check(layout, *self.windows, expected=1)
        issues = report["layers"]["bus_errors"]["90/0"]
        self.assertEqual(issues["bus_layer_in_unit"]["bbox_dbu"], "(3,7;13,13)")
        hidden = issues["bus_layer_in_unit"]
        self.assertEqual(hidden["source_cells"], ["LEAF"])
        self.assertEqual(hidden["unit_placements"], 6)
        self.assertEqual(hidden["projected_union_dbu2"], 360)
        self.assertEqual(hidden["overlap_with_parent_direct_dbu2"], 360)
        self.assertEqual(issues["outside_parent_windows"]["bbox_dbu"], "(132,216;138,284)")
        self.assertEqual(issues["outside_parent_windows"]["union_area_dbu2"], 408)

    def test_missing_parent_bus(self):
        report = self.check(self.design(no_bus=True, layer_in_child=True), *self.windows, expected=1)
        self.assertTrue(report["layers"]["bus_errors"]["90/0"]["missing_parent_bus"])

    def test_reject_ambiguous_or_invalid_plan(self):
        gds = self.design()
        for extra, dbu in [(("--bus", "90/0"), "0.001"), (("--tol-dbu", "30"), "0.001"),
                           (("--bus", "88/0@0,0,10,10"), "0.001"), ((), "0.005")]:
            with self.subTest(extra=extra, dbu=dbu):
                self.check(gds, *extra, dbu=dbu, expected=2)
                self.assertFalse(self.out.exists())

    def test_keeps_prior_report(self):
        gds = self.design()
        self.check(gds)
        before = (self.out / "array.json").read_bytes()
        self.check(gds, *self.windows, expected=2)
        self.assertEqual(before, (self.out / "array.json").read_bytes())


@unittest.skipIf(k is None, "Install requirements-gds.txt to run geometry checks")
class GeometryTest(CommandTest):
    def design(self, name, *, left=0, width=100, dbu=0.001):
        layout = k.Layout()
        layout.dbu = dbu
        top = layout.create_cell(name)
        unit = layout.create_cell("UNIT")
        unit.shapes(layout.layer(1, 0)).insert(k.Box(0, 0, width, 100))
        top.insert(k.CellInstArray(unit.cell_index(), k.Trans(left, 0)))
        top.shapes(layout.layer(2, 0)).insert(k.Box(0, 0, 100, 100))
        path = self.root / (name + ".gds")
        layout.write(str(path))
        return path

    def compare(self, old, new, freeze="2/0", expected=0, allow=()):
        options = [arg for spec in allow for arg in ("--allow-change", spec)]
        if freeze:
            options.extend(("--freeze", freeze))
        return self.invoke("gds_audit.py", "--old", old, "--new", new,
                           "--old-top", "BASE", "--top", "TRIAL", "--grid-um", "0.005",
                           *options, expected=expected)

    def test_unlisted_layer_is_denied(self):
        self.compare(self.design("BASE"), self.design("TRIAL", left=10),
                     freeze=None, allow=["2/0"], expected=1)
        errors = self.report("masks.json")["outside_allowed"]
        self.assertEqual(list(errors), ["1/0"])
        self.assertAlmostEqual(errors["1/0"]["xor_um2"], 0.002)

    def test_removed_metal_outside_window_is_denied(self):
        self.compare(self.design("BASE"), self.design("TRIAL", left=10),
                     allow=["1/0@100,0,110,100"], expected=1)
        violation = self.report("masks.json")["outside_allowed"]["1/0"]
        self.assertAlmostEqual(violation["xor_um2"], 0.001)
        self.assertEqual(violation["bbox_dbu"], "(0,0;10,100)")

    def test_disjoint_windows_cover_only_the_edits(self):
        self.compare(self.design("BASE"), self.design("TRIAL", left=10),
                     allow=["1/0@-5,0,10,100", "1/0@100,0,110,100"])
        self.assertEqual(self.report("masks.json")["outside_allowed"], {})

    def test_whole_layer_permitted(self):
        self.compare(self.design("BASE"), self.design("TRIAL", left=10), allow=["1/0"])
        self.assertEqual(self.report("masks.json")["outside_allowed"], {})

    def test_no_edits_allowed(self):
        self.compare(self.design("BASE"), self.design("TRIAL", width=110),
                     allow=["none"], expected=1)
        self.assertIn("1/0", self.report("masks.json")["outside_allowed"])

    def test_bad_policy_never_silently_expands_permissions(self):
        old, new = self.design("BASE"), self.design("TRIAL", left=10)
        box = "1/0@0,0,20,20"
        for allow in (["1/0", box], [box, "1/0"], ["none", "1/0"], ["99/0"], ["2/0"],
                      ["1/0@1.5,0,10,10"], ["1/0@0,10,20,0"], ["1/0@0,0,0,0"]):
            with self.subTest(allow=allow):
                self.compare(old, new, allow=allow, expected=2)
                self.assertFalse(self.out.exists())

    def test_hierarchy_and_xor_area(self):
        self.compare(self.design("BASE"), self.design("TRIAL", left=10))
        report = self.report("masks.json")
        self.assertEqual(report["scope"], "MASK_SCREEN_ONLY")
        self.assertEqual(report["changed_layers"], ["1/0"])
        layer = report["layers"]["1/0"]
        self.assertAlmostEqual(layer["added_um2"], 0.001)
        self.assertAlmostEqual(layer["removed_um2"], 0.001)
        self.assertAlmostEqual(layer["xor_um2"], 0.002)
        self.assertEqual(report["extra_offgrid"], 0)

    def test_frozen_layer_change(self):
        self.compare(self.design("BASE"), self.design("TRIAL", width=110), freeze="1/0", expected=1)
        self.assertEqual(self.report("masks.json")["frozen_changes"], ["1/0"])

    def test_equal_offgrid_counts_at_different_positions(self):
        self.compare(self.design("BASE", left=1), self.design("TRIAL", left=2), expected=1)
        report = self.report("masks.json")
        self.assertEqual(report["new_offgrid"], report["old_offgrid"])
        self.assertEqual(report["extra_offgrid"], 4)
        self.assertEqual(sum(int(r["extra_count"]) for r in self.table("offgrid.csv")), 4)

    def test_historical_offgrid_is_retained(self):
        self.compare(self.design("BASE", left=1), self.design("TRIAL", left=1))
        report = self.report("masks.json")
        self.assertEqual(report["new_offgrid"], 4)
        self.assertEqual(report["extra_offgrid"], 0)

    def test_invalid_inputs_do_not_create_output(self):
        old = self.design("BASE")
        for dbu, freeze in ((0.002, "2/0"), (0.001, "99/0")):
            with self.subTest(dbu=dbu, freeze=freeze):
                self.compare(old, self.design("TRIAL", dbu=dbu), freeze, expected=2)
                self.assertFalse(self.out.exists())
