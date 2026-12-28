"""Run synthetic planning and routing checks. Never opens an EDA session."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import group_audit
import plan_gate
import plan_source
import route_screen

EXAMPLES = Path(__file__).resolve().parents[1] / "assets" / "examples"


def run():
    cases = []
    diagrams = {}

    def record(suite, name, actual, expected):
        cases.append(dict(suite=suite, case=name, actual=actual, expected=expected,
                          passed=actual == expected))

    def routing(suite, name, data, expected):
        result = route_screen.check(data)
        codes = sorted({issue[0] for issue in result["issues"]})
        if result["unknown"]:
            codes.append("UNKNOWN")
        record(suite, name, codes, expected)
        diagrams[name] = route_screen.plot(data, result)

    # A ground rail may be electrically connected while crossing an unrelated FET.
    board = dict(frame=[0, 0, 100, 60], cores={"power_fet": [55, 10, 95, 50]},
                 layers={"VSS": ["M1", "M2"]}, routes=[["VSS", "M2", [3, 26, 50, 30]]])
    routing("devices", "short_rail", board, [])
    board["routes"][0][2][2] = 90
    routing("devices", "crossing_rail", board, ["CROSS"])
    for label, taps, worst in (("single_tap", [0], 16), ("distributed", [2, 6, 10, 14], 2)):
        result = group_audit.stripe({"span_um": [0, 16], "connected_um": taps})
        record("devices", label, result["worst_distance_um"], worst)

    raw = (EXAMPLES / "ota5.cdl.example").read_bytes()
    reference = plan_source.constraints(raw, "OTA5")
    plan = plan_source.loads((EXAMPLES / "ota5.json.example").read_bytes())
    record("ota", "source_inventory",
           [len(reference["devices"]), len(reference["nets"]), sorted(reference["match"])],
           [5, 8, ["mirror:M3|M4", "pair:M1|M2"]])

    def first(candidate):
        return plan_gate.check(candidate, reference)["first_blocked_gate"]

    record("ota", "complete", first(plan), None)
    for key, field, gate in (("nets", "T", "G0"), ("channels", "inputs", "G1"),
                             ("blocks", "tail", "G2"), ("match", "pair:M1|M2", "G3"),
                             ("collect", "M4.D", "G3")):
        bad = deepcopy(plan)
        del bad[key][field]
        record("ota", "missing_" + key, first(bad), gate)
    bad = deepcopy(plan)
    bad["match"]["pair:M1|M2"]["rows"] = ["AABBBBAA"]
    record("ota", "equal_center_unequal_spread", first(bad), "G3")

    # Generic amplifier, pass bank and divider with two authorized landing pads.
    macro = dict(frame=[0, 0, 160, 100],
                 cores={"amp": [5, 20, 55, 85], "pass": [105, 20, 155, 85],
                        "divider": [68, 5, 92, 42]},
                 layers={"drive": ["M1", "M2"]},
                 windows=[["amp", "drive", "M2", [50, 55, 55, 59]],
                          ["pass", "drive", "M2", [105, 55, 110, 59]]],
                 routes=[["drive", "M2", [50, 55, 110, 59]]])
    routing("ldo", "macro_escape", macro, [])
    macro["routes"][0][2][0] -= 1
    routing("ldo", "outside_pin", macro, ["CROSS"])
    macro["routes"] = [["drive", "M3", [60, 25, 100, 29]]]
    routing("ldo", "upper_layer_shortcut", macro, ["CROSS", "LAYER"])
    return dict(scope="SYNTHETIC_OFFLINE", passed=all(c["passed"] for c in cases),
                source_sha256=hashlib.sha256(raw).hexdigest(), cases=cases), diagrams


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="optional fresh directory for JSON and SVG")
    args = parser.parse_args()
    try:
        result, drawings = run()
        if args.out:
            args.out.mkdir(parents=True, exist_ok=False)
            for name, svg in drawings.items():
                (args.out / (name + ".svg")).write_text(svg, encoding="utf-8")
            (args.out / "results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"input error: {exc}", file=sys.stderr)
        return 2
    for row in result["cases"]:
        print("PASS" if row["passed"] else "FAIL", row["suite"], row["case"], row["actual"])
    return int(not result["passed"])


if __name__ == "__main__":
    sys.exit(main())
