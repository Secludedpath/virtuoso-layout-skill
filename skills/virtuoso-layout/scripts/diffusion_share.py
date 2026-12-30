"""Screen horizontal MOS rows from measured diffusion edges and real cut centres."""
import argparse
from collections import Counter
from math import isclose
import json
from pathlib import Path
import re
import sys

from layout_ir import digest
from plan_source import loads, need, num, scalar, text


MODES = ("independent", "same_device", "cross_device")
SIDES = ("left", "right")
LDE = ("sa", "sb", "ad", "as", "pd", "ps", "nrd", "nrs")


def ints(items, count=None):
    return (isinstance(items, list) and items and (count is None or len(items) == count)
            and all(type(i) is int for i in items))


def rectangle(box, key):
    need(ints(box, 4) and box[0] < box[2] and box[1] < box[3], f"INVALID_RECT {key}")
    return box


def domain(u):
    return (u["polarity"], u["model"], u["well"], u["body"])


def check_pins(pins, body, key):
    need(isinstance(pins, dict) and set(pins) == set("DGSB") and all(map(text, pins.values()))
         and pins["B"] == body, f"TERMINAL_BINDING {key}")


def check_unit(u, pitch, ids, hold):
    uid = u["id"]
    need(text(uid) and uid not in ids, f"INSTANCE_ID {uid}")
    ids.add(uid)
    need(text(u["device"]) and u["polarity"] in ("n","p") and all(map(text, domain(u)))
         and u["orient"] in ("R0","MX","MY","R180"), f"INVALID_DEVICE {uid}")
    x,y,X,Y = rectangle(u["od"], uid)
    gates, length = u["gates"], u["length"]
    need(type(length) is int and 0 < length < pitch and ints(gates)
         and 2*x < 2*gates[0]-length and 2*gates[-1]+length < 2*X
         and all(b-a == pitch for a,b in zip(gates,gates[1:])), f"GATE_PITCH {uid}")
    if "pins" in u:
        check_pins(u["pins"], u["body"], uid)
    else:
        hold.add("MISSING_TERMINAL_BINDINGS")
    for side in SIDES:
        edge = u[side]
        pin, net, cuts = edge["pin"], edge["net"], edge["contacts"]
        need(pin in ("D","S") and text(net), f"INVALID_EDGE {uid}/{side}")
        if "pins" in u:
            need(u["pins"][pin] == net, f"EDGE_NET {uid}/{side}")
        need(isinstance(cuts,list) and all(ints(c,2) for c in cuts)
             and len(cuts) == len(set(map(tuple,cuts))), f"INVALID_CONTACTS {uid}/{side}")
        for cx,cy in cuts:
            outside = 2*cx < 2*gates[0]-length if side == "left" else 2*cx > 2*gates[-1]+length
            need(x <= cx <= X and y < cy < Y and outside, f"CONTACT_PLACEMENT {uid}/{side}")
    left, right = u["left"], u["right"]
    need((left["pin"] == right["pin"]) == (len(gates)%2 == 0), f"FINGER_PARITY {uid}")
    if left["pin"] == right["pin"]:
        need(left["net"] == right["net"], f"EDGE_NET {uid}")
    if "lde" in u:
        for field,value in u["lde"].items():
            need(num(value,field) >= 0, f"INVALID_LDE {uid}/{field}")
    if set(LDE) - u.get("lde",{}).keys():
        hold.add("LDE_INCOMPLETE")


def dummy_unit(d):
    """Use the same gate/edge checks for a tied dummy and a functional PCell."""
    return dict(d,device=d["id"],od=d["box"],body=d["pins"]["B"])


