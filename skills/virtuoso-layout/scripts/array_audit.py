"""Screen one planned regular array and parent-only bus windows in hierarchical GDS."""
import argparse
import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

from gds_audit import change_windows, digest, k, read_design

# GDS reflects in X before rotating counterclockwise.
ORIENT = {(False, 0): "R0", (False, 90): "R90", (False, 180): "R180", (False, 270): "R270",
          (True, 0): "MX", (True, 90): "MXR90", (True, 180): "MY", (True, 270): "MYR90"}
SAMPLES = 8


def check_grid(parent, unit, args):
    nx, ny = args.shape
    if args.tol_dbu < 0:
        raise ValueError("tolerance must be nonnegative")
    for n, origin, step in zip(args.shape, args.origin, args.pitch):
        if n < 1 or step < 0 or (n > 1 and step <= 2 * args.tol_dbu):
            raise ValueError("require a positive count and unambiguous pitch on each repeated axis")
        if origin < -(2**31) or origin + (n - 1) * step >= 2**31:
            raise ValueError("array origin or last site outside GDS coordinate range")

    occupied, findings, samples = Counter(), Counter(), []
    total, worst = 0, None
    for inst in parent.each_inst():
        if inst.cell_index != unit.cell_index():
            continue
        for trans in inst.cell_inst.each_cplx_trans():
            total += 1
            xy = [trans.disp.x, trans.disp.y]
            ij, delta = [], []
            for x, start, step, n in zip(xy, args.origin, args.pitch, args.shape):
                nearest = 0 if n == 1 else min(n - 1, max(0, (x - start + step // 2) // step))
                ij.append(nearest)
                delta.append(x - start - nearest * step)
            err = max(map(abs, delta))
            orient = ORIENT.get((trans.is_mirror(), trans.angle), "non-orthogonal")
            detail = dict(origin_dbu=xy, nearest_col_row=ij, delta_dbu=delta,
                          orient=orient, magnification=trans.mag, max_axis_dbu=err)
            if worst is None or err > worst["max_axis_dbu"]:
                worst = detail
            problems = []
            if err > args.tol_dbu:
                problems.append("off_site")
            else:
                index = ij[1] * nx + ij[0]
                occupied[index] += 1
                if occupied[index] > 1:
                    problems.append("duplicate")
            if orient != args.orient or trans.mag != 1:
                problems.append("transform")
            findings.update(problems)
            if problems and len(samples) < SAMPLES:
                samples.append(dict(**detail, problems=problems))
    if not total:
        raise ValueError("unit is not a direct child of parent; verify hierarchy and master names")
    missing = nx * ny - len(occupied)
    absent = []
    if missing:
        findings["missing"] = missing
        for index in range(nx * ny):
            if index not in occupied:
                absent.append([index % nx, index // nx])
                if len(absent) == SAMPLES:
                    break
    return dict(expected=nx * ny, actual=total, occupied=len(occupied),
                worst_origin=worst, errors=dict(findings), examples=samples,
                missing_col_row_examples=absent)


def polygons(region):
    return dict(bbox_dbu=str(region.bbox()), first_bbox_dbu=str(next(iter(region.each())).bbox()),
                union_area_dbu2=region.merged().area())


def misplaced_bus(parent, unit, index, inside, local):
    """Explain what would be obscured in a flat mask view. Areas are unions, not cut counts."""
    cursor = unit.begin_shapes_rec(index)
    cursor.shape_flags = k.Shapes.SRegions
    sources = set()
    while not cursor.at_end():
        sources.add(cursor.cell().name)
        cursor.next()
    placed = k.Region()
    mask = inside.merged()
    copies = 0
    for inst in parent.each_inst():
        if inst.cell_index == unit.cell_index():
            for trans in inst.cell_inst.each_cplx_trans():
                placed.insert(mask.transformed(trans))
                copies += 1
    result = polygons(inside)
    result.update(source_cells=sorted(sources), unit_placements=copies,
                  parent_projection_bbox_dbu=str(placed.bbox()),
                  projected_union_dbu2=placed.merged().area(),
                  overlap_with_parent_direct_dbu2=(placed & local).merged().area())
    return result


def check_layers(parent, unit, layers, specs):
    if any("@" not in spec for spec in specs):
        raise ValueError("a parent bus requires an explicit layer/datatype@box")
    windows = change_windows(specs, set(layers)) or {}
    direct, nested, violations = [], [], {}
    for key, index in sorted(layers.items()):
        local = k.Region(parent.shapes(index))
        inside = k.Region(unit.begin_shapes_rec(index))
        # An iterator-backed Region can initially report nonempty for a text-only layer.
        has_local = next(iter(local.each()), None) is not None
        has_inside = next(iter(inside.each()), None) is not None
        if has_local:
            direct.append(key)
        if has_inside:
            nested.append(key)
        if key not in windows:
            continue
        issues = {}
        if not has_local:
            issues["missing_parent_bus"] = True
        else:
            outside = local - windows[key]
            if not outside.is_empty():
                issues["outside_parent_windows"] = polygons(outside)
        if has_inside:
            issues["bus_layer_in_unit"] = misplaced_bus(parent, unit, index, inside, local)
        if issues:
            violations[key] = issues
    if not nested:
        raise ValueError("no mask polygons in selected unit")
    return dict(parent_direct_layers=direct, unit_recursive_layers=nested,
                bus_checked=bool(windows), bus_errors=violations,
                other_children_not_checked=sorted({i.cell.name for i in parent.each_inst()
                                                   if i.cell_index != unit.cell_index()}))


def run(args):
    layout, parent, layers, meta = read_design(args.gds, args.parent)
    dbu = Decimal(args.dbu_um)
    if not dbu.is_finite() or dbu <= 0 or dbu != Decimal(str(layout.dbu)):
        raise ValueError("DBU mismatch; check the stream and planned coordinate units")
    unit = layout.cell(args.unit)
    if unit is None or unit.is_empty():
        raise ValueError("missing or empty unit; a hierarchical input is required")
    grid = check_grid(parent, unit, args)
    layer_check = check_layers(parent, unit, layers, args.bus)
    if digest(args.gds) != meta["sha256"]:
        raise ValueError("GDS changed during inspection")
    plan = {name: getattr(args, name) for name in
            ("parent", "unit", "dbu_um", "origin", "shape", "pitch", "orient", "tol_dbu", "bus")}
    result = dict(scope="ARRAY_GEOMETRY_ONLY", design=meta, plan=plan, grid=grid, layers=layer_check)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "array.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return int(bool(grid["errors"] or layer_check["bus_errors"]))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gds", type=Path, required=True)
    p.add_argument("--parent", required=True, help="cell containing the specified direct instances")
    p.add_argument("--unit", required=True, help="one repeated direct child master")
    p.add_argument("--dbu-um", required=True, help="expected micrometres per DBU")
    p.add_argument("--origin", type=int, nargs=2, required=True, metavar=("X0", "Y0"),
                   help="lowest planned transformed origin on each parent axis, in DBU")
    p.add_argument("--shape", type=int, nargs=2, required=True, metavar=("COLS", "ROWS"))
    p.add_argument("--pitch", type=int, nargs=2, required=True, metavar=("DX", "DY"))
    p.add_argument("--orient", choices=list(ORIENT.values()), required=True)
    p.add_argument("--tol-dbu", type=int, default=0, help="per-axis tolerance, default zero")
    p.add_argument("--bus", action="append", default=[], metavar="L/D@X1,Y1,X2,Y2",
                   help="required parent bus layer and allowed DBU rectangle, repeat for union")
    p.add_argument("--out", required=True, type=Path)
    try:
        sys.exit(run(p.parse_args()))
    except (OSError, RuntimeError, ValueError, ArithmeticError) as e:
        p.error(str(e))
