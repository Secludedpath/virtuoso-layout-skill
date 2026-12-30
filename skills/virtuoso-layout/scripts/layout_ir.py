"""Layout IR v1. Synthetic and measured routing sketches, all in integer DBU."""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal
from itertools import permutations
import hashlib
import json

from plan_source import need, scalar

DBU = 1000
GRID = 5
LAYERS = dict(M1=[10, 0], M2=[11, 0], V12=[12, 0], N=[1, 0], P=[2, 0],
              PIN=[20, 0], LABEL=[21, 0])
WIDTH, SPACE, TRACK, CUT = 140, 140, 300, 80


def digest(value):
    if not isinstance(value, bytes):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(value).hexdigest()


def dbu(um):
    need(type(um) in (int, float), "expected micrometres")
    units = Decimal(str(um)) * DBU
    need(units.is_finite() and abs(units) < 2**29 and units % GRID == 0,
         f"off-grid or invalid µm value {um}")
    return int(units)


def centered(lo, hi, count, pitch):
    span = hi - lo - count * pitch
    need(count > 0 and span >= 0, f"cannot fit {count} slots at pitch {pitch} DBU")
    first = lo + (span + pitch) // 2
    need((span + pitch) % (2 * GRID) == 0, "off-grid slot centre")
    return [first + i * pitch for i in range(count)]