def check_dummies(row, units, hold):
    dummies = row.get("dummies",[])
    required = row.get("require_dummy",bool(row["match"]))
    need(type(required) is bool and isinstance(dummies,list), "DUMMY_POLICY")
    if not required and not dummies:
        if row["match"]:
            hold.add("NO_EDGE_DUMMIES")
        return []
    need(len(dummies) == 2 and {d["side"] for d in dummies} == set(SIDES), "DUMMY_PAIR")
    axis2 = units[0]["gates"][0]+units[-1]["gates"][-1]
    signatures = []
    active = []
    for d in sorted(dummies,key=lambda d:d["side"]):
        left = d["side"] == "left"
        x,y,X,Y = rectangle(d["box"], d["side"])
        u = units[0] if left else units[-1]
        xs = d["gates"]
        need(ints(xs) and xs == sorted(set(xs)) and x <= xs[0] <= xs[-1] <= X
             and (xs[-1] < u["gates"][0] if left else xs[0] > u["gates"][-1])
             and min(Y,u["od"][3]) > max(y,u["od"][1]), "DUMMY_POSITION")
        tie = d.get("tie")
        if d["kind"] == "geometry":
            need((tie is None or text(tie)) and "pins" not in d, "DUMMY_GEOMETRY")
            # Geometric fill has no source device. It must not create a new MOS.
            for v in units:
                a,b,A,B = v["od"]
                need(min(X,A) <= max(x,a) or min(Y,B) <= max(y,b), "DUMMY_CROSSES_OD")
            hold.add("VERIFY_DUMMY_MASK_AND_EXTRACTION")
        else:
            need(d["kind"] == "mos" and text(tie), "DUMMY_KIND_OR_TIE")
            need((d["polarity"],d["model"],d["well"]) == domain(u)[:3] and
                 d["length"] == u["length"] and [y,Y] == u["od"][1::2], "DUMMY_DOMAIN")
            check_pins(d["pins"], u["body"], d["side"])
            need(all(d["pins"][p] == tie for p in "DGS"), "DUMMY_TERMINATION")
            active.append(dummy_unit(d))
            hold.add("VERIFY_DUMMY_SOURCE_AND_LVS")
        if not left:
            x,X = axis2-X,axis2-x
            xs = [axis2-i for i in reversed(xs)]
        # In an abutted island only one PCell may own the contacts. Mirror the
        # physical outer OD boundary, not the arbitrary ownership split inside.
        signatures.append((d["kind"],x,y,X if d["kind"]=="geometry" else None,Y,xs,tie))
    need(signatures[0] == signatures[1], "DUMMY_ASYMMETRY")
    return active


def match_pair(pair, units, edges, states, hold):
    need(isinstance(pair,list) and len(pair)==2 and all(map(text,pair)) and pair[0]!=pair[1],
         "INVALID_MATCH")
    a,b = ([u for u in units if u["device"] == dev] for dev in pair)
    need(a and b and len(a)==len(b), "MATCH_INVENTORY")
    need(len({(domain(u),u["length"],u["od"][1],u["od"][3],len(u["gates"]),u["orient"])
              for u in a+b}) == 1, "MATCH_UNIT_OR_ORIENTATION")
    xs, ys = ([x for u in group for x in u["gates"]] for group in (a,b))
    need(sum(xs) == sum(ys), "MATCH_CENTROID")
    delta2 = sum(x*x for x in xs)-sum(y*y for y in ys)
    if delta2:
        hold.add("SECOND_MOMENT_DIFFERS")

    def signature(group):
        values = Counter()
        for u in group:
            for side in SIDES:
                key = u["id"],side
                x = u["gates"][0 if side=="left" else -1]
                coords = tuple(sorted((abs(cx-x),cy-u["od"][1]) for cx,cy in edges[key]))
                values[u[side]["pin"],states[key],coords] += 1
        return values

    need(signature(a) == signature(b), "MATCH_EDGE_OR_CONTACT")
    axis2 = min(xs+ys) + max(xs+ys)
    if xs == [axis2-y for y in reversed(ys)]:
        for first,second in zip(a,reversed(b)):
            for side,opp in (("left","right"),("right","left")):
                reflected = {(axis2-x,y) for x,y in edges[first["id"],side]}
                need(reflected == edges[second["id"],opp], "MATCH_EDGE_OR_CONTACT")
    else:
        hold.add("VERIFY_LOCAL_NEIGHBORHOODS")
    # Retain directed metrics even when a mirror exchanges the two OD ends.
    changed = []
    for metric in sorted(set().union(*(u.get("lde",{}) for u in a+b))):
        if any(metric not in u.get("lde",{}) for u in a+b):
            hold.add("LDE_INCOMPLETE")
        elif sorted(u["lde"][metric] for u in a) != sorted(u["lde"][metric] for u in b):
            changed.append(metric)
            hold.add("LDE_DIFFERENCE")
    return dict(devices=pair, fingers_each=len(xs), centroid_dbu=sum(xs)/len(xs),
                second_moment_delta_dbu2=delta2/len(xs), lde_differences=changed)


