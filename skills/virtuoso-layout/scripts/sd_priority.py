"""Compare MOS seam options without confusing a local join with a row collector."""
import argparse
from decimal import Decimal, ROUND_CEILING
import json
from pathlib import Path
import sys

import diffusion_share
from layout_ir import digest
from plan_source import loads, need, num, scalar, text

ORDER = ("OD_ONLY", "OD_SINGLE", "OD_DUAL_M1", "SEPARATE_M1", "COLLECT_M2")
GEOMETRY = ("net", "continuous_od", "same_domain", "cont_columns", "cont_count",
            "same_m1", "same_m2", "via12_count")
METRICS = ("R_ohm", "C_fF", "delta_R_ohm", "delta_C_fF")


def topology(plan, endpoints, access):
    """Resolve two facing terminals from the whole schematic, including non-MOS loads."""
    need(access in ("normal", "tap", "separate"), "ACCESS_POLICY")
    need(isinstance(endpoints, list) and len(endpoints) == 2, "ENDPOINTS")
    pair = [e.rsplit(".", 1) for e in endpoints]
    devices = plan["devices"]
    for owner, pin in pair:
        need(pin in ("D", "S") and devices[owner]["kind"] == "M", "NOT_SD")
    (a, x), (b, y) = pair
    da, db = devices[a], devices[b]
    net = da["pins"][x]
    need(text(net) and net == db["pins"][y], "DIFFERENT_NETS")
    need(a != b or da["units"] >= 2, "SAME_UNIT")
    item = plan["nets"][net]
    refs = sorted(f"{dev}.{pin}" for dev, d in devices.items()
                  for pin, n in d["pins"].items() if n == net)
    need(refs == sorted(item["endpoints"]), "INCOMPLETE_ENDPOINTS")
    port = net in plan["schematic"]["ports"]
    single = all(d["units"] == 1 and scalar(d["params"].get("nf", "1")) == 1
                 for d in (da, db))
    mixed = x != y
    internal = (a != b and mixed and single and not port and refs == sorted(endpoints)
                and access == "normal" and item["class"] not in ("power", "ground")
                and not (net.endswith("!") or net == "0" or item.get("branches")
                         or item.get("port") or item.get("external"))
                and not any(key in endpoints or c["net"] == net
                            for key, c in plan.get("collect", {}).items()))
    compatible = (da["model"] == db["model"] and da["pins"]["B"] == db["pins"]["B"]
                  and scalar(da["params"]["l"]) == scalar(db["params"]["l"]))
    # A top pin by itself does not justify a row collector.
    units = sum(d["units"] for d in devices.values() if net in d["pins"].values())
    return dict(net=net, endpoints=endpoints, all_endpoints=refs, port=port,
                external_required=not internal, multi_unit=units > 2, mixed_sd=mixed,
                compatible=compatible, access=access, layers=item["layers"])


def classify(t, g):
    """Classify observed physical connectivity. Ratings and approval are checked separately."""
    need(t["access"] != "separate", "KEEP_SEPARATE")
    need(g["net"] == t["net"], "WRONG_NET")
    for k in ("same_domain", "continuous_od", "same_m1", "same_m2"):
        need(type(g[k]) is bool, "INVALID_"+k)
    for k in ("cont_columns", "cont_count", "via12_count"):
        need(type(g[k]) is int and g[k] >= 0, "INVALID_"+k)
    columns, count, cuts = g["cont_columns"], g["cont_count"], g["via12_count"]
    need(count >= columns and bool(count) == bool(columns), "CONTACT_COUNT")
    need(bool(cuts) == g["same_m2"], "VIA_M2_MISMATCH")
    if g["continuous_od"]:
        need(t["compatible"] and g["same_domain"], "DOMAIN_CONFLICT")
        if not columns:
            need(not t["external_required"], "EXTERNAL_ACCESS_REQUIRED")
            need(not (g["same_m1"] or g["same_m2"] or cuts), "UNEXPECTED_BREAKOUT")
            return ORDER[0]
        need(columns in (1, 2), "UNSUPPORTED_COLUMNS")
        if g["same_m1"]:
            local = ORDER[columns]
        else:
            need(columns == 2, "SINGLE_COLUMN_OPEN")
            local = ORDER[4]
    else:
        need(columns == 2, "TWO_CONTACTED_SIDES_REQUIRED")
        local = ORDER[3] if g["same_m1"] else ORDER[4]
    need("M1" in t["layers"], "UNAUTHORIZED_M1")
    if local == ORDER[4]:
        need(g["same_m2"] and cuts >= 2, "SPLIT_OPEN")
    if cuts:
        need(t["multi_unit"], "NOT_MULTI_UNIT")
        need("M2" in t["layers"], "UNAUTHORIZED_M2")
    return local


