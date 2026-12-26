"""Read-only geometry summary for the two layer maps used in this collection.

Top-level text anchors and projected polygons are observations, not extracted nets.
Coordinates are in micrometres. No PDK or layout scripts are executed.
"""

import argparse
import hashlib
import json
from pathlib import Path

import klayout.db as db


SKY = {
    "Nwell": (64, 20), "active": (65, 20), "tap": (65, 44), "poly": (66, 20),
    "licon": (66, 44), "LI": (67, 20), "mcon": (67, 44), "M1": (68, 20),
    "V1": (68, 44), "M2": (69, 20), "V2": (69, 44), "M3": (70, 20),
    "V3": (70, 44), "M4": (71, 20), "V4": (71, 44), "M5": (72, 20),
    "areaid.sc": (81, 4),
}
GF = {
    "Nwell": (21, 0), "active": (22, 0), "poly": (30, 0), "contact": (33, 0),
    "M1": (34, 0), "V1": (35, 0), "M2": (36, 0), "V2": (38, 0),
    "M3": (42, 0), "V3": (40, 0), "M4": (46, 0), "V4": (41, 0),
    "M5": (81, 0), "MetalTop": (53, 0),
}
MAPS = {"sky130": SKY, "gf180mcuD": GF}


def read_geometry(path, process):
    layout = db.Layout()
    layout.read(str(path))
    tops = list(layout.top_cells())
    if len(tops) != 1:
        raise ValueError("Expected a single top cell")
    cell = tops[0]
    if any(c.is_ghost_cell() for c in layout.each_cell()):
        raise ValueError("Unresolved cell reference")
    unit = layout.dbu

    def um(i):
        return round(i * unit, 9)

    def box(b):
        return [um(x) for x in (b.left, b.bottom, b.right, b.top)]

    region, layers, labels = {}, {}, []
    drawing = MAPS[process]
    names = {spec: key for key, spec in drawing.items()}
    for i in layout.layer_indexes():
        info = layout.get_info(i)
        spec = (info.layer, info.datatype)
        code = "%d/%d" % spec
        for s in cell.shapes(i).each():
            if s.is_text() and s.text.string:
                labels.append({"text": s.text.string, "layer": code,
                               "xy_um": [um(s.text.x), um(s.text.y)]})
        raw = db.Region(cell.begin_shapes_rec(i))
        if raw.is_empty():
            continue
        merged = raw.merged()
        key = names.get(spec, code)
        region[key] = merged
        layers[key] = {
            "gds": code, "polygons_before_merge": raw.count(),
            "merged_area_um2": round(merged.area() * unit ** 2, 9),
            "bbox_um": box(merged.bbox()),
        }
    gates = (region["active"] & region["poly"]).merged()
    bb = cell.bbox()
    stats = {
        "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        "layer_map": process, "top": cell.name, "dbu_um": unit,
        "cell_definitions": layout.cells(), "bbox_um": box(bb),
        "empty_cell_definitions": sorted(c.name for c in layout.each_cell() if c.bbox().empty()),
        "span_um": [um(bb.width()), um(bb.height())],
        "metals_present": sorted(k for k in layers if k in ("M1", "M2", "M3", "M4", "M5", "MetalTop")),
        "active_poly_crossings": sorted(box(p.bbox()) for p in gates.each()),
        "top_text": sorted(labels, key=lambda d: (d["text"], d["layer"], d["xy_um"])),
        "layers": dict(sorted(layers.items())),
    }
    return stats, region


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layer_map", choices=sorted(MAPS))
    parser.add_argument("gds", type=Path)
    args = parser.parse_args()
    print(json.dumps(read_geometry(args.gds, args.layer_map)[0], indent=2))