def pure_internal_ds(ir, plan, net, units):
    """Fail closed on incomplete net inventories. Geometry and the native seam still need check()."""
    try:
        if (not text(net) or net.endswith("!") or net=="0" or len(units)!=2 or len(set(units))!=2
                or ir["plan_sha256"] != digest(plan)):
            return False
        spec = plan["nets"][net]
        ports = plan["schematic"]["ports"]
        if (not isinstance(ports,list) or net in ports or net in ir["ports"]
                or net in ir.get("source",plan["schematic"])["ports"]
                or any(p["net"]==net for p in ir["ports"].values())
                or spec.get("class") in ("power","ground") or spec.get("external")
                or spec.get("port") or spec.get("branches")):
            return False

        def pins(devices):
            return sorted((key,pin) for key,item in devices.items()
                          for pin,n in item["pins"].items() if n==net)

        actual = pins(ir["instances"])
        if (len(actual)!=2 or {uid for uid,_ in actual}!=set(units)
                or {pin for _,pin in actual}!={"D","S"}):
            return False
        expected = {}
        for uid,pin in actual:
            unit = ir["instances"][uid]
            dev = unit["device"]
            source = plan["devices"][dev]
            params = unit["resolved_params"]
            native = source.get("params",{})
            if (unit.get("dummy",False) is not False or source.get("dummy",False) is not False
                    or source.get("kind","M")!="M" or set(unit["pins"])!=set("DGSB")
                    or source["pins"]!=unit["pins"] or source["model"]!=unit["model"]
                    or any(scalar(str(native.get(k,1)))!=1 for k in ("nf","m","mult"))
                    or any(type(k) is not int or k!=1 for k in (source["units"],params["m"],params["nf"]))):
                return False
            expected[uid] = dev,pin
        a,b = (ir["instances"][uid] for uid in units)
        if (a["device"]==b["device"] or a["model"]!=b["model"] or a["polarity"]!=b["polarity"]
                or a["pins"]["B"]!=b["pins"]["B"] or pins(plan["devices"])!=sorted(expected.values())):
            return False
        if "well_domains" in ir:
            wells = [ir["well_domains"][uid] for uid in units]
            if (len({(w["well_type"],w.get("domain")) for w in wells})!=1
                    or any(w["body_net"]!=a["pins"]["B"] for w in wells)):
                return False
        endpoints = {uid:dev+"."+pin for uid,(dev,pin) in expected.items()}
        if (sorted(spec["endpoints"])!=sorted(endpoints.values())
                or any(n!=net and set(s["endpoints"]).intersection(endpoints.values())
                       for n,s in plan["nets"].items())
                or any(ep in plan.get("collect",{}) for ep in endpoints.values())
                or any(t["net"]==net for t in plan.get("collect",{}).values())):
            return False
        for key in ("segments","vias"):
            if not isinstance(ir[key],list) or any(s["net"]==net for s in ir[key]):
                return False
        # Only optional native diffusion windows at those exact two pins can remain.
        sites = []
        for t in ir["terminals"].values():
            if t["net"]==net or t["endpoint"] in endpoints.values():
                if (t["net"]!=net or t["layer"] not in ("OD","DIFF")
                        or t["unit"] not in expected or t["endpoint"]!=endpoints[t["unit"]]):
                    return False
                sites.append(t["unit"])
        return not sites or sorted(sites)==sorted(units)
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
        return False


