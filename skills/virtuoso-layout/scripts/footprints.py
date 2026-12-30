"""Versioned, measured one-unit PCell access geometry. All dimensions are DBU."""
from copy import deepcopy
from decimal import Decimal
from math import ceil

from layout_ir import digest
from plan_source import BIG, need, scalar, text

ORIENT = {"R0": (1, 1), "MY": (-1, 1), "MX": (1, -1), "R180": (-1, -1)}
METALS = ("M1", "M2")


def on_grid(value, fp):
    scaled = Decimal(str(value)) * fp["dbu_per_um"]
    need(scaled.is_finite() and abs(scaled) < 2**29 and scaled % fp["grid"] == 0,
         f"off-grid dimension {value} um")
    return int(scaled)


def transform(box, orient, origin):
    sx, sy = ORIENT[orient]
    a, b, c, d = box
    x, y = origin
    return [x+min(a*sx, c*sx), y+min(b*sy, d*sy), x+max(a*sx, c*sx), y+max(b*sy, d*sy)]


def signature(model, params):
    return (model, scalar(str(params["w"])), scalar(str(params["l"])))


def validate(fp):
    need(type(fp.get("schema_version")) is int and fp["schema_version"] == 1
         and text(fp.get("tech")), "expected footprints v1 with technology")
    need(fp.get("probe_sha256") == digest({k:v for k,v in fp.items() if k != "probe_sha256"}),
         "invalid probe_sha256")
    scale, grid = fp["dbu_per_um"], fp["grid"]
    need(type(scale) is type(grid) is int and 0 < grid <= scale <= 10**9
         and (10**12 * grid) % scale == 0, "invalid DBU or non-terminating grid")
    layers, rules = fp["layers"], fp["rules"]
    need(set(layers) == {"M1","M2","N","P","V12","PIN","LABEL"}
         and all(isinstance(p,list) and len(p) == 2 and
                 all(type(v) is int and 0 <= v < 65536 for v in p) for p in layers.values())
         and len(set(map(tuple,layers.values()))) == len(layers), "ambiguous preview layer map")

    def dim(value, name, step=grid, low=1):
        need(type(value) is int and low <= value < 2**29 and value % step == 0,
             f"{name} invalid or off grid")

    cut = rules["vias"]["M1:M2"]
    dim(cut["size"], "cut", 2*grid)
    dim(cut["pitch"], "cut pitch", 2*grid, cut["size"]+grid)
    for layer in METALS:
        dim(rules["min_width"][layer], "width", 2*grid)
        dim(rules["min_space"][layer], "space")
        dim(rules["via_enclosure"][layer], "enclosure", grid, 0)
    need(isinstance(fp["devices"],dict) and fp["devices"], "empty footprints")
    identities = set()
    for key, dev in fp["devices"].items():
        p = dev["resolved_params"]
        need(text(key) and text(dev["model"]) and set(p) == {"w","l","nf","m"}
             and all(isinstance(p[n],str) and p[n].isascii() for n in ("w","l"))
             and all(type(p[n]) is int and p[n] == 1 for n in ("nf","m")),
             f"{key}: expected one measured unit with m=nf=1")
        sig = signature(dev["model"], p)
        need(min(sig[1:]) > 0 and sig not in identities, f"{key}: duplicate or invalid spec")
        identities.add(sig)
        allowed = dev["allowed_orients"]
        need(isinstance(allowed,list) and allowed and set(allowed) <= ORIENT.keys()
             and len(allowed) == len(set(allowed)), f"{key}: invalid allowed_orients")
        bounds = dev["bbox"]
        def rectangle(b):
            need(isinstance(b,list) and len(b)==4 and
                 all(type(v) is int and abs(v) < 2**29 and v % grid == 0 for v in b) and
                 all(bounds[i] <= b[i] < b[i+2] <= bounds[i+2] for i in (0,1)),
                 f"{key}: invalid, off-grid or out-of-bounds box {b}")
        rectangle(bounds)
        rectangle(dev["core_box"])
        if dev["well_box"] is not None:
            rectangle(dev["well_box"])
        dim(rules["min_well_space"][dev["well_type"]], "well spacing", grid, 0)
        need(set(dev["terminals"]) == set("DGSB"), f"{key}: missing D/G/S/B")
        windows = {}
        for pin, entries in dev["terminals"].items():
            need(isinstance(entries,list) and entries, f"{key}: no access {pin}")
            for t in entries:
                layer, box = t["layer"], t["box"]
                rectangle(box)
                need(layer in METALS and min(box[i+2]-box[i] for i in (0,1))
                     >= rules["min_width"][layer], f"{key}: unusable {pin} window")
                token = layer,tuple(box)
                need(token not in windows, f"{key}: duplicate terminal access")
                for (other,rect),other_pin in windows.items():
                    if other == layer and other_pin != pin:
                        gap = max(max(box[i]-rect[i+2],rect[i]-box[i+2]) for i in (0,1))
                        need(gap >= rules["min_space"][layer], f"{key}: {pin}/{other_pin} access spacing")
                windows[token] = pin
    return fp


