"""Offline IR checks. Distances are integer DBU. No foundry defaults."""
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import combinations

import packing
import route_choice
import route_screen
from layout_ir import DBU, SPACE, TRACK, WIDTH, GRID, metal, square, digest, CUT
from plan_source import need


def on_grid(values, grid):
    return all(type(x) is int and x % grid == 0 for x in values)


def pitch(ir, layer):
    rules = ir.get("rules")
    if rules is None:
        return TRACK
    return ir.get("track", rules["min_width"][layer] + rules["min_space"][layer])


def contains(outer, inner):
    return all(outer[i] <= inner[i] and outer[i+2] >= inner[i+2] for i in (0,1))


def branch_lengths(ir):
    return {s["id"]: route_choice.distance(s["a"], s["b"]) for s in ir["segments"]}


def separation(ir):
    """Use the actual conductor widths between facing device edges per layer."""
    rules = ir.get("rules")
    spaces = rules["min_space"] if rules else {"wire": SPACE}
    floor = min(spaces.values())
    rows = defaultdict(list)
    for key,u in ir["instances"].items():
        rows[u["slot"][1]].append((key,u["box"]))
    bands = [sorted(row, key=lambda item:item[1][0]) for _,row in sorted(rows.items())]
    sections = {}
    def section(i, first, second):
        name, a = first
        other, b = second
        j = 1-i
        lo, hi = max(a[j], b[j]), min(a[j+2], b[j+2])
        if hi <= lo:
            return
        widths = defaultdict(dict)
        for s in ir["segments"]:
            x = s["a"][i]
            r = metal(s)
            if (x == s["b"][i] and a[i+2] < x < b[i] and
                    max(r[j], lo) < min(r[j+2], hi)):
                layer = s["layer"] if rules else "wire"
                if layer in spaces:
                    widths[layer][x] = max(widths[layer].get(x, 0), s["width"])
        if not widths:
            widths[min(spaces, key=spaces.get)] = {}
        cuts = {layer: dict(widths=list(lines.values()),
                            spaces=[spaces[layer]]*(len(lines)+1))
                for layer, lines in widths.items()}
        key = name+"|"+other
        sections[key] = route_choice.gap(dict(
            edges=[a,b], axis="xy"[i], pitch=min(pitch(ir, layer) for layer in widths),
            grid=ir.get("grid", GRID), floor=floor, sections=cuts))
        sections[key]["tracks"] = sorted({x for lines in widths.values() for x in lines})
    for band in bands:
        for a,b in zip(band, band[1:]):
            section(0,a,b)
    for bottom,top in zip(bands,bands[1:]):
        for a in bottom:
            for b in top:
                section(1,a,b)
    return sections


def check_packing(slots, record):
    """Verify a selected placement against the measured effective footprints."""
    data = record["comparison"]
    need(set(data["units"]) == set(slots), "packing inventory")
    choice = record["selected"]
    expected = data["candidates"][choice]
    for uid,(x,y,u,v) in slots.items():
        need(data["units"][uid] == [u-x,v-y] and expected[uid] == [x,y],
             f"packing footprint mismatch {uid}")
    result = packing.compare(data)
    need(not result["missing"], f"missing packing candidates {result['missing']}")
    return dict(selected=choice, **result)


def rows(ir, records):
    groups = defaultdict(dict)
    for uid,u in ir["instances"].items():
        groups[f"{u['group']}.{u['row']}"][uid] = u["slot"]
    need(not set(records)-groups.keys(), "foreign packing group")
    result = {}
    for key,slots in groups.items():
        units = {u:[b[2]-b[0],b[3]-b[1]] for u,b in slots.items()}
        pos = {u:b[:2] for u,b in slots.items()}
        metrics = packing.measure(units,pos,[])
        required = metrics["row_ratio"] > 1.5 or metrics["fill"] < .7
        row = dict(metrics=metrics, required=required,
                   status="MISSING" if required else "NOT_APPLICABLE",
                   basis="measured row of effective slots")
        if key in records:
            row["check"] = check_packing(slots, records[key])
            row["status"] = "CHECKED"
        result[key] = row
    return result


