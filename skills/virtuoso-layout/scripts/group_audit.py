"""Screen matched unit centers and straight collector spans. No OA or PDK required."""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path


def unique_keys(items):
    result = {}
    for key, value in items:
        if key in result or not key.strip():
            raise ValueError(f"duplicate or blank key: {key!r}")
        result[key] = value
    return result


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(x):
    require(type(x) in (int, float) and math.isfinite(x), "expected a finite number")
    return float(x)


def moments(rows, occupied):
    require(isinstance(rows, list) and rows, "missing unit centers")
    points = []
    for row in rows:
        require(isinstance(row, list) and len(row) == 3, "expected [x_um,y_um,weight]")
        x, y, w = map(number, row)
        require(w > 0 and (x, y) not in occupied, "nonpositive weight or repeated center")
        occupied.add((x, y))
        points.append((x, y, w))
    total = math.fsum(w for x, y, w in points)

    def mean(fn):
        return math.fsum(w * fn(x, y) for x, y, w in points) / total

    cx, cy = mean(lambda x, y: x), mean(lambda x, y: y)
    return {
        "units": len(points), "weight": total, "cx_um": cx, "cy_um": cy,
        "xx_um2": mean(lambda x, y: x*x), "yy_um2": mean(lambda x, y: y*y),
        "xy_um2": mean(lambda x, y: x*y),
        "rms_x_um": math.sqrt(mean(lambda x, y: (x-cx)**2)),
        "rms_y_um": math.sqrt(mean(lambda x, y: (y-cy)**2)),
        "cov_xy_um2": mean(lambda x, y: (x-cx)*(y-cy)),
    }


def pair(data):
    require(isinstance(data, dict) and set(data) == {"A", "B"}, "expected groups A and B")
    occupied = set()
    a, b = (moments(data[label], occupied) for label in ("A", "B"))
    return {"A": a, "B": b, "A_minus_B": {k: a[k] - b[k] for k in a}}


def stripe(data):
    require(isinstance(data, dict) and set(data) == {"span_um", "connected_um"},
            "expected span_um and connected_um")
    span = data["span_um"]
    require(isinstance(span, list) and len(span) == 2, "expected [start,end]")
    lo, hi = map(number, span)
    require(lo < hi, "span must increase")
    points = data["connected_um"]
    if points is None:
        return {"status": "UNKNOWN"}
    require(isinstance(points, list), "connected_um must be an array or null")
    if not points:
        return {"status": "NO_TRANSFER"}
    p = sorted(map(number, points))
    require(lo <= p[0] and p[-1] <= hi and len(set(p)) == len(p),
            "out-of-span or repeated transfer position")
    gaps = [(b-a, a+(b-a)/2) for a, b in zip(p, p[1:])]
    candidates = [(p[0]-lo, lo), (hi-p[-1], hi)] + [(g/2, x) for g, x in gaps]
    distance = max(d for d, x in candidates)
    return {"status": "MEASURED", "positions": len(p),
            "end_gaps_um": [p[0]-lo, hi-p[-1]],
            "max_internal_gap_um": max((g for g, x in gaps), default=None),
            "worst_distance_um": distance,
            "worst_at_um": sorted(x for d, x in candidates if d == distance)}


def screen(data):
    handlers = {"pairs": pair, "stripes": stripe}
    require(isinstance(data, dict) and data and data.keys() <= handlers.keys(),
            "expected pairs or stripes")
    out = {"scope": "GEOMETRY_ONLY", "pairs": {}, "stripes": {}}
    for section, cases in data.items():
        require(isinstance(cases, dict) and cases, f"empty or invalid {section}")
        for name, case in cases.items():
            try:
                out[section][name] = handlers[section](case)
            except ValueError as exc:
                raise ValueError(f"{section}.{name}: {exc}") from exc
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    try:
        raw = args.input.read_bytes()
        out = screen(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_keys))
        out["input_sha256"] = hashlib.sha256(raw).hexdigest()
        result = json.dumps(out, allow_nan=False, indent=2)
        args.out.mkdir(parents=True, exist_ok=False)
        path = args.out / "groups.json"
        path.write_text(result + "\n", encoding="utf-8")
        print(path)
        return int(any(s["status"] != "MEASURED" for s in out["stripes"].values()))
    except (OSError, ValueError, OverflowError) as exc:
        print(f"group_audit: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
