"""Run synthetic planning and routing checks. Never opens an EDA session."""
import argparse
from copy import deepcopy
import hashlib
import tempfile
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import group_audit
import plan_gate
import plan_source
import route_screen
import route_choice
import packing
import early_rc
import ir_gds
import ir_verify
import layout_ir
import ota_plan
import sd_priority
import sd_generate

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
    geometry = plan_source.loads((EXAMPLES / "route-choice.json.example").read_bytes())
    channel = geometry["gaps"]["input_load"]
    branch = geometry["branches"]["DRIVE"]
    record("spacing", "via_section", route_choice.gap(channel)["required"], 19)
    channel["edges"][1][1] += 8
    record("spacing", "unneeded_track", route_choice.gap(channel)["state"], "REPACK")
    record("spacing", "short_bridge", route_choice.choose(branch)["recommended"], "short")
    branch["neighbors"]["bias"]["allow_cross"] = False
    record("spacing", "deny_cross", route_choice.choose(branch)["recommended"], "side")
    branch["neighbors"]["bias"].update(box=[10, 5, 70, 9], layer="M2")
    result = route_choice.choose(branch)
    record("spacing", "long_parallel", result["candidates"]["short"]["issues"],
           ["PARALLEL:bias"])
    layouts = plan_source.loads((EXAMPLES / "packing.json.example").read_bytes())
    scores = packing.compare(layouts)["candidates"]
    record("packing", "mixed_heights", scores["row"]["height_action"], "STACK")
    record("packing", "matrix_area", scores["matrix"]["area"], 240)
    layouts["candidates"]["matrix"]["C"][1] = 14
    narrow = packing.compare(layouts)["candidates"]["matrix"]
    record("packing", "narrow_but_tall", narrow["narrower_without_saving"], True)
    del layouts["candidates"]["stack"]
    record("packing", "missing_trial", packing.compare(layouts)["missing"], ["stack"])

    evidence = plan_source.loads((EXAMPLES / "sd-priority.json.example").read_bytes())
    record("sd", "centred_collector", sd_generate.landing([90,110],1,20,5), [100])
    record("sd", "redundant_cuts", sd_generate.landing([100],2,20,5), [90,110])
    test = deepcopy(evidence)
    test["plan"] = plan
    test.pop("selected")
    test["candidates"] = {k:test["candidates"][k] for k in ("single","dual")}
    record("sd", "choose_before_emission", sd_generate.decide({"pair":test})["chosen"], "dual")
    test["limits"]["via12_uA"] = None
    record("sd", "block_unrated", sd_generate.decide({"pair":test})["chosen"], None)
    trial = sd_priority.check(evidence, plan)
    record("sd", "dual_local_merge", trial["recommended"], "dual")
    record("sd", "shared_column_overload", trial["candidates"]["single"]["issues"], ["CONT_EM"])
    record("sd", "two_columns_one_via", trial["candidates"]["dual"]["minimum"]["via12"], [1])
    bad = deepcopy(evidence)
    bad["selected"] = "split"
    record("sd", "premature_m2", sd_priority.check(bad, plan)["issues"], ["PRIORITY_BYPASS"])
    bad = deepcopy(evidence)
    bad["endpoints"] = ["M1.D", "M2.D"]
    record("sd", "different_drains", sd_priority.check(bad, plan)["status"], "FAIL")
    bad = deepcopy(evidence)
    bad["limits"]["via12_uA"] = None
    record("sd", "unknown_rating", sd_priority.check(bad, plan)["status"], "UNKNOWN")
    bad = deepcopy(evidence)
    bad["limits"]["cont_uA"] = 50
    bad.pop("selected")
    record("sd", "single_sufficient", sd_priority.check(bad, plan)["recommended"], "single")
    bad = deepcopy(evidence)
    bad["limits"]["via12_uA"] = 60
    bad.pop("selected")
    record("sd", "fallback_no_via", sd_priority.check(bad, plan)["recommended"], "short")

    models = {"N":"n", "P":"p"}
    roles = ota_plan.recognize(reference, models)
    auto = ota_plan.make_plan(reference, models)
    ir = layout_ir.route(layout_ir.place(auto, roles, models, "compact"), roles)
    record("ir", "unit_topology",
           [len(ir["instances"]),len(ir["ports"]),len(ir["terminals"])], [20,6,88])
    rc_model = plan_source.loads((EXAMPLES / "early-rc.json.example").read_bytes())
    record("ir", "estimated_budget", early_rc.estimate(ir,auto,rc_model)["status"], "PASS")
    record("ir", "missing_current", early_rc.estimate(ir,auto,{})["status"], "UNKNOWN")
    record("ir", "geometry", ir_verify.verify(ir,auto)["issues"], [])
    swapped = deepcopy(ir)
    swapped["instances"]["input.0.0"]["device"] = "M2"
    swapped["instances"]["input.0.1"]["device"] = "M1"
    record("ir", "same_group_swapped", ir_verify.check_slots(swapped,auto),
           ["MEMBERS_OR_PITCH pair:M1|M2"])
    broken = deepcopy(ir)
    net = broken["vias"].pop()["net"]
    record("ir", "missing_cut", "OPEN "+net in ir_verify.continuity(broken), True)
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch)/"candidate.gds"
        ir_gds.export(ir,path)
        record("ir", "reopened_shapes", ir_gds.compare(ir,path)["status"], "PASS")
        record("ir", "stale_stream", ir_gds.compare(swapped,path)["status"], "FAIL")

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
