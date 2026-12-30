"""Offline MOS layout flow. Build or independently replay a candidate package."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import early_rc
import footprints as measured
import ir_gds
import ir_review
import ir_verify
import layout_ir
import ota_plan
import plan_gate
from layout_ir import digest
from plan_source import constraints, loads, need, scalar


def save(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")


def alternatives(plan, auto, native=False):
    """Each counterfactual plan gets a fresh hash and its own gate check."""
    chosen = next(a for a in plan["alternatives"] if a["chosen"])
    yield chosen["name"], plan, "fixed"
    for alt in plan["alternatives"]:
        if alt["chosen"]:
            continue
        other = deepcopy(plan)
        other["blocks"] = alt["blocks"]
        for trial in other["alternatives"]:
            if trial["chosen"]:
                trial.update(chosen=False, blocks=plan["blocks"], rejected_because="Original baseline")
            elif trial["name"] == alt["name"]:
                trial.update(chosen=True)
                trial.pop("rejected_because", None)
        yield alt["name"], other, "fixed"
    if native and auto:
        control = deepcopy(plan)
        for spec in control["nets"].values():
            spec["local_links"] = False
        next(a for a in control["alternatives"] if a["chosen"])["name"] = "all_drops"
        yield "all_drops", control, "fixed"
    elif auto:
        # Separate study, never silently edit a supplied plan or an ordered array.
        tighter = deepcopy(plan)
        for group in tighter["match"].values():
            group["pitch_um"] = [3, 3]
        next(a for a in tighter["alternatives"] if a["chosen"])["name"] = "tight"
        yield "tight", tighter, "fixed"
        ordered = deepcopy(tighter)
        next(a for a in ordered["alternatives"] if a["chosen"])["name"] = "ordered"
        yield "ordered", ordered, "few_crossings"


def draft(raw, top, policy, models, supplied=None, footprints=None):
    ref = constraints(raw,top,policy)
    mirror = footprints is not None and len(ref["devices"]) == 2
    roles = measured.mirror(ref,models) if mirror else ota_plan.recognize(ref,models)
    for uid,d in ref["devices"].items():
        if d["model"] in policy.get("total_width_models", []):
            need(scalar(d["params"].get("nf","1")) == 1, f"{uid}: total width with nf unsupported")
    plan = supplied
    if plan is None:
        if mirror:
            plan = measured.fit(measured.mirror_plan(ref,roles),roles,footprints)
        else:
            plan = ota_plan.make_plan(ref,models,footprints)
    if footprints is not None:
        measured.resolve(plan,footprints)
    gates = plan_gate.check(plan, ref)
    need(not gates["first_blocked_gate"], f"planning blocked {gates['issues']} {gates['unknown']}")
    return ref,roles,plan


def calculate(plan, roles, models, name, model, output_side, records, strategy="fixed", footprints=None):
    placed = layout_ir.place(plan, roles, models, name, footprints)
    ir = layout_ir.route(placed, roles, output_side, strategy)
    # Estimate the network before committing any geometry. A failed budget prevents export.
    rc = early_rc.estimate(ir, plan, model)
    rc.update(ir_sha256=digest(ir), model_sha256=digest(model))
    check = ir_verify.verify(ir,plan,records)
    return ir,rc,check


def metrics(ir, check, rc):
    lengths = check["branches"]
    nets = {n:sum(lengths[s["id"]] for s in ir["segments"] if s["net"] == n)
            for n in rc["nets"]}
    return dict(ir_sha256=digest(ir), geometry=check["status"], rc=rc["status"],
                wire_um=sum(lengths.values())/ir["dbu_per_um"],
                lengths_um={n:v/ir["dbu_per_um"] for n,v in nets.items()},
                vias=len(ir["vias"]), units=len(ir["instances"]), terminals=len(ir["terminals"]),
                repack=len(check["repack"]), nets=len(nets),
                clearance="REVIEW" if check["repack"] else "CHECKED",
                packing={k:v["status"] for k,v in check["packing"].items()},
                crossings_for_review=len(check["interactions"]["crossings"]),
                parallel_for_review=len(check["interactions"]["close_parallel"]))


def write_or_check(folder, filename, value, reviewing, issues):
    if reviewing:
        issues.extend(ir_review.read_stage(folder,filename,value))
    else:
        save(folder/filename,value)



def regressions(before, after):
    """Per-item regressions against the frozen first trial, not a net score."""
    changes = {}
    def track(name, a, b):
        if a is None or b is None:
            return
        if b > a + 1e-12:
            changes[name] = dict(baseline=a, candidate=b, delta=b-a)
    for name,row in before["nets"].items():
        other = after["nets"][name]
        for metric in ("length_um","R_ohm","C_fF","drop_mV","ground_fF","loop_drop_mV","error_uV"):
            track(f"{name}/{metric}",row.get(metric),other.get(metric))
        a,b = row["coupling_fF"],other["coupling_fF"]
        for neighbor in sorted(a.keys() | b.keys()):
            track(f"{name}/coupling_fF/{neighbor}",a.get(neighbor,0),b.get(neighbor,0))
    for name,row in before["pairs"].items():
        other = after["pairs"][name]
        for metric in ("delta_R_ohm","delta_C_fF","delta_ground_fF","delta_drop_mV"):
            track(f"{name}/{metric}",row[metric],other[metric])
        a,b = row["delta_neighbor_fF"],other["delta_neighbor_fF"]
        for neighbor in sorted(a.keys() | b.keys()):
            track(f"{name}/delta_neighbor_fF/{neighbor}",a.get(neighbor,0),b.get(neighbor,0))
    return changes


def run(folder, raw, top, policy=None, models=None, supplied=None, model=None,
        output_side="right", reviewing=False, packing_records=None, parent=None,
        observation=None, archive=None, footprints=None):
    """Recalculate rather than trust any previous PASS flag or stale plan."""
    if models is None:
        models = {"N":"n","P":"p"}
    if policy is None:
        policy = {}
    if model is None:
        model = {}
    if packing_records is None:
        packing_records = {}
    if parent is not None:
        need(isinstance(parent,dict) and set(parent) == {"orient","origin"}, "invalid parent contract")
    need(all(isinstance(x,dict) for x in (models,policy,model,packing_records)), "expected objects")
    need(reviewing or (observation is None and archive is None), "observations are for review only")
    need((observation is None) == (archive is None), "supply both readback and OA bytes")
    ref,roles,plan = draft(raw,top,policy,models,supplied,footprints)
    if not reviewing:
        folder.mkdir(parents=True,exist_ok=False)
    need(folder.is_dir(), "missing package")
    issues = []
    variants = list(alternatives(plan, supplied is None, footprints is not None))
    need(set(packing_records) <= {v[0] for v in variants}, "unknown packing candidate")
    inputs = dict(source=ref["schematic"], plan_sha256=digest(plan), models_sha256=digest(models),
                  rc_sha256=digest(model), output_side=output_side, packing_sha256=digest(packing_records),
                  parent=parent, candidates=[name for name,_,_ in variants])
    if footprints is not None:
        inputs["footprints_sha256"] = digest(footprints)
    write_or_check(folder, "inputs.json", inputs, reviewing, issues)
    results = []
    baseline_ports = baseline_rc = None
    readback = None
    for i,(name,current,strategy) in enumerate(variants):
        dest = folder/f"c{i:02d}"
        if not reviewing:
            dest.mkdir()
        status = dict(name=name, strategy=strategy, folder=dest.name, chosen=i==0, plan_sha256=digest(current))
        results.append(status)
        def emit(file,data):
            write_or_check(dest,file,data,reviewing,issues)
        emit("plan.json", current)
        gates = plan_gate.check(current,ref)
        emit("gates.json",gates)
        if gates["first_blocked_gate"]:
            status.update(status="BLOCKED", reason=gates["first_blocked_gate"])
            continue
        try:
            ir,rc,geometry = calculate(current,roles,models,name,model,output_side,
                                       packing_records.get(name,{}),strategy,footprints)
        except ValueError as exc:
            status.update(status="BLOCKED",reason=str(exc))
            continue
        if parent is not None:
            status["parent_ports"] = ir_review.transformed_ports(ir["ports"],parent["orient"],
                                                                 parent["origin"])
        if i == 0:
            baseline_ports = ir["ports"]
            baseline_rc = rc
            if observation is not None:
                readback = ir_review.compare_observation(ir,observation,archive,parent)
                issues.extend(readback)
        elif baseline_ports is not None:
            need(ir["ports"] == baseline_ports, "port conditions changed across trials")
        if baseline_rc is not None and rc["status"] != "FAIL" and baseline_rc["status"] != "FAIL":
            delta = regressions(baseline_rc,rc)
            status["worsened"] = sorted(delta)
            emit("changes.json",dict(baseline=baseline_rc["ir_sha256"], candidate=digest(ir),
                                     increases=delta))
            if footprints is not None and supplied is None and name=="all_drops":
                increases = regressions(rc,baseline_rc)
                emit("local-links.json",dict(reference=digest(ir),candidate=baseline_rc["ir_sha256"],
                     increases=increases, rc_complete=rc["status"]==baseline_rc["status"]=="PASS"))
                results[0]["increases_vs_all_drops"] = sorted(increases)
                if increases and results[0].get("hold") and "REVIEW_INCREASES" not in results[0]["hold"]:
                    results[0]["hold"].append("REVIEW_INCREASES")
        emit("ir.json",ir)
        emit("geometry.json",geometry)
        emit("estimate.json",rc)
        status.update(metrics(ir,geometry,rc))
        if geometry["issues"] or rc["status"] == "FAIL":
            status.update(status="BLOCKED", reason=(geometry["issues"] or rc["issues"])[0])
            continue
        gds = dest/"synthetic.gds"
        if not reviewing:
            import ir_preview
            ir_gds.export(ir,gds)
            ir_preview.write(ir,dest/"preview.svg")
        actual = ir_gds.compare(ir,gds)
        emit("readback.json",actual)
        if actual["status"] != "PASS":
            issues.extend(f"{name}: {msg}" for msg in actual["issues"])
        status.update(status=actual["status"], gds_sha256=actual.get("sha256"),
                      hold=(["SYNTHETIC_ONLY"] if footprints is None else ["NATIVE_NOT_RUN","COLLECTOR_DISTANCE_UNVERIFIED"]) + (["REPACK"] if geometry["repack"] else [])
                      + (["CROSSINGS"] if status["crossings_for_review"] else [])
                      + (["CLOSE_PARALLEL"] if status["parallel_for_review"] else [])
                      + (["RC_UNKNOWN"] if rc["status"] == "UNKNOWN" else [])
                      + (["REVIEW_INCREASES"] if status.get("worsened") else []))
    # Rank only exportable comparable trials. Do not select on a weighted score.
    eligible = [r for r in results if r["status"] == "PASS" and r["rc"] == "PASS"]
    best = min(eligible, key=lambda r:(r["wire_um"],r["vias"],r["crossings_for_review"])) if eligible else None
    summary = dict(scope="SYNTHETIC_ONLY" if footprints is None else "NATIVE_CANDIDATE",
                   inputs_sha256=digest(inputs), roles=roles, trials=results,
                   shortest_within_example_budgets=best["name"] if best else None,
                   release="HOLD", signoff=False, native="NOT_RUN", extraction="NOT_RUN")
    write_or_check(folder,"summary.json",summary,reviewing,issues)
    if results[0]["status"] != "PASS":
        issues.insert(0, "selected candidate blocked: "+str(results[0].get("reason","readback")))
    if reviewing and issues:
        summary["shortest_within_example_budgets"] = None
    return dict(summary, status="FAIL" if issues else "PASS", issues=issues,
                first_issue=issues[0] if issues else None,
                normalized_observation="NOT_CHECKED" if readback is None else "FAIL" if readback else "MATCH",
                mode="REVIEW" if reviewing else "BUILD")


def review_frozen(folder, expected_hash, raw, top, policy, observation, archive, parent=None):
    """Reconcile a site-generated MOS IR with a saved view, without authorizing export."""
    need(expected_hash and observation and archive, "require pinned IR, observation and saved OA")
    ir = loads((folder/"ir.json").read_bytes())
    plan = loads((folder/"plan.json").read_bytes())
    need(digest(ir) == expected_hash, "changed frozen IR")
    need(ir["scope"] == "NATIVE_CANDIDATE" and ir["ir_version"] == 1 and ir["top"] == top,
         "expected native IR for the requested top")
    need(ir["plan_sha256"] == digest(plan), "changed frozen plan")
    ref = constraints(raw, top, policy)
    need(ref["schematic"] == plan["schematic"], "source or intent changed")
    gates = plan_gate.check(plan, ref)
    need(not gates["first_blocked_gate"], "blocked plan")
    if parent is not None:
        need(set(parent) == {"orient","origin"}, "invalid parent contract")
    # Tied dummy PCells are physical devices. Account for each in the frozen
    # edge inventory and the independent OA measurement, never as source fingers.
    sharing = None
    if "diffusion_rows" in ir or any("dummy" in u for u in ir["instances"].values()):
        import diffusion_share
        need("diffusion_rows" in ir, "missing frozen diffusion rows")
        sharing = diffusion_share.check(ir["diffusion_rows"],ir,plan)
        need(sharing["status"] == "PASS", f"diffusion rows blocked: {sharing['issues']}")
    # A site may group equal fingers in one instance. Require per-finger W and
    # the exact logical multiplier, model and four terminal nets for every group.
    counts = dict.fromkeys(ref["devices"], 0)
    for uid, unit in ir["instances"].items():
        if unit.get("dummy") is True:
            continue
        name, params = unit["device"], unit["resolved_params"]
        dev = ref["devices"][name]
        need(dev["kind"] == "M" and unit["model"] == dev["model"] and unit["pins"] == dev["pins"],
             f"{uid}: source device mismatch")
        need(all(type(params[k]) is int and params[k] > 0 for k in ("nf","m")),
             f"{uid}: invalid multiplicity")
        need(all(scalar(str(params[k])) == scalar(dev["params"][k]) > 0 for k in ("w","l")),
             f"{uid}: source dimensions mismatch")
        counts[name] += params["nf"] * params["m"]
    need(counts == {name:d["units"] for name,d in ref["devices"].items()}, "source unit counts changed")
    need(set(ir["ports"]) == set(ref["schematic"]["ports"]) and
         all(p["net"] == name for name,p in ir["ports"].items()), "source ports changed")
    need(ir["segments"] and ir["terminals"], "missing routes or windows")
    issues = ir_review.compare_observation(ir, observation, archive, parent)
    oa_status = "DIFFERENT" if issues else "MATCH"
    priority = None
    if "sd_selection" in ir:
        import sd_generate
        sd_generate.verify_choice(ir,plan)
    if "sd_priority" in ir or "sd_priority" in observation:
        import sd_priority
        need(sharing is not None, "missing frozen diffusion rows for SD priority")
        priority = sd_priority.review_rows(ir, plan, observation.get("sd_priority"))
        issues.extend("SD_PRIORITY "+msg for msg in priority["issues"])
    status = "FAIL" if issues else priority["status"] if priority is not None else "PASS"
    return dict(status=status, issues=issues, scope="FROZEN_OA_COMPARISON",
                observation=oa_status, ir_sha256=expected_hash,
                oa_sha256=digest(archive), gates=gates["gates"], geometry_replayed=False,
                extraction="NOT_CHECKED", release="HOLD", signoff=False,
                **({"sd_priority":priority} if priority is not None else {}),
                **({"diffusion_rows":sharing} if sharing is not None else {}))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["build","review"])
    parser.add_argument("--cdl",type=Path,required=True)
    parser.add_argument("--top",required=True)
    parser.add_argument("--run",type=Path,required=True,help="fresh output for build, existing for review")
    for key in ("intent","models","plan","rc","packing","parent","observation","oa","footprints"):
        parser.add_argument("--"+key,type=Path)
    parser.add_argument("--output-side",choices=["left","right"])
    parser.add_argument("--frozen-ir-sha256", help="review only, pinned site IR in --run with plan.json")
    args = parser.parse_args(argv)
    def read(path):
        if path is None:
            return None
        value = loads(path.read_bytes())
        need(isinstance(value,dict), f"expected JSON object: {path}")
        return value
    try:
        if args.frozen_ir_sha256 is not None:
            need(args.mode == "review" and args.observation and args.oa, "frozen review needs --observation and --oa")
            need(not any((args.plan,args.models,args.rc,args.packing,args.footprints,args.output_side)),
                 "do not mix frozen comparison with generator options")
            report = review_frozen(args.run,args.frozen_ir_sha256,args.cdl.read_bytes(),args.top,
                                   read(args.intent) or {},read(args.observation),args.oa.read_bytes(),read(args.parent))
        else:
            report = run(args.run,args.cdl.read_bytes(),args.top,read(args.intent),read(args.models),
                         read(args.plan),read(args.rc),args.output_side or "right",args.mode=="review",
                         read(args.packing), read(args.parent), read(args.observation),
                         args.oa.read_bytes() if args.oa else None, read(args.footprints))
        print(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False))
        return int(report["status"] != "PASS")
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError,
            OSError,RuntimeError) as exc:
        print(json.dumps(dict(status="ERROR",reason=str(exc)),ensure_ascii=False),file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