def via_landings(ir, via):
    """Return each required enclosure rectangle or {} for an invalid stack."""
    lo, hi = via["lower"], via["upper"]
    x, y = via["xy"]
    rows, cols = via.get("rows", 1), via.get("cols", 1)
    grid = ir.get("grid", GRID)
    if (lo == hi or not on_grid((x, y), grid)
            or any(type(n) is not int or n < 1 for n in (rows, cols))):
        return {}
    rules = ir.get("rules")
    if rules is None:
        if (rows, cols) != (1, 1) or via.get("size", CUT) != CUT:
            return {}
        return {layer: square([x,y], WIDTH) for layer in (lo, hi)}
    spec = rules.get("vias", {}).get(lo+":"+hi)
    if not spec or via.get("size") != spec["size"]:
        return {}
    size, step = spec["size"], spec["pitch"]
    if (type(via["size"]) is not int or type(step) is not int
            or not 0 < size < step or step % grid or size % (2*grid)):
        return {}
    hx, hy = size + (cols-1)*step, size + (rows-1)*step
    if hx % (2*grid) or hy % (2*grid):
        return {}
    result = {}
    for layer in (lo, hi):
        enc = rules["via_enclosure"].get(layer)
        if type(enc) is not int or enc < 0 or enc % grid:
            return {}
        dx, dy = hx//2 + enc, hy//2 + enc
        result[layer] = [x-dx,y-dy,x+dx,y+dy]
    return result


def check_wells(ir):
    """Compare body assignments before stamping. Null boxes share a substrate
    unless explicit, distinct domain identifiers isolate them.
    """
    domains = ir.get("well_domains")
    if domains is None:
        return []
    units = ir["instances"]
    errors = ["WELL_INVENTORY "+k for k in sorted(units.keys() ^ domains.keys())]
    groups = defaultdict(list)
    for key in sorted(units.keys() & domains.keys()):
        unit, well = units[key], domains[key]
        kind = well["well_type"]
        body = well["body_net"]
        if not body or body != unit["pins"]["B"]:
            errors.append("WELL_BODY_MISMATCH "+key)
        if well["well_box"] is not None:
            route_choice.rectangle(well["well_box"])
        groups[unit["polarity"], kind].append((key, well))
    for (_, kind), entries in groups.items():
        limit = ir.get("rules", {}).get("min_well_space", {}).get(kind, 0)
        need(type(limit) is int and limit >= 0, "invalid minimum well separation")
        for (a,u),(b,v) in combinations(entries, 2):
            first, second = u["well_box"], v["well_box"]
            if (u["body_net"] == v["body_net"]
                    and units[a]["pins"]["B"] == units[b]["pins"]["B"]):
                if first and second and 0 < max(route_choice.offsets(first,second)) < limit:
                    errors.append(f"WELL_SPACING {a}/{b}")
                continue
            d, e = u.get("domain"), v.get("domain")
            if first is None or second is None:
                conflict = not (d and e and d != e)
            else:
                gap = max(route_choice.offsets(first, second))
                conflict = (d and d == e) or gap <= 0 or gap < limit
            if conflict:
                errors.append(f"WELL_BODY_CONFLICT {a}/{b}")
    return errors


def check_access_spacing(terminals, spaces):
    """A measured port may extend past the wire landing, even into a nearby cell."""
    errors = []
    for (a,t), (b,u) in combinations(terminals.items(), 2):
        layer = t["layer"]
        if (u["layer"] != layer or t["net"] == u["net"]
                or "access_box" not in t or "access_box" not in u):
            continue
        distance = max(route_choice.offsets(t["access_box"], u["access_box"]))
        if distance < spaces.get(layer, 0):
            errors.append(f"ACCESS_SPACING {a}/{b} {distance}")
    return errors