def resolve(plan, fp):
    validate(fp)
    catalog = {signature(d["model"],d["resolved_params"]):key for key,d in fp["devices"].items()}
    result = {}
    for name, dev in plan["devices"].items():
        need(not set(dev["params"]) - {"w","l","nf","m","mult"},
             f"{name}: unsupported device parameters")
        key = catalog.get(signature(dev["model"],dev["params"]))
        need(key is not None, f"{name}: missing measured footprint")
        result[name] = key
    return result


def routes(plan, fp):
    """Size both landing layers for each array before assigning channel pitch."""
    rules, g = fp["rules"], fp["grid"]
    cut = rules["vias"]["M1:M2"]
    widths, arrays = {}, {}
    for net, spec in plan["nets"].items():
        arr = spec.get("via_array", [1,1])
        need(isinstance(arr,list) and len(arr)==2 and
             all(type(n) is int and 1 <= n <= 64 for n in arr), f"{net}: via array")
        arrays[net] = arr
        span = cut["size"] + (max(arr)-1)*cut["pitch"]
        declared = spec.get("widths", {})
        need(isinstance(declared, dict) and set(declared) <= set(spec["layers"]) & set(METALS),
             f"{net}: widths outside assigned layers")
        widths[net] = {}
        for layer in METALS:
            minimum = max(rules["min_width"][layer],span + 2*rules["via_enclosure"][layer])
            w = declared.get(layer,minimum)
            need(type(w) is int and minimum <= w < 2**29 and w % (2*g) == 0,
                 f"{net}: illegal {layer} width or via enclosure")
            widths[net][layer] = w
    pitch = max(max(pair.values()) for pair in widths.values()) + max(rules["min_space"].values())
    return widths, arrays, pitch


def edge(entry, core):
    box = entry["box"]
    return 1 if box[1]+box[3] >= core[1]+core[3] else -1


def groups(plan):
    for m in plan["match"].values():
        block = plan["devices"][m["members"][0]]["block"]
        need(all(plan["devices"][n]["block"]==block for n in m["members"]),
             "matched devices in different blocks")
        yield block,m
    for name,dev in plan["devices"].items():
        if dev["block"] == "tail":
            yield "tail", dict(members=[name], rows=["A"*dev["units"]])


