"""Screen measured MOS diffusion strips, differential drain paths and tied dummy loading.

Inputs describe one operating condition. Outputs never authorize signoff.
"""
import argparse
from collections import Counter, defaultdict
import json
from math import isclose
from pathlib import Path
import re
import sys

import diffusion_share
from layout_ir import digest, metal
from plan_source import loads, need, num, text


RATINGS = ("contact_uA", "via_uA", "m1_uA_per_um", "parallel_factor")
DRAIN_LIMITS = ("max_length_um", "max_delta_um", "max_r_ohm", "max_delta_r_ohm")
NET_LIMITS = ("max_dummy_ff", "max_total_ff", "max_metal_r_ohm", "max_coupling_ff")
DUMMY_CAPS = ("dummy_intrinsic_ff", "dummy_junction_ff", "dummy_route_ff")


def _frozen(ir, plan, rows):
    if rows is None:
        rows = ir["diffusion_rows"]
    if "diffusion_rows" in ir:
        need(digest(rows) == digest(ir["diffusion_rows"]), "STALE_ROWS")
    screen = diffusion_share.check(rows, ir, plan)
    need(screen["status"] == "PASS", f"ROW_SCREEN {screen['issues']}")
    ids = {u["id"] for row in rows["rows"] for u in row["units"]+row.get("dummies",[])
           if u.get("kind") != "geometry"}
    need(ids == set(ir["instances"]), "ROW_COVERAGE")
    need(set(plan["devices"]) == {u["device"] for u in ir["instances"].values() if not u.get("dummy")},
         "PLAN_COVERAGE")
    return rows


def _inventory(rows):
    """Split the physical union at actual gate edges, retaining both contributors at a seam."""
    strips, pairs = [], []
    for row in rows["rows"]:
        ends = {d["side"]:diffusion_share.dummy_unit(d) for d in row.get("dummies",[]) if d["kind"]=="mos"}
        units = [ends["left"],*row["units"],ends["right"]] if ends else row["units"]
        line = []
        for unit in units:
            x,y,X,Y = unit["od"]
            gates, length = unit["gates"],unit["length"]
            left = unit["left"]["pin"]
            right = "D" if left == "S" else "S"
            for j in range(len(gates)+1):
                pin = left if j%2 == 0 else right
                net = unit["pins"][pin]
                lo = 2*x if j == 0 else 2*gates[j-1]+length
                hi = 2*X if j == len(gates) else 2*gates[j]-length
                edge = "left" if j == 0 else "right" if j == len(gates) else None
                if j == 0 and line and lo <= line[-1]["hi"]:
                    strip = line[-1]
                    need(strip["net"] == net, "STRIP_SHORT")
                    strip["hi"] = hi
                else:
                    strip = dict(id=f"{row['id']}/{len(line)}",net=net,lo=lo,hi=hi,y=y,Y=Y,
                                 contacts=set(),members=[],edge=False)
                    line.append(strip)
                if edge:
                    strip["edge"] = True
                    strip["contacts"].update(map(tuple,unit[edge]["contacts"]))
                fingers = [f for f in (j-1,j) if 0 <= f < len(gates)]
                strip["members"].append(dict(uid=unit["id"],pin=pin,fingers=fingers))
        for strip in line:
            # The frozen row screen has already proved the two physical edges,
            # exact endpoint inventory and native exception for this net.
            strip["diffusion_only"] = any(c["net"]==strip["net"] for c in row.get("contactless_ds",[]))
        strips.extend(line)
        for first,second in row["match"]:
            def drain_keys(dev):
                keys = []
                for unit in row["units"]:
                    if unit["device"] == dev:
                        uid = unit["id"]
                        sites = [s for s in line if any(m["uid"]==uid and m["pin"]=="D" for m in s["members"])]
                        keys.extend((uid,j,s["id"]) for j,s in enumerate(sites))
                return keys
            a,b = drain_keys(first),drain_keys(second)
            need(len(a)==len(b) and a, "DRAIN_INVENTORY")
            pairs.append((row["id"],[first,second],list(zip(a,reversed(b)))))
    return strips,pairs


def _nets(ir):
    return sorted({n for u in ir["instances"].values() for n in u["pins"].values()})