def square(xy, size):
    x, y = xy
    return [x-size//2, y-size//2, x+size//2, y+size//2]


def metal(s):
    x, y = s["a"]
    u, v = s["b"]
    h = s["width"] // 2
    return [min(x,u)-h, min(y,v)-h, max(x,u)+h, max(y,v)+h]


def add_unit(ir, plan, group, uid, name, cx, cy, row, models, slot_width):
    # Footprints illustrate routing access. Dimensions are deliberately scaled
    # into a common slot. W, L and the unsplit CDL record stay attached.
    dev = plan["devices"][name]
    params = dev["params"]
    w, l = [scalar(params[k]) * 1e6 for k in ("w", "l")]
    need(max(w,l) < 10000, f"{name}: check SI dimensions and model units")
    hx = 1050 + min(300, round(l * 20) * GRID)
    hy = 250 + min(200, round(w * 10) * GRID)
    y = cy - TRACK
    box = [cx-hx, y-hy, cx+hx, y+hy]
    unit = dict(device=name, group=group, row=row, orient="R0", box=box,
                slot=[cx-slot_width//2, cy-1500, cx+slot_width//2, cy+1500],
                polarity=models[dev["model"]], model=dev["model"],
                params=deepcopy(params), pins=deepcopy(dev["pins"]))
    need(uid not in ir["instances"], "duplicate unit")
    ir["instances"][uid] = unit
    for pin, offset in (("D", -500), ("G", 750), ("S", 500), ("B", -750)):
        endpoint = name+"."+pin
        take = plan["collect"].get(endpoint)
        taps = [None] if take is None else take["taps_um"]
        need(len(taps) <= 4, f"{endpoint}: more than four abstract access sites")
        if take:
            need(abs(w - take["finger_um"]) < 1e-9, f"{endpoint}: finger width mismatch")
        sign = 1 if pin in "DG" else -1
        for i, tap in enumerate(taps):
            dx = offset + (2*i-len(taps)+1)*TRACK//2
            xy = [cx+dx, y+sign*hy]
            tid = f"{uid}.{pin}.{i}"
            ir["terminals"][tid] = dict(unit=uid, endpoint=endpoint, net=dev["pins"][pin],
                                        layer="M1", xy=xy, window=square(xy, WIDTH),
                                        tap_um=tap, edge=sign, row_y=cy)


def place_group(ir, plan, models, group, block, members, rows, pitch):
    """Expand an ordered pattern into immutable row/column identities."""
    x, y, X, Y = block
    dx, dy = pitch
    need(dx >= 3000 and dx % (2*GRID) == 0 and dy >= 3000, f"{group}: slot pitch below synthetic minimum")
    need(rows and all(len(r) == len(rows[0]) for r in rows), "ragged pattern")
    need(0 < len(rows)*len(rows[0]) <= 128, "unsupported array size")
    xs = centered(x, X, len(rows[0]), dx)
    ys = centered(y, Y, len(rows), dy)
    for i, pattern in enumerate(rows):
        for j, code in enumerate(pattern):
            if code == ".":
                continue
            need(code in "AB"[:len(members)], "unsupported unit symbol")
            uid = f"{group}.{i}.{j}"
            add_unit(ir, plan, group, uid, members[ord(code)-65], xs[j], ys[i], i, models, min(4000, dx))


def place(plan, roles, models, candidate, footprints=None):
    if footprints is not None:
        import footprint_layout
        return footprint_layout.place(plan, roles, models, candidate, footprints)
    sch = plan["schematic"]
    blocks = {k:list(map(dbu, v)) for k,v in plan["blocks"].items()}
    frame = [0, 0, *map(dbu, plan["frame"])]
    need(set(blocks) == {"input", "load", "tail"}, "expected input, load, tail blocks")
    ir = dict(ir_version=1, scope="SYNTHETIC_OTA", top=sch["top"], candidate=candidate,
              source=deepcopy(sch), plan_sha256=digest(plan), models_sha256=digest(models),
              dbu_per_um=DBU, grid=GRID, origin=[0, 0], frame=frame, layers=deepcopy(LAYERS),
              blocks=blocks, instances={}, terminals={}, ports={}, segments=[], vias=[],
              channels={n:r["channel"] for n, r in plan["nets"].items()})
    for group in ("input", "load"):
        matches = [m for m in plan["match"].values() if set(m["members"]) == set(roles[group])]
        need(len(matches) == 1, f"{group}: expected one match group")
        m = matches[0]
        place_group(ir, plan, models, group, blocks[group], m["members"], m["rows"],
                    list(map(dbu, m["pitch_um"])))
    tail = roles["tail"]
    count = plan["devices"][tail]["units"]
    need(count <= 64, "too many tail units")
    place_group(ir, plan, models, "tail", blocks["tail"], [tail], ["A"*count], [4000, 3000])
    for unit in ir["instances"].values():
        need(plan["devices"][unit["device"]]["block"] == unit["group"], "wrong device block")
        need(unit["slot"][0] >= 2000 and unit["slot"][2] <= frame[2]-2000, "no side channel")
    return ir


def wire(ir, name, net, layer, a, b):
    need((a[0] == b[0]) != (a[1] == b[1]), f"zero or diagonal wire {name}")
    ir["segments"].append(dict(id=name, net=net, layer=layer, a=a, b=b,
                               width=ir.get("net_widths",{}).get(net,{}).get(layer,WIDTH)))


def via(ir, name, net, xy):
    v = dict(id=name, net=net, xy=xy, lower="M1", upper="M2", size=CUT)
    if "rules" in ir:
        rows,cols = ir["via_arrays"][net]
        v.update(size=ir["rules"]["vias"]["M1:M2"]["size"], rows=rows, cols=cols)
    ir["vias"].append(v)


def cut_centers(ir, via):
    rows,cols = via.get("rows",1),via.get("cols",1)
    if rows == cols == 1:
        yield via["xy"]
        return
    pitch = ir["rules"]["vias"][via["lower"]+":"+via["upper"]]["pitch"]
    x,y = via["xy"]
    for i in range(rows):
        for j in range(cols):
            yield [x+(2*j+1-cols)*pitch//2, y+(2*i+1-rows)*pitch//2]


def comb(ir, net, row, y, sites, spine):
    """Connect all same-net sites at one edge, then land once on a spine."""
    for key, t in sites:
        landing = [t["xy"][0], y]
        wire(ir, "drop."+key, net, "M1", t["xy"], landing)
        via(ir, "via."+key, net, landing)
    xs = [t["xy"][0] for _,t in sites]
    if spine is not None:
        xs.append(spine)
        via(ir, "link."+row, net, [spine,y])
    wire(ir, "rail."+row, net, "M2", [min(xs),y], [max(xs),y])


def order_tracks(order, sites, spine):
    """Enumerate <=24 assignments. Farther drops cross nearer horizontal rails."""
    xs = {n:[t["xy"][0] for _,t in sites[n]] for n in order}
    spans = {n:(min(xs[n]+[spine[n]]), max(xs[n]+[spine[n]])) for n in order}

    def cost(trial):
        cross = length = 0
        for i,n in enumerate(trial):
            lo,hi = spans[n]
            cross += sum(lo < x < hi for other in trial[i+1:] for x in xs[other])
            length += i * len(xs[n])
        return cross,length

    return min(permutations(order),key=cost)


def route(placement, roles, output_side="right", strategy="fixed"):
    """Build a provisional routing tree without a PDK, vias at explicit nodes only."""
    need(output_side in ("left", "right"), "unknown output side")
    need(strategy in ("fixed","few_crossings"), "bad track strategy")
    if placement["scope"] == "NATIVE_CANDIDATE":
        import footprint_layout
        return footprint_layout.route(placement, roles, output_side, strategy)
    ir = deepcopy(placement)
    ir["track_strategy"] = strategy
    width, height = ir["frame"][2:]
    # Fixed trunk order. Swap output and bias tracks together if requested.
    left = [roles["vdd"], roles["bias"], roles["inputs"][0], roles["ref"]]
    right = [roles["vss"], roles["output"], roles["inputs"][1], roles["common"]]
    if output_side == "left":
        left[1], right[1] = right[1], left[1]
    spine = {n:(i+1)*400 for i,n in enumerate(left)}
    spine.update({n:width-(i+1)*400 for i,n in enumerate(right)})
    by_row = defaultdict(lambda: defaultdict(list))
    for key,t in ir["terminals"].items():
        by_row[t["row_y"], t["edge"]][t["net"]].append((key,t))
    tracks = defaultdict(list)
    # Assign by electrical role so renaming a net cannot silently reshuffle tracks.
    for (cy, sign),nets in sorted(by_row.items()):
        order = [n for n in left+right if n in nets]
        need(len(order) == len(nets) <= (4 if sign > 0 else 2), "insufficient edge tracks")
        if strategy == "few_crossings":
            order = order_tracks(order,nets,spine)
        for i,n in enumerate(order):
            y = cy - TRACK + sign*(450+(i+1)*TRACK)
            tracks[n].append((y,nets[n]))
    need(tracks.keys() == spine.keys(), "incomplete net coverage")
    for idx,n in enumerate(left+right):
        x = spine[n]
        bands = tracks[n]
        ys = [v for v,_ in bands]
        if n in ir["source"]["ports"]:
            top = n in (roles["vdd"], roles["output"])
            point = [x, height-100 if top else 100]
            ir["ports"][n] = dict(net=n, layer="M1", xy=point, box=square(point,100),
                                  window=square(point,WIDTH), side="top" if top else "bottom")
            ys.append(point[1])
        connected = len(ys) > 1
        for j,(y,sites) in enumerate(bands):
            comb(ir, n, f"{idx}.{j}", y, sites, x if connected else None)
        if connected:
            wire(ir, f"spine.{idx}", n, "M1", [x,min(ys)], [x,max(ys)])
    return ir
