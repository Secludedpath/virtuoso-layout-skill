"""Synthetic IR stream-out and physical GDS readback (no PDK, OA or signoff).

Integer GDS property 1 stores a unit ID or net, 2 stores its device or
port metal, 3 binds each SREF to the complete input IR. These tags provide
identity only. The reader also checks transformations, shapes and labels.
"""
from collections import Counter, defaultdict
import hashlib
import math
from pathlib import Path

import klayout.db as k

from layout_ir import digest, cut_centers


ORIENT = {"R0": k.Trans.R0, "R90": k.Trans.R90, "R180": k.Trans.R180,
          "R270": k.Trans.R270, "MX": k.Trans.M0, "MY": k.Trans.M90,
          "MXR90": k.Trans.M45, "MYR90": k.Trans.M135}
METALS = {"M1", "M2"}


def _check(ir):
    if type(ir["dbu_per_um"]) is not int or ir["dbu_per_um"] <= 0:
        raise ValueError("Invalid DBU scale")
    layers = ir["layers"]
    if (set(layers) != METALS | {"V12", "N", "P", "PIN", "LABEL"}
            or not all(len(pair) == 2 and all(type(n) is int and 0 <= n <= 65535 for n in pair)
                       for pair in layers.values())
            or len(set(map(tuple, layers.values()))) != len(layers)):
        raise ValueError("Invalid or ambiguous GDS layer map")
    if not ir["instances"] or not ir["top"] or not ir["candidate"]:
        raise ValueError("Missing synthetic design identity")
    for s in ir["segments"]:
        if (s["layer"] not in METALS
                or (s["a"][0] == s["b"][0]) == (s["a"][1] == s["b"][1])):
            raise ValueError(f"Invalid segment {s['id']}")
    for v in ir["vias"]:
        if (v["lower"], v["upper"]) != ("M1", "M2"):
            raise ValueError(f"Invalid via {v['id']}")
    for name, port in ir["ports"].items():
        if port["net"] != name or port["layer"] not in METALS:
            raise ValueError(f"Invalid port {name}")


def _dbu(values, count):
    if len(values) != count or any(type(v) is not int or abs(v) > 2147483647 for v in values):
        raise ValueError(f"Expected integer DBU coordinates: {values}")
    return values


def _box(values):
    x, y, u, v = _dbu(values, 4)
    if x >= u or y >= v:
        raise ValueError("Nonpositive rectangle")
    return k.Box(x, y, u, v)


def _half(width):
    if type(width) is not int or width <= 0 or width % 2:
        raise ValueError("Expected a positive, even width in DBU")
    return width // 2


def export(ir, path):
    """Write a fresh synthetic GDS. Refuse to overwrite existing evidence."""
    _check(ir)
    source = digest(ir)
    ly = k.Layout()
    ly.dbu = 1.0 / ir["dbu_per_um"]
    top = ly.create_cell(ir["top"])
    layers = {name: ly.layer(*pair) for name, pair in sorted(ir["layers"].items())}
    units = {}
    for uid, spec in sorted(ir["instances"].items()):
        bounds = _box(spec["box"])
        rotation = ORIENT[spec["orient"]]
        local = bounds.transformed(rotation.inverted())
        key = (spec["polarity"].upper(), local.width(), local.height())
        if key not in units:
            cell_name = f"IR_{key[0]}_{len(units)}"
            unit = ly.create_cell(cell_name + "_" if cell_name == top.name else cell_name)
            unit.shapes(layers[key[0]]).insert(k.Box(0, 0, *key[1:]))
            units[key] = unit
        origin = rotation * local.p1
        transform = k.Trans(rotation, origin.x, origin.y)
        inst = top.insert(k.CellInstArray(units[key].cell_index(), transform))
        inst.set_property(1, uid)
        inst.set_property(2, spec["device"])
        inst.set_property(3, source)

    def add(layer, figure, net, metal=None):
        shape = top.shapes(layers[layer]).insert(figure)
        shape.set_property(1, net)
        if metal:
            shape.set_property(2, metal)

    for s in ir["segments"]:
        x, y = _dbu(s["a"], 2)
        u, v = _dbu(s["b"], 2)
        h = _half(s["width"])
        add(s["layer"], _box([min(x, u)-h, min(y, v)-h, max(x, u)+h, max(y, v)+h]), s["net"])
    for v in ir["vias"]:
        h = _half(v["size"])
        for point in cut_centers(ir,v):
            x,y = _dbu(point,2)
            add("V12", _box([x-h, y-h, x+h, y+h]), v["net"])
    for net, spec in sorted(ir["ports"].items()):
        add("PIN", _box(spec["box"]), net, spec["layer"])
        add("LABEL", k.Text(net, k.Trans(*_dbu(spec["xy"], 2))), net, spec["layer"])

    options = k.SaveLayoutOptions()
    options.format = "GDS2"
    options.gds2_max_cellname_length = 255
    options.gds2_write_timestamps = False
    stream = ly.write_bytes(options)
    with Path(path).open("xb") as f:
        f.write(stream)


