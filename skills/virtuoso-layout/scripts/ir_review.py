"""Compare frozen geometry to measured records without running a generator."""
import json
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

from layout_ir import digest, metal
from plan_source import need, loads, scalar


def differences(expected, actual, path=""):
    """Precise field paths, including changed DBU types and extra objects."""
    if type(expected) is not type(actual):
        return ["TYPE "+path]
    if isinstance(expected, dict):
        issues = []
        for k in sorted(set(expected) | set(actual)):
            name = f"{path}/{k}"
            if k not in expected:
                issues.append("EXTRA "+name)
            elif k not in actual:
                issues.append("MISSING "+name)
            else:
                issues.extend(differences(expected[k], actual[k], name))
        return issues
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return [f"COUNT {path} {len(expected)} != {len(actual)}"]
        return [e for i,(a,b) in enumerate(zip(expected,actual))
                for e in differences(a,b,f"{path}/{i}")]
    return [] if expected == actual else [f"CHANGED {path} {expected!r} -> {actual!r}"]


def transformed_ports(ports, orient, origin):
    """Transform child-local boxes into the parent's coordinate system."""
    need(orient in {"R0","MX","MY","R180"}, "unsupported interface transform")
    need(len(origin) == 2 and all(type(x) is int for x in origin), "integer translation")
    sx,sy = (-1 if orient in ("MY","R180") else 1), (-1 if orient in ("MX","R180") else 1)
    def point(x,y):
        return [origin[0]+x*sx,origin[1]+y*sy]
    result = {}
    for name,port in ports.items():
        x,y,u,v = port["box"]
        a,b = point(x,y)
        c,d = point(u,v)
        result[name] = dict(net=port["net"], layer=port["layer"], xy=point(*port["xy"]),
                            box=[min(a,c),min(b,d),max(a,c),max(b,d)])
    return result


def measurement(ir):
    """Fields a separately collected normalized readback must supply, in DBU."""
    if ir.get("scope")=="NATIVE_CANDIDATE":
        return deepcopy(native_measurement(ir))
    result = {k:ir[k] for k in ("top","candidate","dbu_per_um","origin","layers","frame")}
    for key,fields in (
        ("instances", ("device","group","model","params","pins","box","orient")),
        ("terminals", ("unit","endpoint","net","layer","xy")),
        ("ports", ("net","layer","xy","box")),
    ):
        result[key] = {uid:{f:item[f] for f in fields} for uid,item in ir[key].items()}
    for key in ("segments","vias"):
        result[key] = {s["id"]:s for s in ir[key]}
    return result


def compare_observation(ir, record, archive, parent=None):
    """Check an external normalized export. A hash alone never attests its provenance."""
    need(record.get("kind") == "NORMALIZED_OA_V1", "need normalized readback, not the candidate IR")
    need(record.get("ir_sha256") == digest(ir), "stale readback candidate")
    need(archive and record.get("oa_sha256") == digest(archive), "stale or empty saved OA")
    if "mapping_sha256" in ir and record.get("mapping_sha256") != ir["mapping_sha256"]:
        return ["CHANGED mapping_sha256"]
    expected = measurement(ir)
    transform = parent
    if transform is not None:
        expected["parent_ports"] = transformed_ports(ir["ports"], transform["orient"],
                                                     transform["origin"])
    if ir.get("scope")=="NATIVE_CANDIDATE":
        try:
            return compare_native(expected,record["observed"])
        except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError) as exc:
            return [f"INVALID observed/{exc}"]
    return differences(expected,record["observed"],"observed")


def read_stage(directory, filename, expected):
    path = Path(directory) / filename
    if not path.is_file():
        return ["MISSING "+filename]
    try:
        actual = loads(path.read_bytes())
        if digest(actual) == digest(expected):
            return []
        return differences(expected,actual,filename)
    except (ValueError, TypeError) as exc:
        return [f"INVALID {filename} {exc}"]


def native_measurement(ir):
    """Only facts recoverable from the saved view, without plan-specific IDs."""
    out = {k:ir[k] for k in ("top","tech","dbu_per_um","grid")}
    for key,fields in (
        ("instances", ("model","origin_xy","orient","box","resolved_params","pins")),
        ("ports", ("net","layer","xy","box")),
    ):
        out[key] = {uid:{f:item[f] for f in fields} for uid,item in ir[key].items()}
    out["terminals"] = {}
    for t in ir["terminals"].values():
        key = t["unit"]+"."+t["endpoint"].rsplit(".",1)[1]
        out["terminals"].setdefault(key,[]).append(dict(layer=t["layer"],box=t["access_box"]))
    out["shapes"] = [dict(net=s["net"],layer=s["layer"],box=metal(s)) for s in ir["segments"]]
    out["vias"] = [dict(net=v["net"],xy=v["xy"],lower=v["lower"],upper=v["upper"],
                        rows=v.get("rows",1),cols=v.get("cols",1)) for v in ir["vias"]]
    return out


def _regions(shapes):
    import klayout.db as k
    result = defaultdict(k.Region)
    for shape in shapes:
        need(set(shape)=={"layer","net","box"}, "expected measured metal rectangle")
        box = shape["box"]
        need(isinstance(box,list) and len(box)==4 and
             all(type(v) is int and abs(v)<2**30 for v in box) and
             box[0]<box[2] and box[1]<box[3], "invalid measured DBU box")
        result[shape["layer"],shape["net"]].insert(k.Box(*box))
    return result


def _canonical(values):
    """Compare effective CDF dimensions and unordered terminal windows."""
    for instance in values["instances"].values():
        params = instance["resolved_params"]
        for key in ("w","l"):
            if key in params:
                params[key] = scalar(str(params[key]))
    for windows in values["terminals"].values():
        windows.sort(key=digest)


def compare_native(expected, observed):
    """XOR routes per net and layer, compare full multiplicity at each via site."""
    before, after = deepcopy(expected), deepcopy(observed)
    issues = []
    for key in ("vias","shapes"):
        if key not in after or not isinstance(after[key],list):
            return ["MISSING_OR_INVALID observed/"+key]
    a_regions,b_regions = _regions(before.pop("shapes")),_regions(after.pop("shapes"))
    for layer,net in sorted(a_regions.keys() | b_regions.keys()):
        key = layer,net
        delta = a_regions[key] ^ b_regions[key]
        if not delta.is_empty():
            issues.append(f"METAL observed/shapes/{layer}/{net} {delta.bbox()}")
    def inventory(items):
        return Counter(json.dumps(v,sort_keys=True,separators=(",",":")) for v in items)
    exp,got = inventory(before.pop("vias")),inventory(after.pop("vias"))
    for label,missing in (("MISSING",exp-got),("EXTRA",got-exp)):
        for item in sorted(missing):
            v = json.loads(item)
            issues.append(f"{label} observed/vias/{v['net']}/{v['lower']}:{v['upper']}"
                          f"/{v['xy']} x{missing[item]} {item}")
    for data in (before,after):
        _canonical(data)
    return issues + differences(before,after,"observed")
