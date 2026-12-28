"""Check declared rectangles in a common integer DBU frame. Requires klayout.db."""
import argparse
import hashlib
import html
import json
import math
from pathlib import Path
import klayout.db as k


def box(row):
    if (not isinstance(row, list) or len(row) != 4 or
            not all(type(x) is int and abs(x) < 2**30 for x in row) or
            row[0] >= row[2] or row[1] >= row[3]):
        raise ValueError(f"invalid DBU box {row}")
    return k.Box(*row)


def bounds(b):
    return [b.left, b.bottom, b.right, b.top]


def empty(frame, occupied, n=100):
    """Largest fully clear rectangle on a conservative, coarse grid."""
    def steps(a, b):
        m = min(n, b-a)
        return [a+(b-a)*i//m for i in range(m+1)]
    xs, ys = steps(frame.left, frame.right), steps(frame.bottom, frame.top)
    heights = [0]*(len(xs)-1)
    best, found = 0, None
    for lo, hi in zip(ys, ys[1:]):
        stack = []
        for i, x in enumerate(xs):
            h = 0
            if i < len(heights):
                probe = k.Box(x, lo, xs[i+1], hi)
                if not any(b.overlaps(probe) for b in occupied):
                    h = heights[i]+hi-lo
                heights[i] = h
            start = x
            while stack and stack[-1][1] > h:
                start, prev = stack.pop()
                area = (x-start)*prev
                if area > best:
                    best, found = area, [start, hi-prev, x, hi]
            if h and (not stack or stack[-1][1] < h):
                stack.append((start, h))
    return found


def check(d):
    allowed = {"frame", "cores", "routes", "windows", "layers", "reserved", "limits"}
    if not isinstance(d, dict) or set(d)-allowed:
        raise ValueError("unexpected input field")
    f = box(d["frame"])
    cores = {name: box(b) for name, b in d["cores"].items()}
    if not cores or not d["routes"]:
        raise ValueError("need cores and routes")
    blocked = k.Region()
    for b in cores.values():
        blocked.insert(b)
    blocked.merge()
    windows, findings, missing = {}, [], []
    for inst, net, layer, b in d.get("windows", []):
        if inst not in cores:
            raise ValueError(f"unknown instance {inst}")
        windows.setdefault((inst, net, layer), k.Region()).insert(box(b))
    layers = d["layers"]
    for net, names in layers.items():
        if not net or not isinstance(names, list) or not names or not all(isinstance(x,str) and x for x in names):
            raise ValueError("invalid layer list")
    for i, (net, layer, coords) in enumerate(d["routes"]):
        b = box(coords)
        if not net or not layer or layer not in layers.get(net, []):
            findings.append(["LAYER", i, net, layer, "", coords])
        if (blocked & k.Region(b)).is_empty():
            continue
        for inst, core in cores.items():
            if b.overlaps(core):
                bad = k.Region(b & core) - windows.get((inst, net, layer), k.Region())
                for p in bad.each():
                    findings.append(["CROSS", i, net, layer, inst, bounds(p.bbox())])
    for key, (actual, limit) in d.get("limits", {}).items():
        for x in (actual, limit):
            if x is not None and (type(x) not in (int, float) or not math.isfinite(x) or x < 0):
                raise ValueError(f"invalid metric {key}")
        if actual is None or limit is None:
            missing.append(key)
        elif actual > limit:
            findings.append(["LIMIT", key, actual, limit])
    occ = list(cores.values())+[box(b) for b in d.get("reserved", [])]
    return {"scope": "declared_geometry_only", "issues": findings, "unknown": missing,
            "checked_routes": len(d["routes"]), "declared_cores": len(cores),
            "gap_candidate": empty(f, occ)}


def plot(d, result):
    f = box(d["frame"])
    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{f.left} {-f.top} {f.width()} {f.height()}">']
    def rect(bb, color, title):
        b = box(bb)
        lines.append(f'<rect x="{b.left}" y="{-b.top}" width="{b.width()}" height="{b.height()}" '
                     f'fill="{color}"><title>{html.escape(str(title))}</title></rect>')
    rect(d["frame"], "#0c1829", "frame")
    for name, b in d["cores"].items():
        rect(b, "#507588", name)
    if result["gap_candidate"]:
        rect(result["gap_candidate"], "#c58924", "review clearance")
    for issue in result["issues"]:
        if issue[0] in ("LAYER", "CROSS"):
            rect(issue[-1], "#ff3555", issue)
    return "\n".join(lines+["</svg>"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        raw = args.input.read_bytes()
        d = json.loads(raw.decode("utf-8-sig"))
        report = check(d)
        report["sha256"] = hashlib.sha256(raw).hexdigest()
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out/"screen.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (args.out/"screen.svg").write_text(plot(d, report), encoding="utf-8")
        return int(bool(report["issues"] or report["unknown"]))
    except (OSError, TypeError, ValueError, KeyError, AttributeError, OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