def check_row(row, ids, hold, ir=None, plan=None):
    mode, units, pitch = row["mode"],row["units"],row["pitch"]
    need(mode in MODES and isinstance(units,list) and units, "INVALID_MODE_OR_UNITS")
    need(type(pitch) is int and pitch > 0, "INVALID_PITCH")
    need(re.fullmatch(r"[a-f0-9]{64}",row["probe_sha256"]), "MISSING_PROBE")
    seam_pitch = row.get("seam_pitch",pitch)
    need(type(seam_pitch) is int and seam_pitch >= pitch, "INVALID_SEAM_PITCH")
    dummy_pitch = row.get("dummy_seam_pitch",pitch)
    need(type(dummy_pitch) is int and dummy_pitch in (pitch,seam_pitch), "INVALID_DUMMY_SEAM_PITCH")
    if seam_pitch != pitch:
        need(mode != "independent" and text(row.get("abutment")) and
             re.fullmatch(r"[a-f0-9]{64}",row.get("seam_probe_sha256","")),
             "MISSING_SEAM_PROBE")
    need(isinstance(row["match"],list), "INVALID_MATCH")
    edges, states, seams = {},{},[]
    exceptions, contactless = {},set()
    need(isinstance(row.get("contactless_ds",[]),list), "INVALID_CONTACTLESS_DS")
    for item in row.get("contactless_ds",[]):
        pair = item["units"]
        need(isinstance(pair,list) and len(pair)==2 and all(map(text,pair))
             and tuple(pair) not in exceptions, "INVALID_CONTACTLESS_PAIR")
        exceptions[tuple(pair)] = item
    dummies = check_dummies(row,units,hold)
    physical = [dummies[0], *units, dummies[-1]] if dummies else units
    for u in physical:
        check_unit(u,pitch,ids,hold)
        for side in SIDES:
            key = u["id"],side
            edges[key] = set(map(tuple,u[side]["contacts"]))
            states[key] = "isolated"
    states[physical[0]["id"],"left"] = states[physical[-1]["id"],"right"] = "outer"
    for a,b in zip(physical,physical[1:]):
        aid,bid = a["id"],b["id"]
        desc = f"{aid}/{bid}"
        need(a["od"][0]<b["od"][0] and a["od"][2]<b["od"][2]
             and a["od"][1::2]==b["od"][1::2], f"OD_ALIGNMENT {desc}")
        gap = b["od"][0]-a["od"][2]
        dummy = bool(dummies) and (a is physical[0] or b is physical[-1])
        seam = dict(units=[aid,bid],gap_dbu=gap,shared=gap<=0,dummy=dummy)
        seams.append(seam)
        if gap>0:
            continue
        cross = dummy or a["device"] != b["device"]
        need(mode!="independent" and (not cross or mode=="cross_device"), f"SHARE_POLICY {desc}")
        need(text(row.get("abutment")), f"UNPROBED_ABUTMENT {desc}")
        need(domain(a)==domain(b) and a["length"]==b["length"], f"DOMAIN_CONFLICT {desc}")
        left,right = a["right"],b["left"]
        need(left["net"]==right["net"], f"DIFFUSION_SHORT {desc}")
        if left["pin"] != right["pin"] and not dummy:
            need(row.get("allow_sd") is True, f"SD_COMPATIBILITY {desc}")
            hold.add("VERIFY_MIXED_SD_MODEL")
        last,first = a["gates"][-1],b["gates"][0]
        joint_pitch = dummy_pitch if dummy else seam_pitch
        need(first-last==joint_pitch and 2*a["od"][2]<2*first-b["length"]
             and 2*b["od"][0]>2*last+a["length"], f"ABUTMENT_PITCH_OR_GATE {desc}")
        keys = (aid,"right"),(bid,"left")
        merged = edges[keys[0]] | edges[keys[1]]
        if joint_pitch != pitch:
            need(len({x for x,_ in merged})==2, f"SEAM_CONTACT_COLUMNS {desc}")
        if (aid,bid) in exceptions:
            claim = exceptions.pop((aid,bid))
            need(not dummy and cross and not merged and left["pin"]!=right["pin"]
                 and all(len(u["gates"])==1 and "pins" in u for u in (a,b))
                 and claim["net"]==left["net"], f"CONTACTLESS_DS_GEOMETRY {desc}")
            need(claim.get("native_supported") is True and claim.get("sd_legal") is True
                 and claim.get("probe_sha256")==row["probe_sha256"], f"CONTACTLESS_DS_PROBE {desc}")
            need(pure_internal_ds(ir,plan,left["net"],[aid,bid]), f"CONTACTLESS_DS_ENDPOINTS {desc}")
            contactless.update(keys)
            seam["contactless_ds"] = True
            hold.update(("VERIFY_CONTACTLESS_OD_CONTINUITY_AND_LVS","VERIFY_OD_CURRENT_AND_RESISTANCE"))
        for key in keys:
            states[key] = "dummy" if dummy else ("cross_device" if cross else "same_device")
            edges[key] = merged
        seam.update(pin_pair=[left["pin"],right["pin"]],net=left["net"],cross_device=cross,
                    physical_contacts=len(merged))
    need(not exceptions, "UNUSED_CONTACTLESS_DS")
    for key,cuts in edges.items():
        need(cuts or key in contactless, "UNCONTACTED_EDGE "+"/".join(key))
    if dummies:
        left,right = dummies
        axis2 = left["gates"][0]+right["gates"][-1]
        for side,opposite in (("left","right"),("right","left")):
            reflected = {(axis2-x,y) for x,y in edges[left["id"],side]}
            need(reflected==edges[right["id"],opposite], "DUMMY_CONTACT_ASYMMETRY")
        need(seams[0]["shared"]==seams[-1]["shared"], "DUMMY_SHARED_ASYMMETRY")
    matched = [match_pair(pair,units,edges,states,hold) for pair in row["match"]]
    shared = [s for s in seams if s["shared"]]
    if seam_pitch != pitch:
        need(any(not s["dummy"] for s in shared), "NO_FUNCTIONAL_SEAM")
    if dummy_pitch != pitch:
        need(sum(s["dummy"] for s in shared)==2, "MISSING_DUMMY_SEAMS")
    if mode != "independent":
        need(shared and (mode!="cross_device" or any(s["cross_device"] for s in shared)),
             "NO_REQUESTED_SHARING")
    return dict(id=row["id"],mode=mode,seams=seams,shared=len(shared),units=len(units),
                pitch=pitch,seam_pitch=seam_pitch,dummy_seam_pitch=dummy_pitch,
                seam_probe_sha256=row.get("seam_probe_sha256"),
                functional_shared=sum(not s["dummy"] for s in shared),
                edge_contacts=len(set().union(*edges.values())),matched=matched,
                probe_sha256=row["probe_sha256"],dummy_count=len(row.get("dummies",[])))


