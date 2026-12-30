"""Two-metal row router for measured MOS access windows, in integer DBU."""
from collections import defaultdict
from copy import deepcopy

import footprints as fp
from layout_ir import digest, order_tracks, square, wire, via
from plan_source import BIG, need, scalar


def add_unit(ir, plan, group, uid, name, row, slot, orient, key, device, margin, extra, models):
    dev = plan["devices"][name]
    rules = ir["rules"]
    track, grid = ir["track"],ir["grid"]
    # Centre the transformed *bounds*, never the origin, in the free part of the row.
    a,b,c,d = fp.transform(device["bbox"],orient,[0,0])
    x,y,u,v = slot
    origin = [(x+u-a-c)//(2*grid)*grid, (y+v+margin[-1]-margin[1]-b-d)//(2*grid)*grid]
    def rect(r):
        return fp.transform(r,orient,origin)
    box, core = rect(device["bbox"]), rect(device["core_box"])
    ir["instances"][uid] = dict(device=name, group=group, row=row, slot=slot, box=box,
        core_box=core, model=dev["model"], polarity=models[dev["model"]], pins=deepcopy(dev["pins"]),
        orient=orient, allowed_orients=device["allowed_orients"], spec_key=key, origin_xy=origin,
        params=deepcopy(dev["params"]), resolved_params=deepcopy(device["resolved_params"]))
    ir["well_domains"][uid] = dict(body_net=dev["pins"]["B"], well_type=device["well_type"],
                                    well_box=rect(device["well_box"]) if device["well_box"] else None)
    for pin in "DGSB":
        endpoint = name+"."+pin
        entries = device["terminals"][pin]
        taps = plan["collect"].get(endpoint,{}).get("taps_um",[])
        if taps:
            need(abs(plan["collect"][endpoint]["finger_um"]-scalar(dev["params"]["w"])*1e6)<1e-9,
                 f"{endpoint}: finger width mismatch")
        need(len(entries) >= len(taps), f"{endpoint}: insufficient measured collector sites")
        for i,t in enumerate(entries):
            layer, net = t["layer"], dev["pins"][pin]
            access = rect(t["box"])
            point = [(access[k]+access[k+2])//(2*grid)*grid for k in (0,1)]
            sign = fp.edge(t,device["core_box"]) * fp.ORIENT[orient][1]
            ir["terminals"][f"{uid}.{pin}.{i}"] = dict(unit=uid, endpoint=endpoint, net=net,
                layer=layer, xy=point, window=square(point,rules["min_width"][layer]),
                access_box=access, planned_tap_um=taps[i] if i<len(taps) else None, edge=sign,
                row_y=box[3 if sign==1 else 1] + sign*extra*track)


def place(plan, roles, models, candidate, footprints):
    keys = fp.resolve(plan,footprints)
    widths, arrays, track = fp.routes(plan,footprints)
    unit = lambda value: fp.on_grid(value,footprints)
    for channel,spec in plan["channels"].items():
        need(unit(spec["pitch"]) >= track, f"{channel}: declared pitch below required track")
        count = sum(n["tracks"] for n in plan["nets"].values() if n["channel"]==channel)
        need(unit(spec["width"]) >= count*track, f"{channel}: insufficient channel width")
    blocks = {k:list(map(unit,v)) for k,v in plan["blocks"].items()}
    frame = [0,0,*map(unit,plan["frame"])]
    ir = dict(ir_version=1, scope="NATIVE_CANDIDATE", top=plan["schematic"]["top"], candidate=candidate,
        source=deepcopy(plan["schematic"]), plan_sha256=digest(plan), models_sha256=digest(models),
        origin=[0,0], frame=frame, blocks=blocks, instances={}, terminals={}, ports={}, segments=[],
        vias=[], well_domains={}, track=track, net_widths=widths, via_arrays=arrays,
        channels={n:r["channel"] for n,r in plan["nets"].items()},
        footprints_sha256=digest(footprints), probe_sha256=footprints["probe_sha256"])
    if "mapping_sha256" in footprints:
        ir["mapping_sha256"] = footprints["mapping_sha256"]
    for field in ("tech","rules","layers","grid","dbu_per_um"):
        ir[field] = deepcopy(footprints[field])
    ir["local_nets"] = []
    for net,spec in plan["nets"].items():
        local = spec.get("local_links",True)
        need(type(local) is bool, f"{net}: expected boolean local_links")
        if local and spec["class"] not in BIG and arrays[net] == [1,1]:
            ir["local_nets"].append(net)
    ir["local_nets"].sort()
    for group,m in fp.groups(plan):
        rows = m["rows"]
        dx,dy,margin,allowed,extra = fp.dimensions(plan,footprints,keys,track,m)
        if "pitch_um" in m:
            px,py = map(unit,m["pitch_um"])
            need(px >= dx and py >= dy, f"{group}: insufficient measured pitch")
            dx,dy = px,py
        x,y,X,Y = blocks[group]
        sx,sy = X-x-len(rows[0])*dx, Y-y-len(rows)*dy
        need(min(sx,sy) >= 0 and sx%(2*ir["grid"]) == sy%(2*ir["grid"]) == 0,
             f"{group}: cannot fit measured grid")
        need(0 < len(rows)*len(rows[0]) <= 128, "unsupported array size")
        for i,row in enumerate(rows):
            for j,code in enumerate(row):
                if code == ".":
                    continue
                name = m["members"]["AB".index(code)]
                key = keys[name]
                a,b = x+sx//2+j*dx, y+sy//2+i*dy
                orient = allowed[0]
                mirror = {"R0":"MY","MY":"R0","R180":"MX","MX":"R180"}[orient]
                if 2*j+1 > len(row) and mirror in allowed:
                    orient = mirror
                add_unit(ir,plan,group,f"{group}.{i}.{j}",name,i,[a,b,a+dx,b+dy],orient,
                         key,footprints["devices"][key],margin,extra,models)
    return ir


def _comb(ir, net, row, y, sites, spine, obstacles):
    """Short same-unit M1 links replace redundant cuts only on a free track."""
    pitch = ir["track"]
    groups = []
    ordered = sorted(sites,key=lambda item:item[1]["xy"][0])
    xmin,xmax = ordered[0][1]["xy"][0],ordered[-1][1]["xy"][0]
    if spine is not None:
        xmin,xmax = min(spine,xmin),max(spine,xmax)
    for key,t in ordered:
        start = t["xy"]
        x = start[0]
        if t["layer"] == "M2":
            transition = [x,t["row_y"]]
            wire(ir,"escape."+key,net,"M2",start,transition)
            via(ir,"transition."+key,net,transition)
            start = transition
        wire(ir,"drop."+key,net,"M1",start,[x,y])
        if groups and net in ir["local_nets"]:
            prev = groups[-1][-1][1]
            left = prev["xy"][0]
            # Replace an end of the M2 rail. Interior links would duplicate
            # the existing rail length and could add coupling for no gain.
            outer = groups[-1][0][1]["xy"][0] == xmin or x == xmax
            if (outer and prev["unit"] == t["unit"] and 0 < x-left <= 3*pitch and
                    not any(left-pitch < other < x+pitch for other in obstacles)):
                wire(ir,"local."+key,net,"M1",[left,y],[x,y])
                groups[-1].append((key,t))
                continue
        groups.append([(key,t)])
    need(spine is not None or len(sites)>1, "isolated internal terminal")
    if len(groups)==1 and spine is None:
        return
    xs = []
    for group in groups:
        key,t = group[-1] if group[0][1]["xy"][0] == xmin else group[0]
        x = t["xy"][0]
        xs.append(x)
        via(ir,"via."+key,net,[x,y])
    if spine is not None:
        xs.append(spine)
        via(ir,"link."+row,net,[spine,y])
    wire(ir,"rail."+row,net,"M2",[min(xs),y],[max(xs),y])


def route(placement, roles, output_side, strategy):
    ir = deepcopy(placement)
    ir["track_strategy"] = strategy
    pitch = ir["track"]
    width,height = ir["frame"][2:]
    if "mirror" in roles:
        left,right = [roles["ref"]],[roles["output"],roles["rail"]]
        top_ports = {roles["output"],roles["ref"]}
        if output_side == "left":
            left,right = right,left
    else:
        left = [roles["vdd"],roles["bias"],roles["inputs"][0],roles["ref"]]
        right = [roles["vss"],roles["output"],roles["inputs"][1],roles["common"]]
        top_ports = {roles["vdd"],roles["output"]}
        if output_side == "left":
            left[1],right[1] = right[1],left[1]
    spine = {n:(i+1)*pitch for i,n in enumerate(left)}
    spine.update({n:width-(i+1)*pitch for i,n in enumerate(right)})
    rows = defaultdict(lambda:defaultdict(list))
    for key,t in ir["terminals"].items():
        rows[t["row_y"],t["edge"]][t["net"]].append((key,t))
    bands = defaultdict(list)
    for (edge,sign),sites in sorted(rows.items()):
        order = [n for n in left+right if n in sites]
        need(len(order)==len(sites)<=6, "unsupported row tracks")
        if strategy=="few_crossings":
            order = order_tracks(order,sites,spine)
        for i,n in enumerate(order):
            others = [t["xy"][0] for k in order if n!=k for _,t in sites[k]]
            bands[n].append((edge+sign*(i+1)*pitch,sites[n],others))
    need(spine.keys()==bands.keys(), "incomplete net coverage")
    for idx,n in enumerate(left+right):
        ys = [y for y,_,_ in bands[n]]
        x = spine[n]
        if n in ir["source"]["ports"]:
            top = n in top_ports
            w = ir["net_widths"][n]["M1"]
            point = [x,height-w//2 if top else w//2]
            ir["ports"][n] = dict(net=n,layer="M1",xy=point,box=square(point,w),
                                   window=square(point,w),side="top" if top else "bottom")
            ys.append(point[1])
        for j,(y,sites,others) in enumerate(bands[n]):
            _comb(ir,n,f"{idx}.{j}",y,sites,x if len(ys)>1 else None,others)
        if len(ys)>1:
            wire(ir,f"spine.{idx}",n,"M1",[x,min(ys)],[x,max(ys)])
    return ir