def _components(ir, top, layer_names, report):
    """Ignore GDS properties. Flood bare metal islands through actual cut boxes."""
    islands, cuts = [], []
    for index, layer in layer_names.items():
        if layer in METALS:
            # A property-aware merge could keep shorted, differently tagged nets apart.
            region = k.Region()
            for shape in top.shapes(index).each():
                if shape.is_box() or shape.is_polygon() or shape.is_path():
                    region.insert(shape.polygon)
            region.merge()
            islands.extend((layer, k.Region(poly)) for poly in region.each())
        elif layer == "V12":
            cuts.extend(s.box for s in top.shapes(index).each() if s.is_box())
    parent = list(range(len(islands)))

    def root(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def land(layer, box):
        hits = [i for i,(name,polygon) in enumerate(islands)
                if layer == name and polygon.bbox().overlaps(box)
                and (k.Region(box) - polygon).is_empty()]
        if len(hits) != 1:
            report["issues"].append(f"PHYSICAL_LANDING:{layer}:{box}")
            return None
        return root(hits[0])

    for cut in cuts:
        a,b = land("M1",cut), land("M2",cut)
        if a is not None and b is not None:
            parent[a] = b
    islands_by_net = defaultdict(set)
    nets_by_island = defaultdict(set)
    for group, key in (("terminals","window"), ("ports","box")):
        for pin in ir.get(group,{}).values():
            index = land(pin["layer"], _box(pin[key]))
            if index is not None:
                islands_by_net[pin["net"]].add(index)
                nets_by_island[index].add(pin["net"])
    for net,nodes in sorted(islands_by_net.items()):
        if len(nodes) > 1:
            report["issues"].append(f"PHYSICAL_OPEN:{net}")
    for nets in nets_by_island.values():
        if len(nets) > 1:
            report["issues"].append("PHYSICAL_SHORT:" + ",".join(sorted(nets)))
    components = {root(i) for i in range(len(islands))}
    if components - nets_by_island.keys():
        report["issues"].append("UNATTACHED_METAL")
    report["physical_components"] = len(components)
    report["connected_nets"] = sorted(islands_by_net)


def _read(ir, stream, report):
    ly = k.Layout()
    ly.read_bytes(stream)
    issues = report["issues"]
    if not math.isclose(ly.dbu, 1 / ir["dbu_per_um"], rel_tol=1e-12):
        issues.append(f"DBU:{ly.dbu}")
    if [c.name for c in ly.top_cells()] != [ir["top"]]:
        issues.append("TOP")
        return
    top = ly.top_cell()
    by_number = {tuple(pair): key for key, pair in ir["layers"].items()}
    layer_names = {}
    for i in ly.layer_indexes():
        info = ly.get_info(i)
        layer = by_number.get((info.layer, info.datatype))
        if layer is None:
            issues.append(f"LAYER:{info}")
        layer_names[i] = layer

    seen = set()
    for inst in top.each_inst():
        uid = inst.property(1)
        spec = ir["instances"].get(uid)
        if not spec or uid in seen or inst.size() != 1 or inst.is_complex():
            issues.append(f"INSTANCE:{uid}")
            continue
        seen.add(uid)
        if inst.property(3) != report["ir_sha256"]:
            issues.append(f"STALE_IR:{uid}")
        if inst.property(2) != spec["device"]:
            issues.append(f"MEMBER:{uid}")
        if inst.trans.rot != ORIENT[spec["orient"]].rot:
            issues.append(f"ORIENT:{uid}")
        if inst.cell.child_instances():
            issues.append(f"UNEXPECTED_HIERARCHY:{uid}")
        shapes = [(layer_names[i], s) for i in layer_names for s in inst.cell.shapes(i).each()]
        if (len(shapes) != 1 or shapes[0][0] != spec["polarity"].upper()
                or not shapes[0][1].is_box()
                or shapes[0][1].box.transformed(inst.trans) != _box(spec["box"])):
            issues.append(f"CORE:{uid}")
    issues.extend(f"MISSING_INSTANCE:{uid}" for uid in sorted(set(ir["instances"]) - seen))
    report["instances"] = len(seen)

    # Compare net-by-net masks, independent of segment order or equivalent splits.
    actual, wanted = defaultdict(k.Region), defaultdict(k.Region)
    pins, labels, cuts = Counter(), Counter(), Counter()
    for i, layer in layer_names.items():
        for shape in top.shapes(i).each():
            net, metal = shape.property(1), shape.property(2)
            if layer in METALS and (shape.is_box() or shape.is_polygon() or shape.is_path()):
                actual[layer, net].insert(shape.polygon)
            elif layer == "V12" and shape.is_box():
                cuts[net, str(shape.box)] += 1
            elif layer == "PIN" and shape.is_box():
                pins[net, metal, str(shape.box)] += 1
            elif layer == "LABEL" and shape.is_text():
                d = shape.text.trans.disp
                labels[net, metal, shape.text.string, d.x, d.y] += 1
            else:
                issues.append(f"UNEXPECTED_SHAPE:{layer}:{net}")

    for s in ir["segments"]:
        h = _half(s["width"])
        points = [k.Point(*_dbu(s[key], 2)) for key in ("a", "b")]
        wanted[s["layer"], s["net"]].insert(k.Path(points, s["width"], h, h).polygon())
    for key in sorted(set(wanted) | set(actual), key=str):
        diff = actual[key] ^ wanted[key]
        if not diff.is_empty():
            issues.append(f"METAL:{key[0]}:{key[1]}:{diff.bbox()}")
    for uid, terminal in ir.get("terminals", {}).items():
        layer, net = terminal["layer"], terminal["net"]
        window = _box(terminal["window"])
        if (not window.contains(k.Point(*_dbu(terminal["xy"], 2)))
                or not (k.Region(window) - actual[layer, net]).is_empty()):
            issues.append(f"TERMINAL_LANDING:{uid}:{net}")
    for via in ir["vias"]:
        for point in cut_centers(ir,via):
            center = k.Point(*_dbu(point, 2))
            cut = k.Box(center, center).enlarged(_half(via["size"]))
            cuts[via["net"], str(cut)] -= 1
            for layer in METALS:
                enc = ir.get("rules",{}).get("via_enclosure",{}).get(layer,0)
                if not (k.Region(cut.enlarged(enc)) - actual[layer, via["net"]]).is_empty():
                    issues.append(f"VIA_LANDING:{via['id']}:{layer}")
    for net, port in ir["ports"].items():
        layer, box = port["layer"], _box(port["box"])
        pins[net, layer, str(box)] -= 1
        labels[net, layer, net, *port["xy"]] -= 1
        if (not box.contains(k.Point(*_dbu(port["xy"], 2)))
                or not (k.Region(box) - actual[layer, net]).is_empty()):
            issues.append(f"PORT_LANDING:{net}")
    _components(ir,top,layer_names,report)
    for name, counts in (("VIA", cuts), ("PORT", pins), ("LABEL", labels)):
        issues.extend(f"{name}:{key}:{delta:+}" for key, delta in counts.items() if delta)


def compare(ir, path):
    """Reopen a GDS byte snapshot and bind the result to that exact file and IR."""
    report = dict(scope="SYNTHETIC_GDS_READBACK", issues=[], status="FAIL")
    try:
        stream = Path(path).read_bytes()
        report["sha256"] = hashlib.sha256(stream).hexdigest()
        report["ir_sha256"] = digest(ir)
        _check(ir)
        _read(ir, stream, report)
    except (OSError, RuntimeError, TypeError, ValueError, KeyError, IndexError, OverflowError) as exc:
        report["issues"].append(f"READBACK:{exc}")
    if not report["issues"]:
        report["status"] = "PASS"
    return report