def verify(ir, plan, packing_records=None):
    """Check all edges, vias and access windows before a GDS is emitted."""
    instances = ir["instances"]
    grid = ir.get("grid", GRID)
    need(type(grid) is int and grid > 0, "invalid grid")
    rules = ir.get("rules")
    widths = rules["min_width"] if rules else dict(M1=WIDTH,M2=WIDTH)
    spaces = rules["min_space"] if rules else dict(M1=SPACE,M2=SPACE)
    issues = check_slots(ir, plan) + continuity(ir) + check_wells(ir)
    expected = {name:d["units"] for name,d in plan["devices"].items()}
    if Counter(u["device"] for u in instances.values()) != expected:
        issues.append("UNIT_INVENTORY")
    term_nets = defaultdict(set)
    windows = []
    for tid,t in ir["terminals"].items():
        unit = instances[t["unit"]]
        device,_,pin = t["endpoint"].rpartition(".")
        access = t.get("access_box", t["window"])
        if (device != unit["device"] or plan["devices"][device]["pins"][pin] != t["net"]
                or unit["pins"].get(pin) != t["net"]
                or t["layer"] not in widths or not on_grid(t["xy"], grid)
                or t["window"] != square(t["xy"], widths[t["layer"]])
                or not on_grid(access, grid) or not contains(access, t["window"])
                or ("access_box" in t and not contains(unit["box"], access))):
            issues.append("ACCESS "+tid)
        term_nets[t["unit"]].add(pin)
        windows.append([t["unit"],t["net"],t["layer"],access])
    issues.extend(check_access_spacing(ir["terminals"], spaces))
    for key,u in instances.items():
        if plan["devices"][u["device"]].get("block") != u["group"]:
            issues.append("DEVICE_BLOCK "+key)
        if (not contains(ir["blocks"][u["group"]], u["slot"])
                or not contains(u["slot"],u["box"])
                or not contains(u["box"],u.get("core_box", u["box"]))
                or not all(on_grid(u.get(field, []), grid)
                           for field in ("origin_xy", "slot", "box", "core_box"))):
            issues.append("OUTSIDE_BLOCK "+key)
        if term_nets[key] != set("DGSB"):
            issues.append("TERMINALS "+key)
    for (a,u),(b,v) in combinations(instances.items(),2):
        if max(route_choice.offsets(u["slot"],v["slot"])) < 0:
            issues.append(f"SLOT_OVERLAP {a}/{b}")

    by_layer = defaultdict(list)
    routes = []
    ids = set()
    frame = ir["frame"]
    for s in ir["segments"]:
        r = metal(s)
        name, layer, net = s["id"], s["layer"], s["net"]
        declared = plan["nets"].get(net, {}).get("widths", {})
        planned = ir.get("net_widths", {}).get(net, {})
        if (name in ids or layer not in widths or layer not in spaces
                or type(s["width"]) is not int or s["width"] < widths[layer]
                or s["width"] != declared.get(layer, s["width"])
                or s["width"] != planned.get(layer, s["width"])
                or s["width"] % (2*grid) or not contains(frame, r)
                or not on_grid(r, grid)
                or (s["a"][0] == s["b"][0]) == (s["a"][1] == s["b"][1])):
            issues.append("WIRE "+name)
        ids.add(name)
        by_layer[layer].append((name,net,r))
        routes.append([net,layer,r])
    cores = {k:u.get("core_box", u["box"]) for k,u in instances.items()}
    geom = route_screen.check(dict(frame=frame, cores=cores,
                              layers={n:spec["layers"] for n,spec in plan["nets"].items()},
                              routes=routes, windows=windows))
    issues.extend(geom["issues"])
    min_space = {}
    for layer,wires in by_layer.items():
        for (a,n,r),(b,m,s) in combinations(wires,2):
            if n == m:
                continue
            distance = max(route_choice.offsets(r,s))
            if distance < spaces.get(layer, 0):
                issues.append(f"SPACING {a}/{b} {distance}")
            min_space[layer] = min(distance, min_space.get(layer,distance))
    for key,t in ir["terminals"].items():
        if "access_box" not in t:
            continue
        for name, net, r in by_layer[t["layer"]]:
            if net != t["net"] and max(route_choice.offsets(r,t["access_box"])) < spaces.get(t["layer"], 0):
                issues.append(f"SPACING {name}/{key}")
    def covered(n, layer, box):
        return any(net == n and contains(r,box) for _,net,r in by_layer[layer])
    sites = set()
    cut_boxes = defaultdict(list)
    for via in ir["vias"]:
        pads = via_landings(ir, via)
        site = (via["lower"], via["upper"], *via["xy"])
        array = [via.get("rows", 1), via.get("cols", 1)]
        net = via["net"]
        if (via["id"] in ids or not pads or "size" not in via
                or site in sites or array != plan["nets"].get(net, {}).get("via_array", array)
                or array != ir.get("via_arrays", {}).get(net, array)
                or (rules is None and (via["lower"], via["upper"]) != ("M1", "M2"))
                or not all(covered(net,layer,box) for layer,box in pads.items())):
            issues.append("VIA "+via["id"])
        sites.add(site)
        ids.add(via["id"])
        if rules and pads:
            # Remove enclosure from the full array extent. Same-net cuts also
            # need pitch clearance, independently of the metal-spacing rule.
            pair = via["lower"]+":"+via["upper"]
            enc = rules["via_enclosure"][via["lower"]]
            x, y, u, v = pads[via["lower"]]
            cut_boxes[pair].append((via["id"], [x+enc,y+enc,u-enc,v-enc]))
    for pair, boxes in cut_boxes.items():
        spec = rules["vias"][pair]
        for (a,r), (b,s) in combinations(boxes, 2):
            distance = max(route_choice.offsets(r,s))
            if distance < spec["pitch"] - spec["size"]:
                issues.append(f"VIA_SPACING {a}/{b} {distance}")
    if set(ir["ports"]) != set(plan["schematic"]["ports"]):
        issues.append("PORT_INVENTORY")
    for n,p in ir["ports"].items():
        if (n != p["net"] or not covered(n,p["layer"],p["box"]) or
                not contains(p["window"],p["box"]) or not on_grid(p["box"], grid)
                or not on_grid(p["xy"], grid) or not contains(p["box"], p["xy"]*2)):
            issues.append("PORT "+n)
    gaps = separation(ir)
    trial = rows(ir, packing_records or {})
    issues.extend("PACKING_REQUIRED "+k for k,v in trial.items() if v["status"] == "MISSING")
    issues.extend("TIGHT "+k for k,v in gaps.items() if v["state"] == "TOO_TIGHT")
    return dict(scope="NATIVE_CANDIDATE_GEOMETRY" if rules else "SYNTHETIC_GEOMETRY",
                ir_sha256=digest(ir),
                status="FAIL" if issues else "PASS", issues=issues, geometry=geom,
                packing=trial, distances=gaps, min_wire_space=min_space,
                repack=[k for k,v in gaps.items() if v["state"] == "REPACK"],
                interactions=interactions(ir), branches=branch_lengths(ir),
                vias=sorted(v["id"] for v in ir["vias"]))

