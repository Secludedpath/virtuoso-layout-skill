"""Compare pre-approved local Manhattan routes and size channels. Integer DBU."""
import argparse
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from plan_source import loads, need, text


def number(x, minimum=0):
    need(type(x) is int and x >= minimum, f"integer >= {minimum} required")
    return x


def rectangle(r):
    need(isinstance(r, list) and len(r) == 4 and all(type(v) is int for v in r)
         and r[0] < r[2] and r[1] < r[3], "invalid obstacle or edge box")
    return r


def gap(d):
    """Use the tightest applicable cross section and round up to the site grid."""
    a, b = (rectangle(r) for r in d["edges"])
    axis = d["axis"]
    need(axis in ("x", "y"), "axis must be x or y")
    i = int(axis == "y")
    j = 1-i
    need(min(a[j+2], b[j+2]) > max(a[j], b[j]), "edges do not face each other")
    actual = max(a[i], b[i])-min(a[i+2], b[i+2])
    pitch, grid = number(d["pitch"], 1), number(d["grid"], 1)
    sizes = {}
    for label, cut in d["sections"].items():
        widths, spaces = cut["widths"], cut["spaces"]
        need(len(spaces) == len(widths)+1, "include both edge clearances")
        # Empty width list is valid for a no-wire section with just one spacing.
        sizes[label] = sum(number(w, 1) for w in widths) + sum(number(s) for s in spaces)
    need(sizes, "empty cross sections")
    minimum = max(number(d["floor"]), max(sizes.values()))
    required = ((minimum+grid-1)//grid)*grid
    slack = actual-required
    state = "TOO_TIGHT" if slack < 0 else "REPACK" if slack >= pitch else "FIT"
    return dict(actual=actual, required=required, slack=slack, pitch=pitch,
                spare_tracks=max(0, slack)//pitch, sections=sizes, state=state)


def point(p):
    x, y, layer = p
    need(type(x) is int and type(y) is int and layer in ("M1", "M2"), "expected local [x,y,M1/M2]")
    return x, y, layer


def distance(a, b):
    return abs(a[0]-b[0])+abs(a[1]-b[1])


def normalize(points):
    path = []
    for p in map(point, points):
        if path:
            q = path[-1]
            if q[2] != p[2]:
                need(q[:2] == p[:2], "via changes xy")
            else:
                need((q[0] == p[0]) != (q[1] == p[1]), "expected a nonzero Manhattan segment")
                if len(path) > 1 and path[-2][2] == p[2]:
                    r = path[-2]
                    if r[0] == q[0] == p[0] or r[1] == q[1] == p[1]:
                        need(distance(r, p) == distance(r, q)+distance(q, p), "backtracking")
                        path.pop()
        path.append(p)
    return path


def offsets(a, b):
    return [max(a[i], b[i])-min(a[i+2], b[i+2]) for i in (0, 1)]


def measure(spec, points):
    path = normalize(points)
    need(len(path) >= 2 and path[0] == point(spec["start"]) and path[-1] == point(spec["end"]),
         "different endpoints")
    need(len(set(path)) == len(path), "route loop")
    pitch = number(spec["pitch"], 1)
    width = number(spec["width"], 1)
    pad = number(spec["via_pad"], width)
    space = number(spec["space"], 1)
    near = number(spec["near"], space)
    max_run = number(spec["max_parallel"])
    max_length = number(spec["max_length"], 1)
    need(pitch >= width+space, "pitch must accommodate width and spacing")
    allowed = set(spec["layers"])
    need(allowed and allowed <= {"M1", "M2"}, "only local M1/M2 candidates")
    blocks = [rectangle(b) for b in spec["blocked"]]
    length = vias = turns = 0
    issues = set()
    crossings = []
    exposure = {}
    previous = None
    for a, b in zip(path, path[1:]):
        via = a[2] != b[2]
        if not {a[2], b[2]} <= allowed:
            issues.add("LAYER")
        if via:
            vias += 1
        else:
            length += distance(a, b)
            axis = int(a[0] == b[0])
            turns += int(previous is not None and previous != axis)
            previous = axis
        half = ((pad if via else width)+1)//2
        r = [min(a[0], b[0])-half, min(a[1], b[1])-half,
             max(a[0], b[0])+half, max(a[1], b[1])+half]
        if any(max(offsets(r, box)) <= 0 for box in blocks):
            issues.add("BLOCKED")
        for name, other in spec["neighbors"].items():
            s = rectangle(other["box"])
            layer = other["layer"]
            need(layer in ("M1", "M2") and type(other["allow_cross"]) is bool,
                 "neighbor needs layer and explicit crossing decision")
            delta = offsets(r, s)
            if (via or layer == a[2]) and max(delta) < space:
                issues.add("SPACING:"+name)
            if via:
                continue
            long_axis = int(s[3]-s[1] > s[2]-s[0])
            square = s[3]-s[1] == s[2]-s[0]
            if not square and axis == long_axis and delta[1-axis] <= near:
                exposure[name] = exposure.get(name, 0)+max(0, -delta[axis])
                if exposure[name] > max_run:
                    issues.add("PARALLEL:"+name)
            if layer != a[2] and max(delta) <= 0:
                # Both centerlines must pass through. Reject bends, tips and partial overlaps.
                lo, hi = sorted((a[axis], b[axis]))
                j = 1-axis
                if (square or axis == long_axis or not other["allow_cross"]
                        or lo+half > s[axis] or hi-half < s[axis+2]
                        or r[j] <= s[j] or r[j+2] >= s[j+2]
                        or s[axis+2]-s[axis] > pitch):
                    issues.add("BAD_CROSS:"+name)
                else:
                    crossings.append(name)
    if len(crossings) > 1:
        issues.add("MULTIPLE_CROSSINGS")
    if length > max_length:
        issues.add("LENGTH")
    if vias > number(spec["max_vias"]):
        issues.add("VIAS")
    direct = distance(path[0], path[-1])
    return dict(length=length, direct=direct, detour=length-direct,
                via_count=vias, turns=turns, cost=length+vias*pitch,
                crossings=crossings, parallel=exposure, issues=sorted(issues))


def choose(spec):
    """Prefer no crossing unless the clear candidate exceeds the detour threshold."""
    need(spec["paths"] and all(text(n) for n in spec["paths"]), "missing candidates")
    need(len({tuple(normalize(p)) for p in spec["paths"].values()}) == len(spec["paths"]),
         "duplicate candidate routes")
    options = {n: measure(spec, p) for n, p in spec["paths"].items()}
    safe = [k for k, v in options.items() if not v["issues"]]
    def best(crossing):
        group = [n for n in safe if bool(options[n]["crossings"]) == crossing]
        return min(group, key=lambda n: (options[n]["cost"], options[n]["via_count"],
                                        options[n]["turns"], n), default=None)
    plain, bridge = best(False), best(True)
    direct = distance(point(spec["start"]), point(spec["end"]))
    threshold = max(2*spec["pitch"], (direct+3)//4)
    picked, reason = plain, "KEEP_CLEAR"
    if plain is None and bridge and not any(not v["crossings"] for v in options.values()):
        picked, reason = None, "NEED_ALTERNATIVE"
    elif plain is None:
        picked = bridge
        reason = "ONLY_LEGAL_CROSS" if bridge else "REPLAN"
    elif bridge and options[plain]["cost"]-options[bridge]["cost"] >= threshold:
        picked, reason = bridge, "SHORTER_CROSS"
    return dict(recommended=picked, reason=reason, threshold=threshold, candidates=options)


def check(data):
    need(isinstance(data, dict) and set(data) <= {"gaps", "branches"}
         and (data.get("gaps") or data.get("branches")), "empty or unknown case")
    gaps = {key: gap(d) for key, d in data.get("gaps", {}).items()}
    routes = {key: choose(d) for key, d in data.get("branches", {}).items()}
    issues = [[key, v["state"]] for key, v in gaps.items() if v["state"] != "FIT"]
    for key, r in routes.items():
        choice = data["branches"][key].get("selected")
        if r["recommended"] is None:
            issues.append([key, "REPLAN"])
        elif choice is not None and choice != r["recommended"]:
            issues.append([key, "REVIEW_SELECTION"])
    return dict(scope="LOCAL_GEOMETRY_ONLY", gaps=gaps, branches=routes, issues=issues)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        result = check(loads(args.input.read_bytes()))
        report = json.dumps(result, indent=2, ensure_ascii=False)
        if args.out:
            args.out.mkdir(parents=True, exist_ok=False)
            (args.out/"choice.json").write_text(report+"\n", encoding="utf-8")
        print(report)
        return int(bool(result["issues"]))
    except (ValueError, TypeError, OSError, KeyError, AttributeError, IndexError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