def observe(plan, endpoints, geometry, access):
    """Use on independent per-seam observations, including historical designs without budgets."""
    t = topology(plan, endpoints, access)
    local = classify(t, geometry)
    return dict(topology=t, local=local, via12_count=geometry["via12_count"],
                collector="M2" if geometry["via12_count"] else
                ("NONE" if local == ORDER[0] else "M1"),
                status="UNKNOWN", release="HOLD", signoff=False)


def _minimum(peak, rating, floor):
    # Decimal avoids rounding a value exactly on a cut boundary up by one.
    q = Decimal(str(peak)) / Decimal(str(rating))
    return max(floor, int(q.to_integral_value(rounding=ROUND_CEILING)))


def _evaluate(t, candidate, data, ir, plan):
    issues, missing = [], []
    def amount(d, k, positive=False, integer=False):
        value = d.get(k)
        if value is None:
            missing.append(k)
            return None
        need((not integer or type(value) is int) and num(value, k) >= 0
             and (not positive or value > 0), "INVALID_"+k)
        return value

    def proof(k):
        if not text(candidate.get(k)):
            missing.append(k)

    local = classify(t, candidate)
    proof("evidence")
    if candidate["continuous_od"]:
        proof("probe")
        if t["mixed_sd"]:
            proof("sd_approval")
    if local == ORDER[0]:
        if ir is None:
            missing.append("CONTACTLESS_IR")
        else:
            ids = data["units"]
            gate = diffusion_share.check(ir["diffusion_rows"], ir, plan)
            need(gate["status"] == "PASS" and any(
                seam.get("contactless_ds") and seam["units"] == ids and seam["net"] == t["net"]
                for row in gate["rows"] for seam in row["seams"]), "UNPROVEN_CONTACTLESS")
            need([ir["instances"][u]["device"] for u in ids] ==
                 [e.rsplit(".", 1)[0] for e in t["endpoints"]], "CONTACTLESS_OWNERS")
    contacts, vias = candidate["contacts"], candidate["via12"]
    for counts, count in ((contacts, "cont_count"), (vias, "via12_count")):
        need(isinstance(counts, list) and all(type(n) is int and n > 0 for n in counts)
             and sum(counts) == candidate[count], "CUT_INVENTORY_"+count)
    need(len(contacts) == candidate["cont_columns"], "COLUMN_INVENTORY")
    split = local == ORDER[4]
    if vias:
        need(len(vias) == (2 if split else 1), "VIA_GROUPS")
        proof("m1_limit")
    limits = data["limits"]
    i = [amount(data, k) for k in ("left_uA", "right_uA")]
    # Adjacent contacted fingers may supply current simultaneously. A pure series
    # island carries through-current, not two injections into the same contact.
    total = None if None in i else (max(i) if local == ORDER[0] else sum(i))
    load = total
    if vias:
        load = amount(candidate, "collector_uA")
        if total is not None and load is not None and load < total:
            issues.append("UNDERSTATED_COLLECTOR")
    path = amount(candidate, "capacity_uA", True)
    peak = max(load, total) if None not in (load, total) else None
    if peak is not None and path is not None and peak > path:
        issues.append("PATH_EM")
    minima = {}
    separate_contacts = not candidate["continuous_od"] or split
    for key, counts, currents in (
        ("cont", contacts if separate_contacts else ([sum(contacts)] if contacts else []),
         i if separate_contacts else [total]),
        ("via12", vias, i if split else [load])):
        if not counts:
            minima[key] = []
            continue
        rating = amount(limits, key+"_uA", True)
        floor = amount(limits, "min_"+key, True, True)
        if None in (rating, floor, *currents):
            if any((floor is not None and n < floor) or
                   (rating is not None and amp is not None and n * rating < amp)
                   for n, amp in zip(counts, currents)):
                issues.append(key.upper()+"_EM")
            minima[key] = None
            continue
        minima[key] = [_minimum(current, rating, floor) for current in currents]
        if any(n < m for n, m in zip(counts, minima[key])):
            issues.append(key.upper()+"_EM")
        if key == "via12" and any(n > m for n, m in zip(counts, minima[key])):
            proof("extra_via_reason")
    measured = {k: amount(candidate, k) for k in METRICS}
    measured["drop_uV"] = (None if peak is None or measured["R_ohm"] is None
                            else peak * measured["R_ohm"])
    for k, value in measured.items():
        cap = amount(limits, k)
        plan_cap = plan["nets"][t["net"]].get(k+"_max")
        if plan_cap is not None:
            cap = min(cap, plan_cap) if cap is not None else plan_cap
        if value is not None and cap is not None and value > cap:
            issues.append("LIMIT_"+k)
    return dict(local=local, issues=issues, unknown=missing, minimum=minima,
                drop_uV=measured["drop_uV"], via12_count=sum(vias))