ORIENT = {"R0": 0, "MY": 1, "MX": 2, "R180": 3}


def check_slots(ir, plan):
    """Reverse map measured slots to the frozen pattern, not just a group name."""
    errors = []
    units = ir["instances"]
    permissions = {name:m["allowed_orients"] for m in plan["match"].values()
                   if "allowed_orients" in m for name in m["members"]}
    for key,u in units.items():
        name = u["device"]
        declarations = [d["allowed_orients"] for d in (u, ir, plan["devices"][name])
                        if "allowed_orients" in d]
        if name in permissions:
            declarations.append(permissions[name])
        if (u["orient"] not in ORIENT
                or not all(isinstance(options, list) and u["orient"] in options
                           for options in declarations or [["R0"]])):
            errors.append("ORIENT "+key)

    def units_per_pitch(value):
        n = Decimal(str(value)) * ir.get("dbu_per_um", DBU)
        need(n.is_finite() and n > 0 and n % ir.get("grid", GRID) == 0, "invalid pitch")
        return int(n)

    for group,m in plan["match"].items():
        members = m["members"]
        block = plan["devices"][members[0]]["block"]
        x,y,X,Y = ir["blocks"][block]
        got, directions = {}, {}
        for key,u in units.items():
            if u["group"] != block:
                continue
            a,b,c,d = u["slot"]
            center = (c+a,d+b)  # twice the DBU centre
            if center in got:
                errors.append("DUPLICATE_SITE "+key)
            got[center] = u["device"]
            if u["orient"] in ORIENT:
                directions[center] = ORIENT[u["orient"]]
        dx,dy = map(units_per_pitch,m["pitch_um"])
        expected = {(x+X+(2*j+1-len(row))*dx,y+Y+(2*i+1-len(m["rows"]))*dy):
                    members["AB".index(code)]
                    for i,row in enumerate(m["rows"]) for j,code in enumerate(row) if code != "."}
        if got != expected:
            errors.append("MEMBERS_OR_PITCH "+group)
        # Reflections compose by XOR. All populated pairs about one axis
        # must agree on either a common orientation or the axial mirror.
        for axis, middle in enumerate((x+X, y+Y)):
            relations = set()
            for center, orientation in directions.items():
                if center[axis] >= middle:
                    continue
                opposite = list(center)
                opposite[axis] = 2*middle-center[axis]
                other = directions.get(tuple(opposite))
                if other is not None:
                    relations.add(orientation ^ other)
            if len(relations) > 1 or relations - {0, 1 << axis}:
                errors.append("ORIENT_SYMMETRY "+group)
                break
    return errors