def template(ir, plan, rows=None):
    """Produce a blank measurement form. Never populate measurements from planned shapes."""
    rows = _frozen(ir,plan,rows)
    _,pairs = _inventory(rows)
    net_names = _nets(ir)
    drains = defaultdict(list)
    for _,_,group in pairs:
        for pair in group:
            for uid,index,_ in pair:
                while len(drains[uid])<=index:
                    drains[uid].append(dict(length_um=None,r_ohm=None))
    return dict(version=1,ir_sha256=digest(ir),plan_sha256=digest(plan),rows_sha256=digest(rows),
                oa_sha256=None,pex_sha256=None,condition=None,contacts=None,vias=None,
                finger_peak_uA={uid:[None]*u["resolved_params"]["nf"] for uid,u in ir["instances"].items()},
                ratings=dict.fromkeys(RATINGS),drains=dict(drains),
                nets={n:dict(metal_r_ohm=None,ground_ff=None,
                             coupling_ff={k:None for k in net_names if k!=n},**dict.fromkeys(DUMMY_CAPS))
                      for n in net_names},
                budgets=dict(nets={n:dict.fromkeys(NET_LIMITS) for n in net_names},**dict.fromkeys(DRAIN_LIMITS)))


def _points(items, vias=False):
    need(isinstance(items,list),"INVALID_CUT_SET")
    points = set()
    locations = set()
    for item in items:
        need(isinstance(item,list) and len(item)==(3 if vias else 2) and
             all(type(v) is int for v in item[-2:]) and (not vias or text(item[0])), "INVALID_CUT")
        key = tuple(item)
        need(key[-2:] not in locations, "DUPLICATE_CUT")
        locations.add(key[-2:])
        points.add(key)
    return points