def check(data, plan, *, ir=None, observed=None):
    """Select the first proven option. A missing higher-priority trial is not a rejection."""
    issues, unknown, trials = [], [], {}
    out = dict(scope="SD_PRIORITY", release="HOLD", signoff=False, issues=issues,
               unknown=unknown, candidates=trials, recommended=None, plan_sha256=digest(plan))
    try:
        need(type(data["version"]) is int and data["version"] == 1, "VERSION")
        need(data["plan_sha256"] == digest(plan), "STALE_PLAN")
        t = topology(plan, data["endpoints"], data["access"])
        out["topology"] = t
        ids = data["units"]
        need(isinstance(ids, list) and len(ids) == 2 and all(map(text, ids))
             and ids[0] != ids[1], "PHYSICAL_PAIR")
        out.update(units=ids, trial_sha256=digest(data))
        need(t["access"] != "separate", "KEEP_SEPARATE")
        if not text(data.get("condition")):
            unknown.append("CONDITION")
        blocked = data.get("blocked", {})
        need(isinstance(blocked, dict) and set(blocked) <= set(ORDER)
             and all(text(s) for s in blocked.values()), "BLOCK_REASON")
        candidates = data["candidates"]
        need(isinstance(candidates, dict) and candidates, "NO_TRIALS")
        for name, candidate in candidates.items():
            need(text(name), "CANDIDATE_ID")
            try:
                trial = _evaluate(t, candidate, data, ir, plan)
            except ValueError as exc:
                # A disconnected split or unauthorized collector eliminates this
                # routing option. Malformed inventories and bindings stay fatal.
                if str(exc) not in ("SPLIT_OPEN", "NOT_MULTI_UNIT", "UNAUTHORIZED_M2",
                                    "DOMAIN_CONFLICT", "EXTERNAL_ACCESS_REQUIRED"):
                    raise
                columns = candidate["cont_columns"]
                if candidate["continuous_od"] and columns in (0, 1, 2):
                    local = ORDER[columns] if not columns or candidate["same_m1"] else ORDER[4]
                else:
                    local = ORDER[3] if candidate["same_m1"] else ORDER[4]
                trial = dict(local=local, issues=[str(exc)], unknown=[])
            need(trial["local"] not in blocked, "CONTRADICTORY_BLOCK")
            trials[name] = trial
        for local in ORDER:
            if local == ORDER[0] and t["external_required"]:
                continue
            if local in ORDER[:3] and not t["compatible"]:
                continue
            if local == ORDER[4] and not t["multi_unit"]:
                continue
            options = [n for n, r in trials.items() if r["local"] == local]
            if not options and local not in blocked:
                unknown.append("UNTRIED_"+local)
            eligible = [n for n in options if not trials[n]["issues"]]
            proven = [n for n in eligible if not trials[n]["unknown"]]
            # Compare the required local join before optimizing collector cuts.
            if proven:
                best = min(proven, key=lambda n: (trials[n]["via12_count"],
                           trials[n]["drop_uV"], candidates[n]["C_fF"], n))
                out["best_tested"] = best
                if not unknown:
                    out["recommended"] = best
                break
            for n in eligible:
                unknown.extend(n+"/"+k for k in trials[n]["unknown"])
        if "best_tested" not in out and not unknown:
            issues.append("NO_FEASIBLE_CONNECTION")
        selected = data.get("selected")
        if selected is not None:
            need(selected in trials, "UNKNOWN_SELECTION")
            issues.extend(selected+"/"+k for k in trials[selected]["issues"])
            unknown.extend(selected+"/"+k for k in trials[selected]["unknown"])
            if out["recommended"] and selected != out["recommended"]:
                issues.append("PRIORITY_BYPASS")
        if observed is not None:
            need(selected is not None, "MISSING_FROZEN_SELECTION")
            need(observed["units"] == ids and observed["endpoints"] == t["endpoints"] and
                 observed["trial_sha256"] == out["trial_sha256"] and
                 observed["plan_sha256"] == out["plan_sha256"], "STALE_OBSERVATION")
            out["observed"] = classify(t, observed)
            for k in (*GEOMETRY, "contacts", "via12"):
                if digest(observed[k]) != digest(candidates[selected][k]):
                    issues.append("OBSERVED_"+k)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError, IndexError) as exc:
        issues.append("INVALID "+str(exc))
    out["status"] = "FAIL" if issues else "UNKNOWN" if unknown else "PASS"
    return out