def dimensions(plan, fp, keys, track, match):
    """Reserve one band per distinct net, including the local access escape."""
    g = fp["grid"]
    members = match["members"]
    specs = [fp["devices"][keys[n]] for n in members]
    need(all(d == specs[0] for d in specs), "matched devices need identical measured units")
    d = specs[0]
    allowed = match.get("allowed_orients", d["allowed_orients"])
    need(isinstance(allowed,list) and set(allowed) <= ORIENT.keys(), "invalid match orientations")
    allowed = [v for v in allowed if v in d["allowed_orients"]]
    need(allowed, "no permitted orientation")
    nets = {1:set(), -1:set()}
    for pin, entries in d["terminals"].items():
        for t in entries:
            side = edge(t,d["core_box"]) * ORIENT[allowed[0]][1]
            nets[side].update(plan["devices"][n]["pins"][pin] for n in members)
    a,b,c,e = d["bbox"]
    up = lambda v: ((v+2*g-1)//(2*g))*(2*g)
    # A row owns its tracks. Reserve an extra transition for M2-only pins.
    extra = int(any(t["layer"]=="M2" for ts in d["terminals"].values() for t in ts))
    margin = {side:(len(side_nets)+extra)*track for side,side_nets in nets.items()}
    clearance = max(fp["rules"]["min_space"].values())
    if d["well_box"] is not None:
        clearance = max(clearance,fp["rules"]["min_well_space"][d["well_type"]])
    return (up(c-a+clearance),
            up(e-b+sum(margin.values())+track), margin, allowed, extra)


def mirror(reference, models):
    """Recognize a 1:1 three-port MOS mirror with an external return."""
    d = reference["devices"]
    need(len(d)==2 and len(reference["match"]) == 1 and all(u["kind"]=="M" for u in d.values()),
         "expected a matched two-MOS mirror")
    a,b = sorted(d, key=lambda k: d[k]["pins"]["D"] != d[k]["pins"]["G"])
    u,v = d[a]["pins"],d[b]["pins"]
    rail, ref, out = u["S"],u["G"],v["D"]
    pol = models.get(d[a]["model"])
    need(pol in ("n","p") and d[a]["model"] == d[b]["model"] and
         u["D"] == ref == v["G"] and u["B"] == v["B"] == v["S"] == rail and
         len({ref,out,rail}) == 3 and {ref,out,rail} == set(reference["schematic"]["ports"])
         and reference["nets"][rail]["class"] == ("ground" if pol=="n" else "power"),
         "invalid mirror wiring, ports or supply polarity")
    return dict(mirror=[a,b], rail=rail, ref=ref, output=out)


def mirror_plan(reference, roles):
    plan = deepcopy(reference)
    a,b = roles["mirror"]
    m = next(iter(plan["match"].values()))
    n = plan["devices"][a]["units"]
    need(n == plan["devices"][b]["units"] and 2 <= n <= 64 and not n%2,
         "mirror requires equal even unit counts (2..64) for matched rows")
    for u in plan["devices"].values():
        u["block"] = "mirror"
    row = "ABBA"*(n//4)+"AB"*((n%4)//2)
    m["rows"] = [row,row.translate(str.maketrans("AB","BA"))]
    for net,spec in plan["nets"].items():
        spec.update(layers=["M1","M2"], channel="local")
        if spec["class"] in BIG:
            spec.update({"return":"external:testbench","evidence":"Three-port cell. Verify return at parent."})
        if spec["class"] == "sensitive":
            for k,default in (("R_ohm_max",25),("C_fF_max",12)):
                if spec[k] is None:
                    spec[k] = default
    for item in plan["collect"].values():
        width = scalar(plan["devices"][item["device"]]["params"]["w"])*1e6
        limit = item["limit_um"] or 1.25
        need(width <= 1024*limit, "unsupported mirror tap count")
        count = ceil(width/(2*limit))
        item.update(finger_um=width,limit_um=limit,taps_um=[(i+.5)*width/count for i in range(count)])
    return plan


def fit(plan, roles, fp):
    """Freeze a fresh measured plan. Never resize a user-supplied plan."""
    keys = resolve(plan,fp)
    _,_,track = routes(plan,fp)
    scale,g = fp["dbu_per_um"],fp["grid"]
    um = lambda x: x/scale
    sizes = {}
    for block,m in groups(plan):
        dx,dy,*_ = dimensions(plan,fp,keys,track,m)
        m["pitch_um"] = [um(dx),um(dy)]
        sizes[block] = (len(m["rows"][0])*dx, len(m["rows"])*dy)
    order = ["mirror"] if "mirror" in roles else ["tail","input","load"]
    if "tail" in roles and plan["devices"][roles["tail"]]["pins"]["S"] != roles["vss"]:
        order.reverse()
    h = sum(dy for _,dy in sizes.values())
    w = max(dx for dx,_ in sizes.values()) + 2*(len(plan["nets"])//2+2)*track
    aspect = plan["limits"]["aspect"]
    up = lambda x: ceil(x/(2*g))*2*g
    pad = min(up(track), max(2*g, int(h*.03/(2*g))*2*g))
    height = max(up(h+2*pad), up(w/aspect))
    width = max(up(w),up(height/aspect))
    def blocks(offset):
        y, result = 0, {}
        for index, group in enumerate(order):
            end = y + sizes[group][1]
            if index==0:
                end += height-h
            result[group] = [0,um(y),um(width),um(end-offset if index==0 else end)]
            y = end
        return result
    plan["frame"] = [um(width),um(height)]
    plan["blocks"] = blocks(0)
    plan["alternatives"] = [dict(name="measured",chosen=True),
        dict(name="offset",chosen=False,blocks=blocks(2*pad),
             rejected_because="Less clearance at the lower frame boundary")]
    plan["channels"] = {}
    for spec in plan["nets"].values():
        ch = plan["channels"].setdefault(spec["channel"],dict(width=0,pitch=um(track)))
        ch["width"] = float(Decimal(str(ch["width"])) + spec["tracks"]*Decimal(str(ch["pitch"])))
    return plan