def _expected_vias(ir):
    points = set()
    for via in ir["vias"]:
        if (via["lower"],via["upper"]) != ("M1","M2"):
            continue
        nr,nc = via.get("rows",1),via.get("cols",1)
        need(all(type(n) is int and n>0 for n in (nr,nc)), "VIA_ARRAY")
        step = 0 if nr==nc==1 else ir["rules"]["vias"]["M1:M2"]["pitch"]
        x,y = via["xy"]
        for r in range(nr):
            for c in range(nc):
                a,b = (2*c+1-nc)*step,(2*r+1-nr)*step
                need(a%2==b%2==0, "VIA_GRID")
                entry = (via["net"],x+a//2,y+b//2)
                need(entry not in points,"DUPLICATE_VIA")
                points.add(entry)
    return points


def _native_m1(items,ir,strips,strip_cuts):
    """Accept only measured M1 rectangles anchored to a named S/D and an actual CONT."""
    need(isinstance(items,list),"NATIVE_M1_LIST")
    boxes = set()
    for item in items:
        uid,net = item["unit"],item["net"]
        unit = ir["instances"][uid]
        dev,_,pin = item["endpoint"].rpartition(".")
        need(item["layer"]=="M1" and dev==unit["device"] and pin in ("S","D")
             and unit["pins"][pin]==net, f"NATIVE_M1_BINDING {uid}")
        x,y,X,Y = diffusion_share.rectangle(item["box"],"native_m1")
        a,b,A,B = unit["box"]
        need(a<=x<X<=A and b<=y<Y<=B, f"NATIVE_M1_BOUNDS {uid}")
        hits = [s for s in strips if any(x<cx<X and y<cy<Y for cx,cy in strip_cuts[s["id"]])]
        need(hits and all(s["net"]==net for s in hits)
             and any(m["uid"]==uid and m["pin"]==pin for s in hits for m in s["members"]),
             f"NATIVE_M1_CONTACT {uid}")
        boxes.add((net,(x,y,X,Y)))
    return sorted(boxes)


def _m1_components(ir, vias, native=()):
    """Partition actual M1 rectangles. A VIA12 cut belongs to at most one component."""
    paths = defaultdict(list)
    for net,box in native:
        paths[net].append(box)
    for s in ir["segments"]:
        if s["layer"]=="M1":
            need(type(s["width"]) is int and s["width"]>0 and
                 diffusion_share.ints(s["a"],2) and diffusion_share.ints(s["b"],2)
                 and (s["a"][0]==s["b"][0] or s["a"][1]==s["b"][1]), "INVALID_M1")
            paths[s["net"]].append(metal(s))
    groups = defaultdict(list)
    for net,boxes in paths.items():
        parent = list(range(len(boxes)))
        widths = [min(X-x,Y-y) for x,y,X,Y in boxes]
        def root(i):
            while parent[i]!=i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i,(x,y,X,Y) in enumerate(boxes):
            for j,(a,b,A,B) in enumerate(boxes[:i]):
                dx,dy = min(X,A)-max(x,a),min(Y,B)-max(y,b)
                if min(dx,dy)>0:
                    parent[root(i)] = root(j)
                    widths[i] = min(widths[i],max(dx,dy))
        parts = {}
        for i,box in enumerate(boxes):
            group = parts.setdefault(root(i),dict(boxes=[],width=widths[i],via=set(),members=[]))
            group["boxes"].append(box)
            group["width"] = min(group["width"],widths[i])
        groups[net] = list(parts.values())
    rules = ir.get("rules",{})
    radius2 = (rules.get("vias",{}).get("M1:M2",{}).get("size",0)
               +2*rules.get("via_enclosure",{}).get("M1",0))
    for n,x,y in vias:
        for group in groups[n]:
            if _covers(group,x,y,radius2):
                group["via"].add((x,y))
                break
    return groups


def _covers(group,x,y,diameter=0):
    return any(2*min(x-a,y-b,A-x,B-y)>=max(1,diameter) for a,b,A,B in group["boxes"])


def _local_m1(ir,plan,net,group,groups,records):
    """A missing escape is acceptable only when the complete net closes on this M1 island."""
    if (len(groups[net])!=1 or any(s["net"]==net and s["layer"]!="M1" for s in ir["segments"])
            or any(v["net"]==net for v in ir["vias"])
            or set(group["members"])!={s["id"] for s in records if s["net"]==net}):
        return False
    if "ports" not in ir or "ports" not in plan.get("schematic",{}):
        return False
    ports = [p for p in ir["ports"].values() if p["net"]==net]
    if bool(ports)!=(net in plan["schematic"]["ports"]):
        return False
    sites = [t for t in ir.get("terminals",{}).values() if t["net"]==net]
    if not all(p.get("layer")=="M1" and diffusion_share.ints(p.get("xy"),2)
               and _covers(group,*p["xy"]) for p in ports+sites):
        return False
    pins = {(uid,pin) for uid,u in ir["instances"].items() for pin,n in u["pins"].items() if n==net}
    for uid,pin in pins:
        if pin in "GB" and not any(t.get("unit")==uid and
                t.get("endpoint")==ir["instances"][uid]["device"]+"."+pin for t in sites):
            return False
    return len(pins)+len(ports)>=2


def _sum(items):
    values = list(items)
    return None if not values or None in values else num(sum(values),"aggregate")


class Review:
    def __init__(self):
        self.issues, self.unknown = [], []
        self.result = dict(scope="SHARED_MOS_ELECTRICAL_SCREEN",release="HOLD",signoff=False,
                           issues=self.issues,unknown=self.unknown,stripes=[],via_groups=[],pairs=[],nets={})

    def value(self, value, key, positive=False):
        if value is None:
            self.unknown.append(key)
            return None
        need(num(value,key)>0 if positive else num(value,key)>=0, f"INVALID {key}")
        return value

    def limit(self, label, value, budget):
        if value is not None and budget is not None and value>budget:
            self.issues.append(f"{label} {value:.8g} > {budget:.8g}")

    def stripes(self, data, ir, strips, plan):
        ratings = {k:self.value(data.get("ratings",{}).get(k),f"ratings/{k}",True) for k in RATINGS
                   if k!="via_uA" or ir["vias"] or data.get("vias") is None}
        factor = ratings["parallel_factor"]
        need(factor is None or factor<=1, "INVALID parallel_factor")
        peaks = data.get("finger_peak_uA",{})
        need(not set(peaks)-ir["instances"].keys(), "CURRENT_INVENTORY")
        currents = {}
        for uid,unit in ir["instances"].items():
            nf = unit["resolved_params"]["nf"]
            values = peaks.get(uid,[None]*nf)
            need(isinstance(values,list) and len(values)==nf, f"FINGER_COUNT {uid}")
            currents[uid] = [self.value(v,f"current/{uid}/{i}") for i,v in enumerate(values)]
        if data.get("contacts") is None:
            self.unknown.append("CONTACT_READBACK")
        if data.get("vias") is None:
            self.unknown.append("VIA_READBACK")
        contacts = _points(data.get("contacts") or [])
        vias = _points(data.get("vias") or [],True)
        if data.get("vias") is not None:
            need(vias==_expected_vias(ir),"VIA_READBACK_CHANGED")
        strip_cuts = {s["id"]:{(x,y) for x,y in contacts if s["lo"]<2*x<s["hi"] and s["y"]<y<s["Y"]}
                      for s in strips}
        native = []
        if data.get("native_m1") is not None:
            if "UNVERIFIED_OA" in self.unknown or data.get("contacts") is None:
                self.unknown.append("UNVERIFIED_NATIVE_M1")
            else:
                native = _native_m1(data["native_m1"],ir,strips,strip_cuts)
        self.result["native_m1_count"] = len(native)
        groups = _m1_components(ir,vias,native)
        mos_nets = {strip["net"] for strip in strips}
        landed = {(net,x,y) for net,parts in groups.items() for g in parts for x,y in g["via"]}
        for net,x,y in sorted(vias-landed):
            if net in mos_nets:
                self.unknown.append(f"UNCONFIRMED_M1_LANDING {net} {x} {y}")
        def capacity(n, rating):
            return num(n*factor*rating,"cut capacity") if n and factor and rating else None
        covered = set()
        records = {}
        for strip in strips:
            tag = strip["id"]
            cuts = strip_cuts[tag]
            od = strip["diffusion_only"]
            if data.get("contacts") is not None:
                need((not cuts if od else cuts and (not strip["edge"] or cuts==strip["contacts"])),
                     f"CONTACT_READBACK_CHANGED {tag}")
                need(not covered.intersection(cuts),f"CONTACT_REUSED {tag}")
                covered.update(cuts)
            members = strip["members"]
            values = [currents[m["uid"]][i] for m in members for i in m["fingers"]]
            demand = max(values) if od and None not in values else _sum(values)
            contact = capacity(len(cuts),ratings["contact_uA"])
            self.limit(tag+"/contact",demand,contact)
            records[tag] = dict(id=tag,net=strip["net"],members=members,
                finger_contributions=len(values),contacts_per_finger=len(cuts)/len(values) if cuts else None,
                contacts=len(cuts) if data.get("contacts") is not None else None,
                connection="diffusion_only" if od else "unknown",via_count=None,direct_vias=[],
                via_group=None,vias_per_finger=None,neck_um=None,peak_uA=demand,
                limits_uA=dict(contact=contact,via=None,m1=None),capacity_uA=None,utilization=None)
            if od:
                self.unknown.append("VERIFY_OD_CURRENT_AND_RESISTANCE "+tag)
                continue
            touching = [g for g in groups[strip["net"]] if any(_covers(g,*p) for p in cuts)]
            if len(touching)==1 and all(_covers(touching[0],*p) for p in cuts):
                touching[0]["members"].append(tag)
            else:
                self.unknown.append("NONLOCAL_OR_SHARED_ESCAPE "+tag)
                for g in touching:
                    g["partial"] = True
        self.result["stripes"] = list(records.values())
        self.result["unique_strip_contacts"] = len(covered) if data.get("contacts") is not None else None
        for net in sorted(groups):
            for group in groups[net]:
                tags = group["members"]
                if not tags:
                    continue
                points = [list(p) for p in sorted(group["via"])]
                if (group.get("partial") or data.get("vias") is None or
                    (not points and not _local_m1(ir,plan,net,group,groups,strips))):
                    self.unknown.extend("NONLOCAL_OR_SHARED_ESCAPE "+tag for tag in tags)
                    continue
                connection = "m1_to_m2" if points else "local_m1"
                key = tags[0] if len(tags)==1 else "group/"+tags[0]
                width = group["width"]/ir["dbu_per_um"]
                demand = _sum(records[t]["peak_uA"] for t in tags)
                limits = dict(m1=num(width*ratings["m1_uA_per_um"],"metal capacity")
                              if ratings["m1_uA_per_um"] else None)
                if points:
                    limits["via"] = capacity(len(points),ratings["via_uA"])
                allowed = min(limits.values()) if None not in limits.values() else None
                for name,limit in limits.items():
                    self.limit(key+"/"+name,demand,limit)
                self.result["via_groups"].append(dict(id=key,net=net,connection=connection,stripes=tags,
                    vias=points,via_count=len(points),neck_um=width,peak_uA=demand,limits_uA=limits,
                    capacity_uA=allowed,
                    utilization=num(demand/allowed,"utilization") if allowed and demand is not None else None))
                for tag in tags:
                    rec = records[tag]
                    rec.update(connection=connection,via_group=key)
                    if len(tags)==1:
                        contact = rec["limits_uA"]["contact"]
                        cap = min(contact,allowed) if None not in (contact,allowed) else None
                        rec["limits_uA"].update(limits)
                        rec.update(via_count=len(points),direct_vias=points,neck_um=width,
                                   vias_per_finger=len(points)/rec["finger_contributions"],
                                   capacity_uA=cap,
                                   utilization=num(demand/cap,"utilization") if cap and demand is not None else None)

    def drains(self,data,pairs):
        records = data.get("drains",{})
        limits = {k:self.value(data.get("budgets",{}).get(k),"budgets/"+k) for k in DRAIN_LIMITS}
        expected = Counter()
        for name,devices,group in pairs:
            items = []
            for ab in group:
                matched = []
                for uid,j,strip in ab:
                    expected[uid] = max(expected[uid],j+1)
                    sites = records.get(uid,[])
                    need(isinstance(sites,list),f"DRAIN_SITES {uid}")
                    site = sites[j] if j<len(sites) else {}
                    key = f"drain/{uid}/{j}"
                    path = self.value(site.get("length_um"),key+"/length_um")
                    r = self.value(site.get("r_ohm"),key+"/r_ohm")
                    self.limit(key+"/length_um",path,limits["max_length_um"])
                    self.limit(key+"/r_ohm",r,limits["max_r_ohm"])
                    matched.append(dict(uid=uid,index=j,stripe=strip,length_um=path,r_ohm=r))
                def delta(field):
                    a,b = [s[field] for s in matched]
                    return abs(a-b) if None not in (a,b) else None
                du,dr = delta("length_um"),delta("r_ohm")
                label = "/".join([name]+[s["uid"] for s in matched])
                self.limit(label+"/delta_um",du,limits["max_delta_um"])
                self.limit(label+"/delta_r_ohm",dr,limits["max_delta_r_ohm"])
                items.append(dict(sides=matched,delta_um=du,delta_r_ohm=dr))
            self.result["pairs"].append(dict(row=name,devices=devices,paths=items,
                max_abs_delta_um=max((s["delta_um"] for s in items),default=None)
                    if all(s["delta_um"] is not None for s in items) else None,
                max_abs_delta_r_ohm=max((s["delta_r_ohm"] for s in items),default=None)
                    if all(s["delta_r_ohm"] is not None for s in items) else None,
                sum_abs_delta_um=_sum(s["delta_um"] for s in items),
                sum_abs_delta_r_ohm=_sum(s["delta_r_ohm"] for s in items)))
        need(all(uid in expected and len(sites)<=expected[uid] for uid,sites in records.items()),
             "EXTRA_DRAIN_SITES")
        if not pairs:
            self.unknown.append("NO_DRAIN_PAIRS")

    def nets(self,data,ir):
        names = _nets(ir)
        records = data.get("nets",{})
        limits = data.get("budgets",{}).get("nets",{})
        need(not (set(records)|set(limits))-set(names),"UNKNOWN_NET")
        dummies = {uid:u["pins"] for uid,u in ir["instances"].items() if u.get("dummy")}
        for n in names:
            record = records.get(n,{})
            def read(k):
                return self.value(record.get(k),n+"/"+k)
            def cap(k):
                return self.value(limits.get(n,{}).get(k),"budgets/"+n+"/"+k)
            r,ground = read("metal_r_ohm"),read("ground_ff")
            coupling = record.get("coupling_ff",{})
            need(isinstance(coupling,dict) and n not in coupling,f"INVALID_NEIGHBOR {n}")
            edges = {}
            for k in sorted((set(names)-{n})|set(coupling)):
                need(text(k), "INVALID_NEIGHBOR_NAME")
                key = f"{n}/coupling_ff/{k}"
                v = self.value(coupling.get(k),key)
                if k in names:
                    back = records.get(k,{}).get("coupling_ff",{}).get(n)
                    if back is not None and v is not None:
                        need(isclose(num(back,k),v,rel_tol=1e-8,abs_tol=1e-12),f"COUPLING_ASYMMETRY {n}/{k}")
                    elif back is None:
                        self.unknown.append(f"{k}/coupling_ff/{n}")
                        v = None
                edges[k] = v
            # Total ground and coupling are for the network as extracted. Added
            # dummy terms are independently attributed and must not be added again.
            total = _sum([ground,*edges.values()])
            dummy = {k:read(k) for k in DUMMY_CAPS}
            extra = _sum(dummy.values())
            self.limit(n+"/metal_r_ohm",r,cap("max_metal_r_ohm"))
            self.limit(n+"/total_ff",total,cap("max_total_ff"))
            self.limit(n+"/dummy_ff",extra,cap("max_dummy_ff"))
            pair_limit = cap("max_coupling_ff")
            for other,value in edges.items():
                self.limit(n+"/coupling_ff/"+other,value,pair_limit)
            self.result["nets"][n] = dict(metal_r_ohm=r,ground_ff=ground,coupling_ff=edges,total_ff=total,
                dummy_devices=sorted(uid for uid,pins in dummies.items() if n in pins.values()),
                dummy_ff=extra,**dummy)

    def finish(self):
        self.result["unknown"] = sorted(set(self.unknown))
        self.result["status"] = "FAIL" if self.issues else "UNKNOWN" if self.unknown else "PASS"
        return self.result


def check(data, ir, plan, rows=None, *, oa=None, pex=None):
    """Verify frozen inputs before applying measurements. Missing evidence is never zero."""
    review = Review()
    try:
        need(type(data["version"]) is int and data["version"]==1,"VERSION")
        rows = _frozen(ir,plan,rows)
        for k,value in (("ir",ir),("rows",rows),("plan",plan)):
            key = k+"_sha256"
            need(data[key]==digest(value),"STALE_"+k.upper())
            review.result[key] = data[key]
        for name,blob in (("oa",oa),("pex",pex)):
            key = name+"_sha256"
            claimed = data.get(key)
            if claimed is not None:
                need(isinstance(claimed,str) and re.fullmatch(r"[0-9a-f]{64}",claimed),"INVALID_"+key)
            if claimed is None or not blob:
                review.unknown.append("UNVERIFIED_"+name.upper())
            else:
                need(isinstance(blob,bytes) and claimed==digest(blob),"STALE_"+name.upper())
            review.result[key] = claimed
        if not text(data.get("condition")):
            review.unknown.append("OPERATING_CONDITION")
        review.result["condition"] = data.get("condition")
        review.result["input_sha256"] = digest(data)
        strips,pairs = _inventory(rows)
        review.result["sections"] = {}
        unbound = bool(review.unknown)
        for label,fn,items in [("current",review.stripes,(ir,strips,plan)),
                               ("drain",review.drains,(pairs,)),("dummy",review.nets,(ir,))]:
            count = len(review.issues)
            start = len(review.unknown)
            fn(data,*items)
            status = ("FAIL" if len(review.issues)>count else
                      "UNKNOWN" if unbound or len(review.unknown)>start else "PASS")
            review.result["sections"][label] = status
    except (ValueError, TypeError, KeyError, ArithmeticError, IndexError, AttributeError) as exc:
        review.issues.append(f"INVALID {exc}")
    return review.finish()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("measurements",type=Path,nargs="?")
    for key in ("ir","plan","rows","oa","pex"):
        parser.add_argument("--"+key,type=Path,required=key in ("ir","plan"))
    parser.add_argument("--template",action="store_true",help="print a blank measurement form")
    args = parser.parse_args(argv)
    def read(p):
        return loads(p.read_bytes()) if p else None
    try:
        ir,plan,rows = read(args.ir),read(args.plan),read(args.rows)
        if args.template:
            need(not any((args.measurements,args.oa,args.pex)), "template takes frozen files only")
            result,code = template(ir,plan,rows),0
        else:
            need(args.measurements, "provide measurements or --template")
            result = check(read(args.measurements),ir,plan,rows,
                           oa=args.oa.read_bytes() if args.oa else None,
                           pex=args.pex.read_bytes() if args.pex else None)
            code = {"PASS":0,"FAIL":1,"UNKNOWN":3}[result["status"]]
        print(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
        return code
    except (ValueError,OSError,KeyError,TypeError,AttributeError,ArithmeticError,IndexError) as exc:
        print(str(exc),file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
