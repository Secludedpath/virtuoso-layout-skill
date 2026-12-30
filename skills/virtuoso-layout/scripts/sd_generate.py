"""Generate and compare physically different, symmetric contacted MOS row candidates."""
from collections import Counter
from copy import deepcopy
from itertools import product
import diffusion_share
import sd_priority
from ir_verify import via_landings, contains
from layout_ir import digest, metal
from plan_source import need, text
from share_electrical import _expected_vias, _m1_components, _covers


def landing(columns, count, pitch, grid):
    """Return the centered cut abscissae for a one-row collector, in integer DBU."""
    need(isinstance(columns, list) and len(columns) in (1, 2)
         and all(type(x) is int for x in columns) and columns == sorted(set(columns)),
         "CONTACT_COLUMNS")
    need(all(type(x) is int and x > 0 for x in (count, pitch, grid)), "CUT_RULES")
    mid2 = columns[0] + columns[-1]
    coords = [mid2 + (2*i+1-count)*pitch for i in range(count)]
    need(all(x % (2*grid) == 0 for x in coords), "VIA_CENTER_OFF_GRID")
    return [x//2 for x in coords]


def measure(ir, plan, columns, count):
    """Recover contacts, cut ownership, M1 merge and common M2 rail from actual trial IR."""
    rows = ir["diffusion_rows"]
    gate = diffusion_share.check(rows, ir, plan)
    need(gate["status"] == "PASS", "ROW "+str(gate["issues"]))
    cuts = _expected_vias(ir)
    components = _m1_components(ir, cuts)
    m2 = [(s["net"], metal(s)) for s in ir["segments"] if s["layer"] == "M2"]
    rule = ir["rules"]["vias"]["M1:M2"]
    need(all(v["size"] == rule["size"] for v in ir["vias"]
             if (v["lower"],v["upper"]) == ("M1","M2")), "CUT_SIZE")
    seen, seams = set(), {}
    for row in rows["rows"]:
        units = row["units"]
        slots = []
        for i,(a,b) in enumerate(zip(units, units[1:]),1):
            left,right = a["right"],b["left"]
            if left["net"] != right["net"]:
                continue
            net = left["net"]
            name = row["id"].lower()+"."+str(i)
            need(name not in seams and a["od"][2] >= b["od"][0], "UNSHARED_EDGE "+name)
            cont = set(map(tuple,left["contacts"]+right["contacts"]))
            by_x = Counter(x for x,y in cont)
            xs = sorted(by_x)
            need(len(xs) == columns, "COLUMN_VARIANT "+name)
            intended = landing(xs,count,rule["pitch"],ir["grid"])
            # Restrict to this inter-gate interval and the row's M1 island.
            islands = [g for g in components[net] if all(_covers(g,*pt) for pt in cont)]
            need(len(islands) == 1, "M1_CONTACT_OPEN "+name)
            points = sorted((x,y) for x,y in islands[0]["via"]
                            if a["gates"][-1] < x < b["gates"][0])
            need([x for x,y in points] == intended and len({y for x,y in points}) == 1,
                 "CUT_VARIANT "+name)
            pads = []
            for x,y in points:
                need((x,y) not in seen, "CUT_REUSE")
                seen.add((x,y))
                via = dict(net=net,lower="M1",upper="M2",size=rule["size"],xy=[x,y])
                boxes = via_landings(ir,via)
                need("M2" in boxes, "CUT_GEOMETRY")
                pads.append(boxes["M2"])
            need(any(n == net and all(contains(rect,p) for p in pads) for n,rect in m2),
                 "NO_COMMON_RAIL "+name)
            geom = dict(net=net,continuous_od=True,same_domain=True,same_m1=True,same_m2=True,
                        cont_count=len(cont),cont_columns=len(xs),contacts=[by_x[x] for x in xs],
                        via12=[len(points)],via12_count=len(points),probe=row["probe_sha256"],
                        via12_xy=[list(p) for p in points],cont_xy=[list(p) for p in sorted(cont)])
            seams[name] = dict(units=[a["id"],b["id"]],
                 endpoints=[a["device"]+"."+left["pin"],b["device"]+"."+right["pin"]],
                 geometry=geom)
            slots.append((cont,set(points)))
        if row["match"] and slots:
            axis2 = units[0]["gates"][0]+units[-1]["gates"][-1]
            for a,b in zip(slots,reversed(slots)):
                for ca,cb in zip(a,b):
                    need({(axis2-x,y) for x,y in ca} == cb, "ASYMMETRIC_LANDING "+row["id"])
    need(seams, "NO_SHARED_SEAMS")
    return seams


def decide(trials, *, allow_geometry_trial=False):
    """A row-wide variant must be eligible at every affected seam and every corner."""
    need(trials and type(allow_geometry_trial) is bool, "TRIAL_MODE")
    names = set(next(iter(trials.values()))["candidates"])
    need(names and all(set(t["candidates"]) == names for t in trials.values()), "VARIANT_COVERAGE")
    results = {}
    for name in sorted(names):
        issues, gaps, ranks, counts, caps, drops = [], [], [], [], [], []
        for key,t in trials.items():
            item = t["candidates"][name]
            payload = {k:v for k,v in t.items() if k != "plan"}
            check = sd_priority.check(dict(payload, candidates={name:item}, selected=name),t["plan"])
            need(name in check["candidates"], "INVALID_TRIAL "+key+" "+str(check["issues"]))
            c = check["candidates"][name]
            need(not any(msg.startswith("INVALID") for msg in check["issues"]), "INVALID_TRIAL "+key)
            issues += [key+"/"+v for v in c["issues"]]
            gaps += [key+"/"+v for v in sorted(set(c["unknown"]))]
            ranks.append(sd_priority.ORDER.index(c["local"]))
            counts.append(item["via12_count"])
            if item.get("C_fF") is not None:
                caps.append(item["C_fF"])
            if c.get("drop_uV") is not None:
                drops.append(c["drop_uV"])
            # A known PDK minimum still applies without any operating currents.
            for k,available in (("min_cont", item["cont_count"]),("min_via12",item["via12_count"])):
                floor=t["limits"].get(k)
                if floor is not None:
                    need(type(floor) is int and floor > 0, "INVALID_"+k)
                    if available < floor:
                        issues.append(key+"/"+k)
            if not text(t.get("condition")):
                gaps.append(key+"/condition")
            if any(not text(item.get(k)) for k in ("probe","evidence","m1_limit")):
                issues.append(key+"/MISSING_GEOMETRY_EVIDENCE")
            if c["local"] not in ("OD_SINGLE","OD_DUAL_M1"):
                issues.append(key+"/UNSUPPORTED_JOIN")
            if check["topology"]["mixed_sd"] and not text(item.get("sd_approval")):
                issues.append(key+"/MIXED_SD_APPROVAL")
        score=[max(ranks),sum(counts),max(drops,default=None),max(caps,default=None)]
        results[name]=dict(issues=issues,unknown=gaps,score=score)
    clean = [n for n,c in results.items() if not c["issues"] and not c["unknown"]]
    pool = clean or ([n for n,c in results.items() if not c["issues"]] if allow_geometry_trial else [])
    def order(n):
        return (*[float("inf") if x is None else x for x in results[n]["score"]],n)
    chosen = min(pool,key=order) if pool else None
    return dict(chosen=chosen,options=results,signoff=False,release="HOLD",
                status="PASS" if clean else "UNKNOWN" if any(not r["issues"] for r in results.values()) else "FAIL",
                mode="RATED" if clean else "GEOMETRY_TRIAL" if chosen else "BLOCKED")


def generate(build, evidence, *, column_options=(1,2), via_options=(1,2),
             allow_geometry_trial=False):
    """Build all site variants, score their IR, return only the selected physical artifact for emission.

    build(columns, count) -> dict(ir=..., plan=..., ...). evidence(name, seam, artifact)
    returns (common limits and currents, candidate measurements). The site owns native PCells.
    """
    pool, trials, rejected = {}, {}, {}
    reference = None
    for columns,count in product(column_options,via_options):
        need(type(columns) is int and columns in (1,2) and type(count) is int and count>0,"BAD_VARIANT")
        name = f"c{columns}v{count}"
        need(name not in pool and name not in rejected, "DUPLICATE_VARIANT")
        try:
            artifact = deepcopy(build(columns,count))
            ir,plan = artifact["ir"],artifact["plan"]
            need(digest(plan)==ir["plan_sha256"],"PLAN_BINDING")
            need("sd_selection" not in ir and "sd_priority" not in ir,"PRESELECTED_LAYOUT")
            seams = measure(ir,plan,columns,count)
            need(bool(seams), "EMPTY_SEAM_INVENTORY")
            for seam in seams.values():
                g = seam["geometry"]
                need(g["cont_columns"] == columns and g["via12_count"] == count,
                     "BUILDER_IGNORED_RECIPE")
        except ValueError as exc:
            rejected[name] = str(exc)
            continue
        signature=digest([plan,{k:[s["units"],s["endpoints"]] for k,s in seams.items()}])
        if reference is None:
            reference=signature
        need(signature==reference, "CANDIDATE_INTERFACE_CHANGED")
        for key,seam in seams.items():
            common,metrics = evidence(key,deepcopy(seam),artifact)
            need(set(common) <= {"limits","condition","access","left_uA","right_uA"}
                 and set(metrics) <= {"m1_limit","extra_via_reason","capacity_uA","collector_uA",
                                     "sd_approval",*sd_priority.METRICS},"EVIDENCE_FIELDS")
            base = dict(version=1,units=seam["units"],endpoints=seam["endpoints"],
                        plan_sha256=digest(plan),**common)
            row = trials.setdefault(key, dict(base,plan=plan,candidates={}))
            need(all(row.get(k) == base.get(k) for k in (set(row)|set(base))-{"candidates","plan"}),
                 "INCONSISTENT_CONDITIONS")
            row["candidates"][name] = dict(seam["geometry"],evidence=digest(ir),**metrics)
        pool[name]=artifact
    need(pool, "ALL_GEOMETRIES_BLOCKED "+str(rejected))
    decision=decide(trials,allow_geometry_trial=allow_geometry_trial)
    decision["geometry_rejections"]=rejected
    chosen=decision["chosen"]
    if not chosen:
        return None,decision
    result=pool[chosen]
    ir=result["ir"]
    for t in trials.values():
        t.pop("plan")
        t["selected"]=chosen
    ir["sd_priority"]=trials
    ir["sd_selection"]=dict(chosen=chosen,mode=decision["mode"],trial_sha256=digest(trials))
    verify_choice(ir, result["plan"])
    return result,decision


def verify_choice(ir, plan):
    """Recompute automatic choice and bind the pre-emission geometry to its frozen record."""
    binding = ir["sd_selection"]
    trials = ir["sd_priority"]
    need(digest(trials)==binding["trial_sha256"], "STALE_SD_TRIALS")
    decision = decide({k:dict(t,plan=plan) for k,t in trials.items()},
                      allow_geometry_trial=binding["mode"]=="GEOMETRY_TRIAL")
    chosen = decision["chosen"]
    need(chosen and chosen==binding["chosen"] and binding["mode"]==decision["mode"],
         "SD_CHOICE_DRIFT")
    fingerprint = digest({k:v for k,v in ir.items() if k not in ("sd_selection","sd_priority")})
    for trial in trials.values():
        need(trial["selected"]==chosen and trial["candidates"][chosen]["evidence"]==fingerprint,
             "SD_GEOMETRY_DRIFT")
    return decision["status"]
