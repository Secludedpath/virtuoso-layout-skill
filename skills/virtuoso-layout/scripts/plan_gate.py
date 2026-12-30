"""Source-bound planning gates. No EDA process, project writes or network calls."""
import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import json
import math
import re
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from plan_source import (BIG, LOCAL, VERSION, constraints, loads, migrate, need, num, text)


def rect(b, name):
    need(isinstance(b, list) and len(b) == 4, f"{name}: expected [x0,y0,x1,y1]")
    x0, y0, x1, y1 = (num(v, name) for v in b)
    need(x1 > x0 and y1 > y0, f"{name}: empty rectangle")
    return x0, y0, x1, y1


def largest_gap(frame, boxes, step):
    """Largest empty axis-aligned rectangle on a grid of `step` um."""
    w, h = frame
    nx, ny = (min(300, max(1, round(v / step))) for v in frame)
    heights = [0] * nx
    best, found = 0.0, None
    dx, dy = w / nx, h / ny
    for j in range(ny):
        y = (j + 0.5) * dy
        for i in range(nx):
            x = (i + 0.5) * dx
            used = any(b[0] <= x < b[2] and b[1] <= y < b[3] for b in boxes)
            heights[i] = 0 if used else heights[i] + 1
        stack = []
        for i in range(nx + 1):
            cur = heights[i] if i < nx else 0
            start = i
            while stack and stack[-1][1] >= cur:
                start, hh = stack.pop()
                area = (i - start) * dx * hh * dy
                if area > best:
                    best, found = area, [round(start * dx, 3), round((j + 1 - hh) * dy, 3),
                                         round(i * dx, 3), round((j + 1) * dy, 3)]
            stack.append((start, cur))
    return best, found


def score(rows, pitch):
    need(isinstance(rows, list) and rows and all(isinstance(row, str) and row for row in rows)
         and len(set(map(len, rows))) == 1, "expected rectangular rows")
    need(isinstance(pitch, list) and len(pitch) == 2 and all(num(v, "pitch") > 0 for v in pitch),
         "positive x/y pitch required")
    points = {"A": [], "B": []}
    for j, row in enumerate(rows):
        for i, label in enumerate(row):
            need(label in "AB.", "use A, B and .")
            if label != ".":
                points[label].append((i*pitch[0], j*pitch[1]))
    if not all(points.values()):
        return None

    def moments(pts):
        x, y = zip(*pts)
        cx, cy = sum(x)/len(x), sum(y)/len(y)
        rx = math.sqrt(sum((v-cx)**2 for v in x)/len(x))
        ry = math.sqrt(sum((v-cy)**2 for v in y)/len(y))
        cov = sum((a-cx)*(b-cy) for a, b in pts)/len(pts)
        return cx, cy, rx, ry, cov

    def ratio(a, b):
        if min(a, b) == 0:
            return 1.0 if a == b else None
        return max(a, b)/min(a, b)

    a, b = map(moments, points.values())
    return dict(centroid_um=math.dist(a[:2], b[:2]), rx=ratio(a[2], b[2]),
                ry=ratio(a[3], b[3]), delta_xy_um2=a[4]-b[4])


def fits(metrics, limits):
    return (metrics["centroid_um"] <= limits["centroid_um"] and
            all(metrics[k] is not None and metrics[k] <= limits["rms_ratio"] for k in ("rx", "ry")))


