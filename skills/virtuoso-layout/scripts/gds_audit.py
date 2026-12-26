"""Offline mask comparison. No OA writes, no DRC, no design acceptance."""
import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

try:
    import klayout.db as k
except ImportError:
    sys.exit("Use an existing Python environment with klayout.db (KLayout).")


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_design(path, name):
    sha = digest(path)
    ly = k.Layout()
    ly.read(str(path))
    top = ly.cell(name)
    if top is None or top.is_ghost_cell() or top.is_empty():
        raise ValueError(f"missing or empty cell {name!r} in {path}")
    ghosts = [c.name for c in ly.each_cell() if c.is_ghost_cell()]
    if ghosts:
        raise ValueError(f"unresolved cells in {path}: {ghosts[:10]}")
    layers = {}
    for index in ly.layer_indexes():
        info = ly.get_info(index)
        key = f"{info.layer}/{info.datatype}"
        if info.layer < 0 or info.datatype < 0 or key in layers:
            raise ValueError(f"ambiguous layer {info} in {path}")
        layers[key] = index
    meta = dict(file=path.name, sha256=sha, cell=name, dbu_um=ly.dbu,
                bbox_dbu=str(top.bbox()), cells_in_file=ly.cells())
    return ly, top, layers, meta


def masks(design, layer, step):
    _, top, ids, _ = design
    if layer not in ids:
        return k.Region(), Counter()
    raw = k.Region(top.begin_shapes_rec(ids[layer]))
    off = Counter()
    for poly in raw.each():
        for edge in poly.each_edge():
            p = edge.p1
            if p.x % step or p.y % step:
                off[p.x, p.y] += 1
    return raw.merged(), off


def change_windows(specs, known_layers):
    """None disables the optional policy. An empty dict forbids all changes."""
    if not specs:
        return None
    if specs == ["none"]:
        return {}
    windows = {}
    for spec in specs:
        name, sep, coords = spec.partition("@")
        if name not in known_layers:
            raise ValueError(f"unknown allowed layer {name!r}")
        if not sep:
            if name in windows:
                raise ValueError(f"duplicate or conflicting permission for {name}")
            windows[name] = None
            continue
        if name in windows and windows[name] is None:
            raise ValueError(f"cannot combine full layer and window for {name}")
        if not re.fullmatch(r"-?[0-9]+(?:,-?[0-9]+){3}", coords):
            raise ValueError(f"expected four integer DBU coordinates in {spec!r}")
        x1, y1, x2, y2 = map(int, coords.split(","))
        if x2 <= x1 or y2 <= y1 or min(x1, y1) < -2147483648 or max(x2, y2) > 2147483647:
            raise ValueError(f"invalid window bounds in {spec!r}")
        windows.setdefault(name, k.Region()).insert(k.Box(x1, y1, x2, y2))
    return windows


def run(a):
    old = read_design(a.old, a.old_top or a.top)
    new = read_design(a.new, a.top)
    dbu = Decimal(str(old[0].dbu))
    if dbu != Decimal(str(new[0].dbu)):
        raise ValueError("DBU mismatch; reconcile stream units before comparing")
    grid = Decimal(a.grid_um)
    if not grid.is_finite() or grid <= 0 or grid % dbu:
        raise ValueError("grid must be a positive integral number of database units")
    step = int(grid / dbu)
    for name in a.freeze:
        if name not in old[2] or name not in new[2]:
            raise ValueError(f"missing declared frozen layer {name}")
    all_layers = set(old[2]) | set(new[2])
    specs = getattr(a, "allow_change", None)
    windows = change_windows(specs, all_layers)
    if windows and set(windows).intersection(a.freeze):
        raise ValueError("a frozen layer cannot also allow changes")
    violations = {}
    layers, vertices, changed = {}, [], []
    for layer in sorted(all_layers):
        b, before = masks(old, layer, step)
        c, after = masks(new, layer, step)
        if layer in a.freeze and (b.is_empty() or c.is_empty()):
            raise ValueError(f"no polygons on frozen layer {layer} in one input")
        plus, minus = c - b, b - c
        if not plus.is_empty() or not minus.is_empty():
            changed.append(layer)
        def area(region):
            return float(Decimal(region.area()) * dbu * dbu)
        if windows is not None and layer in changed:
            # Check both directions. A moved wire may leave the total area unchanged.
            allowed = windows.get(layer, k.Region())
            if allowed is not None:
                outside = (plus | minus) - allowed
                if not outside.is_empty():
                    violations[layer] = dict(xor_um2=area(outside),
                                             bbox_dbu=str(outside.bbox()),
                                             first_bbox_dbu=str(next(iter(outside.each())).bbox()))
        layers[layer] = dict(old_um2=area(b), new_um2=area(c), added_um2=area(plus),
                             removed_um2=area(minus), xor_um2=area(plus) + area(minus),
                             old_offgrid=sum(before.values()), new_offgrid=sum(after.values()),
                             extra_offgrid=sum((after - before).values()))
        for x, y in sorted(before.keys() | after.keys()):
            u, v = before[x, y], after[x, y]
            vertices.append((layer, x, y, x * dbu, y * dbu, u, v, max(v - u, 0)))
    if not any(v['old_um2'] for v in layers.values()) or not any(v['new_um2'] for v in layers.values()):
        raise ValueError("no measurable polygons in at least one input")
    if digest(a.old) != old[3]["sha256"] or digest(a.new) != new[3]["sha256"]:
        raise ValueError("input changed while reading")
    report = dict(scope="MASK_SCREEN_ONLY", old=old[3], new=new[3], grid_um=str(grid),
                  changed_layers=changed, frozen_layers=a.freeze,
                  frozen_changes=sorted(set(changed) & set(a.freeze)), layers=layers)
    if windows is not None:
        report.update(allowed_changes=specs, outside_allowed=violations)
    for key in ("old_offgrid", "new_offgrid", "extra_offgrid"):
        report[key] = sum(v[key] for v in layers.values())
    a.out.mkdir(parents=True, exist_ok=False)
    with (a.out / "offgrid.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow("layer,x_dbu,y_dbu,x_um,y_um,old_count,new_count,extra_count".split(","))
        writer.writerows(vertices)
    (a.out / "masks.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: val for key, val in report.items() if key not in ("layers", "old", "new")}))
    return 1 if report["frozen_changes"] or report["extra_offgrid"] or violations else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--old", required=True, type=Path)
    p.add_argument("--new", required=True, type=Path)
    p.add_argument("--top", required=True, help="case-sensitive cell name in both files")
    p.add_argument("--old-top", help="override old cell name")
    p.add_argument("--grid-um", default="0.005")
    p.add_argument("--freeze", action="append", default=[], help="frozen polygon layer/datatype, repeatable")
    p.add_argument("--allow-change", action="append", metavar="L/D[@x1,y1,x2,y2]",
                   help="restrict mask edits to listed layers or DBU windows, repeatable; 'none' freezes all")
    p.add_argument("--out", required=True, type=Path)
    try:
        sys.exit(run(p.parse_args()))
    except (ValueError, OSError, RuntimeError, ArithmeticError) as e:
        p.error(str(e))
