"""Screen mixed-height placement alternatives in integer DBU. No signoff claim."""
import argparse
from itertools import combinations
from pathlib import Path
import json
import sys

from plan_source import loads


def pair(value, positive=False):
    if not isinstance(value, list) or len(value) != 2 or any(
        type(x) is not int or (positive and x <= 0) for x in value
    ):
        raise ValueError("expected two integer DBU values")
    return value


def height_action(k):
    if k <= 1.25:
        return "KEEP"
    if k <= 1.5:
        return "ALIGN"
    if k <= 2:
        return "COMPARE"
    return "STACK" if k <= 3 else "SPLIT"


def fill_action(eta):
    if eta >= .8:
        return "KEEP"
    if eta >= .7:
        return "EXPLAIN"
    return "COMPARE" if eta >= .6 else "REPACK"


def measure(units, pos, locks):
    if not isinstance(pos, dict) or set(units) != set(pos):
        raise ValueError("unit inventory changed")
    boxes = {}
    for name, size in units.items():
        w, h = pair(size, True)
        x, y = pair(pos[name])
        boxes[name] = (x, y, x + w, y + h)
    for group in locks:
        if not isinstance(group, list) or len(set(group)) != len(group) or len(group) < 2:
            raise ValueError("invalid ordered group")
        for a, b in zip(group, group[1:]):
            if boxes[a][1] != boxes[b][1] or boxes[a][2] > boxes[b][0]:
                raise ValueError(f"group order or baseline changed: {a}, {b}")
    vertical = []
    for a, b in combinations(sorted(boxes), 2):
        x, y, u, v = boxes[a]
        X, Y, U, V = boxes[b]
        if min(u, U) > max(x, X):
            if min(v, V) > max(y, Y):
                raise ValueError(f"overlap: {a}, {b}")
            vertical.append((a, b) if y < Y else (b, a))
    left, bottom, right, top = zip(*boxes.values())
    w, h = max(right) - min(left), max(top) - min(bottom)
    eta = sum(x * y for x, y in units.values()) / (w * h)
    # Assess both top- and bottom-aligned rows. Also retain the full-set ratio.
    bands = {}
    for a, (_, y, _, v) in boxes.items():
        for key in (("bottom", y), ("top", v)):
            bands.setdefault(key, []).append(v - y)
    k = max(max(seq) / min(seq) for seq in bands.values())
    order = sorted(boxes, key=lambda n: (boxes[n][0], n))
    jumps = sum(abs(units[a][1] - units[b][1]) for a, b in zip(order, order[1:]))
    return dict(height_steps=jumps if not vertical else None, width=w, height=h, area=w*h, fill=eta, fill_action=fill_action(eta),
                row_ratio=k, height_action=height_action(k), order=order, stacks=vertical)


def compare(data):
    units, cases = data["units"], data["candidates"]
    if not isinstance(units, dict) or not units or not isinstance(cases, dict):
        raise ValueError("provide units and candidates")
    if set(cases) - {"row", "group", "stack", "matrix"} or "row" not in cases:
        raise ValueError("expected row and optional group, stack, matrix")
    out = {key: measure(units, pos, data.get("ordered_groups", []))
           for key, pos in cases.items()}
    base = out["row"]
    if len({p[1] for p in cases["row"].values()}) != 1:
        raise ValueError("reference must be bottom aligned")
    required = base["row_ratio"] > 1.5 or base["fill"] < .7
    need = {"stack"}
    heights = [size[1] for size in units.values()]
    if base["height_steps"] > max(heights) - min(heights):
        need.add("group")
    if len(units) >= 4:
        need.add("matrix")
    missing = sorted(need - cases.keys()) if required else []
    if "group" in out and (out["group"]["stacks"] or
                           out["group"]["order"] == base["order"] or
                           out["group"]["height_steps"] > base["height_steps"]):
        raise ValueError("regroup horizontally without increasing height steps")
    for key in ("stack", "matrix"):
        if key in out and not out[key]["stacks"]:
            raise ValueError(f"{key} must have a real vertical stack")
    if "matrix" in out:
        pairs = out["matrix"]["stacks"]
        def separate_columns(a, b):
            pos = cases["matrix"]
            return max(pos[n][0] for n in a) >= min(pos[n][0] + units[n][0] for n in b)
        if not any(set(a).isdisjoint(b) and (separate_columns(a, b) or separate_columns(b, a))
                   for a, b in combinations(pairs, 2)):
            raise ValueError("matrix needs two independent stacked pairs")
        if "stack" in out and out["stack"]["stacks"] == pairs:
            raise ValueError("stack and matrix must change vertical neighbors")
    for row in out.values():
        row["area_change"] = row["area"] / base["area"] - 1
        row["narrower_without_saving"] = (row["width"] < base["width"]
                                          and row["area"] >= base["area"])
    return dict(scope="PLACEMENT_ONLY", missing=missing, candidates=out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        report = compare(loads(args.file.read_bytes()))
    except (KeyError, TypeError, ValueError, OSError) as exc:
        print(f"input error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return int(bool(report["missing"]))


if __name__ == "__main__":
    sys.exit(main())