def continuity(ir):
    """Conductor components from rectangle overlap and enclosed via cuts."""
    issues = []
    groups = defaultdict(list)
    for s in ir["segments"]:
        groups[s["net"]].append((s["layer"],metal(s)))
    vias = defaultdict(list)
    for v in ir["vias"]:
        vias[v["net"]].append(v)
    pins = defaultdict(list)
    for key,p in list(ir["terminals"].items()) + list(ir["ports"].items()):
        pins[p["net"]].append((key,p))
    widths = ir.get("rules", {}).get("min_width", {})
    for net in sorted(set(groups) | set(pins) | set(vias)):
        lines = groups[net]
        parent = list(range(len(lines)))
        def root(i):
            while i != parent[i]:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i,(layer,r) in enumerate(lines):
            for j,(other,t) in enumerate(lines[:i]):
                if layer == other and max(route_choice.offsets(r,t)) < 0:
                    parent[root(i)] = root(j)
        for via in vias[net]:
            pads = via_landings(ir, via)
            hits = [i for i,(layer,r) in enumerate(lines)
                    if layer in pads and contains(r,pads[layer])]
            if not pads or {lines[i][0] for i in hits} != set(pads):
                issues.append("OPEN_VIA "+via.get("id", net))
                continue
            for i in hits[1:]:
                parent[root(i)] = root(hits[0])
        for key,p in pins[net]:
            landing = square(p["xy"], widths.get(p["layer"], WIDTH))
            if not any(l == p["layer"] and contains(r, landing) for l,r in lines):
                issues.append("OPEN_PIN "+key)
        if len({root(i) for i in range(len(lines))}) != 1:
            issues.append("OPEN "+net)
    return issues

def interactions(ir):
    """List every cross-net crossing and close parallel run. No inferred permission."""
    crossings,near = [],[]
    for a,b in combinations(ir["segments"],2):
        if a["net"] == b["net"]:
            continue
        r,s = metal(a),metal(b)
        dx,dy = route_choice.offsets(r,s)
        record = dict(segments=[a["id"],b["id"]], nets=[a["net"],b["net"]])
        if a["layer"] != b["layer"] and max(dx,dy) < 0:
            # A crossing is never an implicit waiver.
            box = [max(r[0],s[0]),max(r[1],s[1]),min(r[2],s[2]),min(r[3],s[3])]
            crossings.append(dict(record,box=box))
        if a["layer"] != b["layer"]:
            continue
        vertical = a["a"][0] == a["b"][0]
        if vertical != (b["a"][0] == b["b"][0]):
            continue
        if "rules" in ir and any(a["layer"] not in ir["rules"][field]
                                  for field in ("min_width", "min_space")):
            continue
        axis = int(vertical)
        lo, hi = sorted((a["a"][axis], a["b"][axis]))
        start, end = sorted((b["a"][axis], b["b"][axis]))
        overlap = min(hi, end) - max(lo, start)
        distance = dx if vertical else dy
        if distance < pitch(ir, a["layer"]) and overlap > 0:
            near.append(dict(record,space=distance,parallel=overlap))
    return dict(crossings=crossings, close_parallel=near)