def bind_rows(data, ir, plan):
    """Bind the checked subset of rows to their functional MOS instances and matching intent."""
    scale = ir["dbu_per_um"]
    need(type(scale) is int and scale>0, "IR_SCALE")
    actual = Counter()
    auxiliary = set()
    matched = set()
    for row in data["rows"]:
        matched.update(tuple(sorted(pair)) for pair in row["match"])
        dummies = [dummy_unit(d) for d in row.get("dummies",[]) if d["kind"]=="mos"]
        auxiliary.update(d["id"] for d in dummies)
        for u in row["units"]+dummies:
            uid, dev = u["id"], u["device"]
            v = ir["instances"][uid]
            params = v["resolved_params"]
            need(v.get("dummy",False) is (uid in auxiliary) and
                 all(u[k]==v[k] for k in ("orient","model","pins","polarity")) and
                 (uid in auxiliary or u["device"]==v["device"]),
                 f"IR_INSTANCE {uid}")
            x,y,X,Y = rectangle(v["box"],uid)
            a,b,A,B = u["od"]
            need(x<=a<A<=X and y<=b<B<=Y, f"IR_PLACEMENT {uid}")
            need(all(type(params[k]) is int and params[k]>0 for k in ("m","nf"))
                 and params["m"]*params["nf"]==len(u["gates"])
                 and isclose(scalar(str(params["l"]))*1e6*scale,u["length"],abs_tol=1e-7)
                 and isclose(scalar(str(params["w"]))*1e6*scale,B-b,abs_tol=1e-7),
                 f"IR_DIMENSIONS {uid}")
            if uid in auxiliary:
                need(text(v["device"]) and v["device"] not in (plan or {}).get("devices",{}),
                     f"DUMMY_ALIASES_SOURCE {uid}")
                continue
            if plan is not None:
                target = plan["devices"][dev]
                need(target["pins"] == v["pins"] and target["model"] == v["model"],
                     f"PLAN_DEVICE {dev}")
            actual[dev] += len(u["gates"])
    wanted = Counter()
    listed = {uid for uid,v in ir["instances"].items() if v.get("dummy") is True}
    need(listed==auxiliary and len({ir["instances"][u]["device"] for u in listed})==len(listed),
         "DUMMY_INVENTORY")
    for uid,v in ir["instances"].items():
        need(type(v.get("dummy",False)) is bool, "INVALID_DUMMY_MARK")
        if uid not in listed and v["device"] in actual:
            params = v["resolved_params"]
            wanted[v["device"]] += params["nf"]*params["m"]
    need(actual == wanted, "IR_INVENTORY")
    if plan is None:
        return
    need(ir["plan_sha256"]==digest(plan), "STALE_PLAN")
    need(all(plan["devices"][dev]["units"]==count for dev,count in actual.items()),
         "PLAN_INVENTORY")
    expected = {tuple(sorted(g["members"])) for g in plan["match"].values()
                if set(g["members"]).intersection(actual)}
    need(matched==expected, "PLAN_MATCH")
    for group in plan["match"].values():
        a,b = group["members"]
        if not {a,b}.intersection(actual):
            continue
        actual_rows = []
        for row in data["rows"]:
            selected = [u for u in row["units"] if u["device"] in (a,b)]
            if selected:
                actual_rows.append("".join(("A" if u["device"]==a else "B")*len(u["gates"])
                                           for u in selected))
        need(actual_rows == group["rows"], "PLAN_GATE_ORDER")