def review_rows(ir, plan, saved):
    """Bind frozen trials to every same-net functional edge in the measured MOS rows.

    The caller verifies the source, IR and OA hashes and runs diffusion_share.check
    before this comparison. All coordinates are top-level integer DBUs.
    """
    from collections import Counter
    from share_electrical import _expected_vias, _points
    issues, unknown, results = [], [], {}
    try:
        grouped = "sd_selection" in ir
        if grouped:
            from sd_generate import verify_choice
            verify_choice(ir, plan)
        trials = ir["sd_priority"]
        need(isinstance(trials, dict) and trials, "NO_FROZEN_TRIALS")
        need(isinstance(saved, dict) and set(saved) == set(trials), "SEAM_READBACK_COVERAGE")
        inventory = {}
        for row in ir["diffusion_rows"]["rows"]:
            for a, b in zip(row["units"], row["units"][1:]):
                left, right = a["right"], b["left"]
                if left["net"] != right["net"]:
                    continue
                pair = (a["id"], b["id"])
                inventory[pair] = (a, b, left, right)
        available = _expected_vias(ir)
        for key, trial in trials.items():
            pair = tuple(trial["units"])
            need(pair in inventory, "DUPLICATE_OR_FOREIGN_PAIR "+key)
            a,b,left,right = inventory.pop(pair)
            need(trial["endpoints"] == [a["device"]+"."+left["pin"], b["device"]+"."+right["pin"]],
                 "EDGE_TERMINALS "+key)
            measured = saved[key]
            cuts = _points(left["contacts"]) | _points(right["contacts"])
            columns = Counter(x for x,y in cuts)
            need(_points(measured["cont_xy"]) == cuts and
                 measured["contacts"] == [columns[x] for x in sorted(columns)],
                 "EDGE_CONTACTS "+key)
            need(measured["continuous_od"] is (a["od"][2] >= b["od"][0])
                 and measured["same_domain"] is (diffusion_share.domain(a) == diffusion_share.domain(b)),
                 "EDGE_DOMAIN_OR_OD "+key)
            exits = {(left["net"], x, y) for x,y in _points(measured["via12_xy"])}
            need(len(exits) == measured["via12_count"] and exits <= available, "EDGE_VIAS "+key)
            available -= exits
            if "sd_selection" in ir:
                selected = trial["candidates"][trial["selected"]]
                need(_points(selected["via12_xy"]) == _points(measured["via12_xy"]),
                     "EDGE_VIAS "+key)
            result = check(trial, plan, ir=ir, observed=measured)
            if grouped and result["issues"] == ["PRIORITY_BYPASS"]:
                # The independently recomputed common variant may be stricter than one seam.
                result["group_choice"] = trial["selected"]
                result["issues"] = []
                result["status"] = "UNKNOWN" if result["unknown"] else "PASS"
            results[key] = result
            issues.extend(key+"/"+msg for msg in result["issues"])
            unknown.extend(key+"/"+msg for msg in result["unknown"])
        need(not inventory, "UNREVIEWED_PAIRS "+str(sorted(inventory)))
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError, IndexError) as exc:
        issues.append("INVALID "+str(exc))
    return dict(status="FAIL" if issues else "UNKNOWN" if unknown else "PASS",
                issues=issues, unknown=unknown, seams=results, signoff=False, release="HOLD")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trial", type=Path)
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--ir", type=Path, help="frozen diffusion-only candidate")
    p.add_argument("--observed", type=Path, help="independent saved seam measurements")
    args = p.parse_args(argv)
    try:
        def read(path):
            return loads(path.read_bytes()) if path else None
        report = check(read(args.trial), read(args.plan), ir=read(args.ir),
                       observed=read(args.observed))
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        return {"PASS": 0, "FAIL": 1, "UNKNOWN": 3}[report["status"]]
    except (OSError, TypeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