def suggest(counts, pitch, limits):
    """Try compact equal/unequal interleaves; never change the number of units."""
    a, b = counts
    n = a+b
    if n > 10000:
        return None
    options = set()
    for height in (1, 2, 4):
        if n % height or a % height:
            continue
        width = n//height
        for phase in (0, n//2, n-1):
            seq = "".join("A" if ((i+1)*a+phase)//n != (i*a+phase)//n else "B"
                          for i in range(width))
            options.add(tuple(seq if j%2 == 0 else seq[::-1] for j in range(height)))
        if a == b and width%4 == 0:
            options.add(tuple(("ABBA" if j%2 == 0 else "BAAB")*(width//4) for j in range(height)))
    if a%2 + b%2 <= 1:
        # Balance positions on one mirrored row, including a possible center unit.
        half = n//2
        left = "".join("A" if ((i+1)*(a//2)+half//2)//half != (i*(a//2)+half//2)//half else "B"
                       for i in range(half))
        options.add((left+"A"*(a%2)+"B"*(b%2)+left[::-1],))
    ranked = []
    for pattern in sorted(options):
        m = score(list(pattern), pitch)
        worst = max(m["rx"] or math.inf, m["ry"] or math.inf)
        ranked.append((not fits(m, limits), worst, m["centroid_um"], abs(m["delta_xy_um2"]), pattern))
    if ranked:
        failed, _, _, _, pattern = min(ranked)
        return {"rows": list(pattern), "passes": not failed, "metrics": score(list(pattern), pitch)}


def check(d, expected):
    need(isinstance(d, dict) and type(d.get("schema_version")) is int and d["schema_version"] == VERSION,
         "expected versioned plan, use --migrate or --init")
    need(not set(d)-set(expected), "unexpected plan field")
    issues, unknown, suggestions, metrics = [], [], {}, {}
    gates = dict.fromkeys(("G0", "G1", "G2", "G3"), True)

    def fail(gate, code, *detail):
        gates[gate] = False
        issues.append([gate, code, *detail])

    def missing(gate, key):
        gates[gate] = False
        unknown.append(key)

    for section in ("devices", "nets", "channels", "blocks", "match", "collect"):
        if section not in d:
            fail({"devices": "G0", "nets": "G0", "channels": "G1", "blocks": "G2"}.get(section, "G3"),
                 "MISSING_SECTION", section)
        need(isinstance(d.get(section, {}), dict), "invalid section "+section)
    lim = expected["limits"]
    if (d.get("limits") != lim or any(type(v) not in (int, float) for v in d["limits"].values())):
        fail("G0", "LIMITS_CHANGED")
    if d.get("schematic") != expected["schematic"]:
        fail("G0", "SOURCE_CHANGED")
    for section in ("devices", "nets", "match", "collect"):
        gate = "G0" if section in ("devices", "nets") else "G3"
        planned = set(d.get(section, {}))
        required = set(expected[section])
        for name in sorted(required-planned):
            fail(gate, "MISSING_"+section.upper(), name)
        for name in sorted(planned-required):
            fail(gate, "EXTRA_"+section.upper(), name)
    blocks = d.get("blocks", {})
    assigned = set()
    for ref, spec in expected["devices"].items():
        if ref not in d.get("devices", {}):
            continue
        dev = d["devices"][ref]
        if dict(dev, block=None) != spec or type(dev.get("units")) is not int:
            fail("G0", "DEVICE_MISMATCH", ref)
        if not text(dev.get("block")) or dev["block"] not in blocks:
            fail("G2", "UNPLACED_DEVICE", ref)
        else:
            assigned.add(dev["block"])
    for name in sorted(set(blocks)-assigned):
        fail("G2", "EMPTY_BLOCK", name)

    demand = Counter()
    chans = d.get("channels", {})
    for n, spec in expected["nets"].items():
        if n not in d.get("nets", {}):
            continue
        entry = d["nets"][n]
        kind = entry.get("class")
        if kind not in LOCAL | BIG or (kind != spec["class"] and
                                      not (spec["class"] == "signal" and kind in LOCAL)):
            fail("G0", "NET_CLASS", n, kind, spec["class"])
        eps = entry.get("endpoints")
        if (not spec["endpoints"] or not isinstance(eps, list)
                or not all(text(e) for e in eps) or sorted(eps) != spec["endpoints"]):
            fail("G0", "ENDPOINTS", n, spec["endpoints"])
        layers = entry.get("layers")
        if (not isinstance(layers, list) or not layers or
                not all(text(x) and re.fullmatch(r"(?:M|TM|AP)[1-9]\d*", x) for x in layers)
                or len(layers) != len(set(layers))):
            fail("G1", "NO_LAYERS", n)
        else:
            high = [x for x in layers if not x.startswith("M") or int(x[1:]) > lim["signal_max_layer"]]
            if high and kind in LOCAL and not text(entry.get("exception")):
                fail("G1", "HIGH_LAYER", n, high)
            if high and kind in BIG and not text(entry.get("evidence")):
                fail("G1", "HIGH_LAYER_NO_EVIDENCE", n, high)
        if kind in BIG:
            ret = entry.get("return")
            external = text(ret) and ret.startswith("external:") and text(ret[9:]) and text(entry.get("evidence"))
            if not external and (not text(ret) or ret == n or ret not in expected["nets"]
                                 or expected["nets"][ret]["class"] not in BIG):
                fail("G1", "NO_RETURN", n)
        for key in ("R_ohm_max", "C_fF_max"):
            value, bound = entry.get(key), spec.get(key)
            if spec["class"] == "sensitive" or kind == "sensitive" or bound is not None or key in entry:
                if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                    missing("G1", n+"."+key)
                elif bound is not None and value > bound:
                    fail("G1", "BUDGET_RELAXED", n, key)
        ch = entry.get("channel")
        if not text(ch):
            fail("G1", "NO_CHANNEL", n)
        else:
            if ch not in chans:
                fail("G1", "UNKNOWN_CHANNEL", n, ch)
                continue
            count = entry.get("tracks")
            need(type(count) is int and count >= 1, f"{n}: positive integer tracks required")
            demand[ch] += count
    for ch, c in chans.items():
        need(text(ch), "empty channel")
        width, pitch = num(c["width"], ch), num(c["pitch"], ch)
        need(width > 0 and pitch > 0, f"{ch}: positive width and pitch required")
        room = int(Fraction(str(width)) / Fraction(str(pitch)))
        if demand[ch] > room:
            fail("G1", "CHANNEL_FULL", ch, demand[ch], room)

    where = None
    if not blocks or d.get("frame") is None:
        missing("G2", "frame/blocks")
    else:
        fw, fh = (num(v, "frame") for v in d["frame"])
        need(fw > 0 and fh > 0, "frame must be positive")
        if max(fw/fh, fh/fw) > lim["aspect"]:
            fail("G2", "ASPECT", max(fw/fh, fh/fw), lim["aspect"])

        def geometry(layout, name):
            boxes = {k: rect(v, k) for k, v in layout.items()}
            for k, (x, y, right, top) in boxes.items():
                if x < 0 or y < 0 or right > fw or top > fh:
                    fail("G2", "OUTSIDE_FRAME", name, k)
                for other, (u, v, r, t) in boxes.items():
                    if k < other and min(right, r) > max(x, u) and min(top, t) > max(y, v):
                        fail("G2", "BLOCK_OVERLAP", name, k, other)
            return boxes
        boxes = geometry(blocks, "selected")
        area, where = largest_gap((fw, fh), list(boxes.values()), max(min(fw, fh)/100, 1e-6))
        if area > lim["gap_frac"]*fw*fh:
            fail("G2", "GAP", round(area, 4), where)
    alts = d.get("alternatives", [])
    need(isinstance(alts, list), "alternatives must be a list")
    names = [a.get("name") for a in alts]
    if (len(alts) < 2 or not all(text(k) for k in names) or len(names) != len(set(names)) or
            not all(type(a.get("chosen")) is bool for a in alts) or sum(a["chosen"] for a in alts) != 1):
        fail("G2", "ALTERNATIVES")
    else:
        for alt in alts:
            if alt["chosen"]:
                if "blocks" in alt and alt["blocks"] != blocks:
                    fail("G2", "SELECTED_MISMATCH", alt["name"])
                continue
            if not text(alt.get("rejected_because")):
                fail("G2", "NO_REJECT_REASON", alt["name"])
            other = alt.get("blocks", {})
            if not isinstance(other, dict) or not other or other == blocks or set(other) != set(blocks):
                fail("G2", "NO_DISTINCT_LAYOUT", alt["name"])
            else:
                # A rejected candidate may legitimately be infeasible.
                for k, box in other.items():
                    rect(box, k)

    for name, spec in expected["match"].items():
        if name not in d.get("match", {}):
            continue
        m = d["match"][name]
        if m.get("members") != spec["members"]:
            fail("G3", "MATCH_MEMBERS", name)
        counts = [expected["devices"][r]["units"] for r in spec["members"]]
        if not m.get("rows") or m.get("pitch_um") is None:
            missing("G3", "match."+name)
            continue
        s = score(m["rows"], m["pitch_um"])
        units = "".join(m["rows"])
        if not s or [units.count(c) for c in "AB"] != counts:
            fail("G3", "MATCH_SHAPE", name, counts)
            continue
        metrics[name] = s
        if not fits(s, lim):
            fail("G3", "MATCH_SPREAD", name, s)
            candidate = suggest(counts, m["pitch_um"], lim)
            if candidate:
                suggestions[name] = candidate
    for name, spec in expected["collect"].items():
        if name not in d.get("collect", {}):
            continue
        c = d["collect"][name]
        if any(c.get(key) != spec[key] for key in ("device", "pin", "net")):
            fail("G3", "COLLECT_SOURCE", name)
        if c.get("finger_um") is None or not c.get("taps_um") or c.get("limit_um") is None:
            missing("G3", "collect."+name)
            continue
        length, limit = num(c["finger_um"], name), num(c["limit_um"], name)
        need(isinstance(c["taps_um"], list) and length > 0 and limit > 0, f"{name}: invalid collector")
        taps = sorted(num(t, name) for t in c["taps_um"])
        need(len(taps) == len(set(taps)) and taps[0] >= 0 and taps[-1] <= length,
             f"{name}: repeated/out-of-bounds tap")
        far = max([taps[0], length-taps[-1]]+[(b-a)/2 for a, b in zip(taps, taps[1:])])
        bound = spec["limit_um"]
        if bound is not None and limit > bound:
            fail("G3", "COLLECT_LIMIT_RELAXED", name, limit, bound)
        if bound is not None:
            limit = min(limit, bound)
        if far > limit:
            fail("G3", "COLLECT_FAR", name, far, limit)
    first = next((g for g in gates if not gates[g]), None)
    return dict(gates=gates, first_blocked_gate=first, issues=issues, unknown=unknown,
                suggested_match=suggestions, match_metrics=metrics, gap_candidate=where,
                schematic=expected["schematic"], required={k: len(expected[k]) for k in
                ("nets", "devices", "match", "collect")}, scope="PLAN_ONLY",
                unbound_collect_limits=[n for n, c in expected["collect"].items() if c["limit_um"] is None])


def check_distances(report, plan, raw):
    """Attach geometry evidence without changing the canonical plan v1."""
    import route_choice
    data = loads(raw)
    tested = route_choice.check(data)
    report["distances"] = tested
    tested["sha256"] = hashlib.sha256(raw).hexdigest()
    for key, branch in data.get("branches", {}).items():
        net = branch.get("net", key)
        need(net in plan["nets"], "unknown branch net "+str(net))
        if not set(branch["layers"]) <= set(plan["nets"][net]["layers"]):
            tested["issues"].append([key, "UNPLANNED_LAYER"])
        if not text(branch.get("selected")):
            tested["issues"].append([key, "NO_SELECTION"])
    for key, code in tested["issues"]:
        stage = "G2" if code in ("TOO_TIGHT", "REPACK") else "G1"
        report["gates"][stage] = False
        report["issues"].append([stage, code, key])
    report["first_blocked_gate"] = next((k for k, v in report["gates"].items() if not v), None)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan", nargs="?", type=Path)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="generate an incomplete plan from schematic CDL")
    mode.add_argument("--migrate", type=Path, help="convert legacy plan, retaining the original")
    ap.add_argument("--cdl", required=True, type=Path, help="independent schematic export")
    ap.add_argument("--top", required=True)
    ap.add_argument("--intent", type=Path, help="independent design intent JSON")
    ap.add_argument("--distances", type=Path, help="check local channel and branch geometry")
    ap.add_argument("--out", type=Path, help="new output directory")
    a = ap.parse_args(argv)
    draft = a.init or a.migrate is not None
    if draft and a.distances:
        ap.error("--distances applies only when checking an existing plan")
    if draft == (a.plan is not None) or (draft and not a.out):
        ap.error("specify plan or use --init/--migrate with --out")
    try:
        intent = loads(a.intent.read_bytes()) if a.intent else {}
        need(isinstance(intent, dict), "intent must be an object")
        expected = constraints(a.cdl.read_bytes(), a.top, intent)
        if draft:
            plan, notes = expected, []
            if a.migrate:
                raw = a.migrate.read_bytes()
                plan, notes = migrate(loads(raw), expected)
                notes.append("legacy sha256 "+hashlib.sha256(raw).hexdigest())
            result = {"status": "DRAFT", "notes": notes, "schematic": expected["schematic"],
                      "required": {k: len(expected[k]) for k in ("devices", "nets", "match", "collect")}}
            filename, rc = "draft.json", 0
        else:
            raw = a.plan.read_bytes()
            plan = loads(raw)
            result = check(plan, expected)
            result["distances"] = None
            if a.distances:
                check_distances(result, plan, a.distances.read_bytes())
            result["input_sha256"] = hashlib.sha256(raw).hexdigest()
            filename, rc = "plan_gate.json", int(result["first_blocked_gate"] is not None)
        report = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        if a.out:
            a.out.mkdir(parents=True, exist_ok=False)
            if draft:
                (a.out/"plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2,
                                                        allow_nan=False), encoding="utf-8")
            (a.out/filename).write_text(report, encoding="utf-8")
        print(report)
        return rc
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError,
            IndexError, RecursionError) as exc:
        print(f"input error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