def check(data, ir=None, plan=None):
    """Screen the submitted row sample only. Never issue electrical or physical signoff."""
    issues, rows, unit_ids, row_ids = [],[],set(),set()
    hold = {"VERIFY_PDK_AND_READBACK","VERIFY_EM_AND_RETURN","VERIFY_PEX_AND_MISMATCH"}
    try:
        need(type(data["version"]) is int and data["version"]==1, "VERSION")
        need(isinstance(data["rows"],list) and data["rows"], "EMPTY_ROWS")
        if any(row.get("contactless_ds") for row in data["rows"]):
            need(ir is not None and plan is not None and digest(ir.get("diffusion_rows"))==digest(data),
                 "CONTACTLESS_DS_FROZEN_ROWS_REQUIRED")
        for row in data["rows"]:
            key = row["id"]
            need(text(key) and key not in row_ids,"ROW_ID")
            row_ids.add(key)
            try:
                rows.append(check_row(row,unit_ids,hold,ir,plan))
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
                issues.append(f"{key}: {exc}")
        if not issues:
            if ir is not None:
                bind_rows(data,ir,plan)
            else:
                need(plan is None, "IR_REQUIRED")
                hold.add("UNBOUND_ROW_SAMPLE")
            if plan is None:
                hold.add("VERIFY_SOURCE_INTENT")
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        issues.append(f"INVALID {exc}")
    return dict(scope="MOS_ROW_SCREEN",status="FAIL" if issues else "PASS",
                rows=rows,issues=issues,hold=sorted(hold),release="HOLD",signoff=False)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("rows",type=Path)
    p.add_argument("--probe",type=Path,help="verify the row digest against this probe file")
    p.add_argument("--seam-probe",type=Path,help="verify widened functional seam probe bytes")
    p.add_argument("--observed",type=Path,help="same schema from independent saved geometry")
    p.add_argument("--ir",type=Path,help="native IR with per-finger dimensions")
    p.add_argument("--plan",type=Path,help="frozen v1 plan referenced by that IR")
    args = p.parse_args(argv)
    try:
        data = loads(args.rows.read_bytes())
        ir = loads(args.ir.read_bytes()) if args.ir else None
        plan = loads(args.plan.read_bytes()) if args.plan else None
        report = check(data,ir,plan)
        if args.probe:
            expected = digest(args.probe.read_bytes())
            if any(r["probe_sha256"] != expected for r in report["rows"]):
                report["issues"].append("PROBE_DIGEST")
        if args.seam_probe:
            expected = digest(args.seam_probe.read_bytes())
            widened = [r for r in report["rows"] if r["seam_pitch"]!=r["pitch"]]
            if not widened or any(r["seam_probe_sha256"] != expected for r in widened):
                report["issues"].append("SEAM_PROBE_DIGEST")
        if args.observed:
            measured = loads(args.observed.read_bytes())
            report["issues"].extend("SAVED "+msg for msg in check(measured,ir,plan)["issues"])
            if digest(data)!=digest(measured):
                report["issues"].append("SAVED_ROWS_CHANGED")
        report["input_sha256"] = digest(data)
        report["status"] = "FAIL" if report["issues"] else "PASS"
        print(json.dumps(report,indent=2,ensure_ascii=False))
        return int(bool(report["issues"]))
    except (ValueError,OSError,TypeError) as exc:
        print(str(exc),file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
