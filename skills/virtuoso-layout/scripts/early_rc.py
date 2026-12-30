"""Tree and mesh estimates in ohm, fF and mV. Never an extraction or signoff."""
from collections import defaultdict
from itertools import combinations
import math

from plan_source import need, num, text


def _product(a, b):
    return None if a is None or b is None else a * b


def _sum(items):
    return None if None in items else math.fsum(items)


def _xy(p):
    need(len(p) == 2 and all(type(x) is int for x in p), "integer DBU coordinates required")
    return tuple(p)


def _layer_pair(a, b):
    return ":".join(sorted([a, b]))


def _mesh_solver(edges, reference):
    """Factor the grounded conductance matrix once. Use sparse Gaussian elimination.

    Store positive mutual conductances. A pivot's diagonal is their sum, including
    its link to the reference. Eliminating it adds g_i*g_j/sum(g) to each pair.
    """
    graph = {a: {b: 1 / r for b, r in sorted(row.items())} for a, row in edges.items()}
    factors = []
    for a in sorted(set(graph) - {reference}, key=lambda n: (len(graph[n]), n)):
        row = graph.pop(a)
        diagonal = math.fsum(row.values())
        need(0 < diagonal < math.inf, "singular mesh conductance")
        weights = {b: g / diagonal for b, g in row.items()}
        factors.append((a, diagonal, weights))
        for b in row:
            del graph[b][a]
        for b, c in combinations(row, 2):
            g = graph[b].get(c, 0.) + weights[b] * row[c]
            graph[b][c] = graph[c][b] = g

    def solve(source, sink):
        # One ampere in, one ampere out. All other terminals are open.
        rhs = defaultdict(float)
        rhs[source] += 1.
        rhs[sink] -= 1.
        for a, _, weights in factors:
            for b, w in weights.items():
                rhs[b] += w * rhs[a]
        volts = {reference: 0.}
        for a, diagonal, weights in reversed(factors):
            volts[a] = rhs[a] / diagonal + math.fsum(w * volts[b] for b, w in weights.items())
        resistance = volts[source] - volts[sink]
        need(math.isfinite(resistance) and (resistance > 0 or source == sink),
             "invalid mesh solution")
        for a, row in edges.items():
            current = math.fsum((volts[a] - volts[b]) / r for b, r in row.items())
            injection = (a == source) - (a == sink)
            need(abs(current - injection) <= 1e-9, "mesh current balance failed")
        return resistance, volts

    return solve


def _tree(lines, vias, ends, root, scale, read):
    """Split at pins, same-layer junctions and vias. Use the fast path for trees."""
    nodes = set(ends.values())
    edges = defaultdict(dict)
    arrays = {}
    caps, length = [], 0

    def connect(a, b, r):
        need(a != b and a not in edges[b], "overlapping or duplicate route")
        need(r is None or 0 < r < math.inf, "invalid branch resistance")
        edges[a][b] = edges[b][a] = r

    for via in vias:
        lo, hi = via["lower"], via["upper"]
        key = _layer_pair(lo, hi)
        a, b = (lo, *_xy(via["xy"])), (hi, *_xy(via["xy"]))
        nodes.update([a, b])
        rows, cols = via.get("rows", 1), via.get("cols", 1)
        need(all(type(n) is int and n > 0 for n in (rows, cols)), "invalid via rows/cols")
        cuts = rows * cols
        if cuts > 1:
            arrays[tuple(sorted([a, b]))] = cuts
        connect(a, b, _product(read("vias", key, "R_ohm"), 1 / cuts))
        caps.append(_product(read("vias", key, "ground_fF"), cuts))

    horizontal, vertical, spans = [], [], []
    for s in lines:
        layer = s["layer"]
        (x, y), (u, v) = sorted((_xy(s["a"]), _xy(s["b"])))
        need((x == u) != (y == v), "Manhattan segment required")
        need(type(s["width"]) is int and s["width"] > 0, "positive integer wire width required")
        nodes.update([(layer, x, y), (layer, u, v)])
        spans.append((layer, x, y, u, v, s["width"]))
        if x == u:
            vertical.append((layer, x, y, v))
        else:
            horizontal.append((layer, y, x, u))
    # Endpoints already split T junctions. A through-crossing has no endpoint.
    for layer, y, left, right in horizontal:
        for other, x, bottom, top in vertical:
            if layer == other and left < x < right and bottom < y < top:
                nodes.add((layer, x, y))
    for layer, x, y, u, v, width in spans:
        points = sorted(p for p in nodes if p[0] == layer and x <= p[1] <= u and y <= p[2] <= v)
        sheet = read("layers", layer, "sheet_ohm")
        for a, b in zip(points, points[1:]):
            connect(a, b, _product(sheet, (b[1] - a[1] + b[2] - a[2]) / width))
        um = (u - x + v - y) / scale
        length += um
        caps.append(_product(read("layers", layer, "ground_fF_per_um"), um))

    need(len(ends) >= 2 and edges, "missing route or terminals")

    def walk(origin):
        costs = {origin: 0.}
        stack = [origin]
        while stack:
            node = stack.pop()
            for dest, value in edges[node].items():
                if dest not in costs:
                    costs[dest] = _sum([costs[node], value])
                    stack.append(dest)
        need(costs.keys() == nodes, "open route or inaccessible terminal")
        return costs

    starts = [root] if root else sorted(ends)
    costs = walk(ends[starts[0]])  # Reject disconnected nets even if coefficients are missing.
    mesh = bool(arrays) or sum(map(len, edges.values())) > 2 * (len(nodes)-1)
    solve = None
    if mesh and all(None not in row.values() for row in edges.values()):
        solve = _mesh_solver(edges, ends[starts[0]])
    branches = {}
    for start in starts:
        if not mesh and start != starts[0]:
            costs = walk(ends[start])
        for stop in ends:
            if stop != start and (root or stop > start):
                if mesh:
                    branches[start, stop] = solve(ends[start], ends[stop])[0] if solve else None
                else:
                    branches[start, stop] = costs[ends[stop]]
    worst = max(branches, key=branches.get) if None not in branches.values() else None
    result = dict(length_um=length, via_count=len(vias), ground_fF=_sum(caps),
                  R_ohm=branches.get(worst), worst_path=list(worst) if worst else None,
                  branches=[dict(start=a, end=b, R_ohm=r) for (a, b), r in sorted(branches.items())])
    if mesh:
        result.update(topology="mesh", worst_currents=None)
        if worst:
            _, volts = solve(ends[worst[0]], ends[worst[1]])
            result["worst_currents"] = [
                dict(a=list(a), b=list(b), fraction=(volts[a] - volts[b]) / r,
                     cuts=arrays.get((a, b), 1) if a[0] != b[0] else None)
                for a in sorted(edges) for b, r in sorted(edges[a].items()) if a < b]
    return result


def _coupling(a, b, scale, read):
    """Parallel sidewall and projected crossing terms only. No end-fringe model."""
    def axis(s):
        return int(s["a"][0] == s["b"][0])

    def interval(s, i):
        lo, hi = sorted((s["a"][i], s["b"][i]))
        half = s["width"] / 2 if lo == hi else 0
        return lo - half, hi + half

    def overlap(i):
        x, u = interval(a, i)
        y, v = interval(b, i)
        return min(u, v) - max(x, y)

    if a["layer"] != b["layer"]:
        area = max(0, overlap(0)) * max(0, overlap(1)) / scale**2
        if area:
            key = _layer_pair(a["layer"], b["layer"])
            return _product(area, read("cross_fF_per_um2", key))
    elif axis(a) == axis(b):
        i = axis(a)
        run, gap = overlap(i), -overlap(1-i)
        if run > 0:
            need(gap > 0, "parallel short")
            return _product(run / gap, read("layers", a["layer"], "parallel_fF"))
    else:
        need(min(overlap(0), overlap(1)) < 0, "crossing short")
    return 0.


def estimate(ir, plan, model):
    """Evaluate an integer-DBU routing sketch. Missing calibration stays unknown."""
    scale = ir["dbu_per_um"]
    need(type(scale) is int and scale > 0, "positive integer DBU per um required")
    specs = plan["nets"]
    need(specs, "empty plan nets")
    issues, unknown = [], []
    lines, vias, ends = defaultdict(list), defaultdict(list), defaultdict(dict)
    need(isinstance(model, dict) and not set(model) - {
        "layers", "vias", "cross_fF_per_um2", "nets", "basis", "pairs"
    }, "unknown RC model section")
    for net, data in model.get("nets", {}).items():
        need(isinstance(data, dict) and not set(data) - {
            "current_uA", "drop_mV_max", "sensitivity_uV_per_fF", "error_uV_max", "loop_drop_mV_max"
        }, f"invalid RC data for {net}")
        if net not in specs:
            unknown.append(f"{net} stale electrical model")
        elif "loop_drop_mV_max" in data and "return" not in specs[net]:
            unknown.append(f"{net} missing return net")
    seen = set()
    for items, group in ((ir["segments"], lines), (ir["vias"], vias)):
        for s in items:
            need(s["net"] in specs, "unexpected route net " + s["net"])
            group[s["net"]].append(s)
    roots = {}
    for tag, items in (("terminal", ir["terminals"]), ("port", ir["ports"])):
        for name, point in items.items():
            net = point["net"]
            need(net in specs, "unexpected endpoint net " + net)
            endpoint = tag + ":" + name
            ends[net][endpoint] = point["layer"], *_xy(point["xy"])
            if tag == "port":
                need(net not in roots, "multiple driver ports")
                roots[net] = endpoint

    def read(*path):
        value = model
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        name = "/".join(path)
        if value is None:
            if name not in seen:
                unknown.append("MISSING " + name)
                seen.add(name)
            return None
        value = num(value, name)
        if path[-1] != "sensitivity_uV_per_fF":
            need(value >= 0, "negative coefficient " + name)
        if path[-1] in ("sheet_ohm", "R_ohm"):
            need(value > 0, "nonpositive resistance " + name)
        return value

    def limit(name, key, value, maximum):
        if maximum is not None and value is not None and value > num(maximum, key):
            issues.append(f"{name} {key} {value:.6g} > {maximum}")

    nets, neighbors = {}, defaultdict(dict)
    for net in sorted(specs):
        try:
            row = _tree(lines[net], vias[net], ends[net], roots.get(net), scale, read)
        except (ValueError, OverflowError) as exc:
            issues.append(f"{net} {exc}")
            row = dict(R_ohm=None, ground_fF=None)
        nets[net] = row
    for a, b in combinations(nets, 2):
        try:
            terms = [_coupling(u, v, scale, read) for u in lines[a] for v in lines[b]]
            cap = _sum(terms)
        except ValueError as exc:
            issues.append(f"{a}/{b} {exc}")
            cap = None
        if cap != 0:
            neighbors[a][b] = neighbors[b][a] = cap

    for net, row in nets.items():
        spec = specs[net]
        conf = model.get("nets", {}).get(net, {})
        cap = _sum([row["ground_fF"], *neighbors[net].values()])
        current = read("nets", net, "current_uA")
        for edge in row.get("worst_currents") or []:
            edge["current_uA"] = _product(edge["fraction"], current)
            if edge["cuts"]:
                edge["per_cut_uA"] = _product(edge["current_uA"], 1 / edge["cuts"])
        drop = _product(row["R_ohm"], _product(current, .001))
        row.update(coupling_fF=neighbors[net], C_fF=cap, current_uA=current, drop_mV=drop)
        limit(net, "R_ohm_max", row["R_ohm"], spec.get("R_ohm_max"))
        limit(net, "C_fF_max", cap, spec.get("C_fF_max"))
        limit(net, "drop_mV_max", drop, read("nets", net, "drop_mV_max"))
        if spec.get("class") == "sensitive" or {"error_uV_max", "sensitivity_uV_per_fF"} & conf.keys():
            slope = read("nets", net, "sensitivity_uV_per_fF")
            budget = read("nets", net, "error_uV_max")
            if slope == 0:
                unknown.append(f"{net} zero slope cannot bound capacitance")
            error = _product(abs(slope) if slope else None, cap)
            row.update(error_uV=error, sensitivity_C_fF_max=(
                budget / abs(slope) if slope and budget is not None else None))
            limit(net, "error_uV_max", error, budget)

    for net, spec in specs.items():
        if "return" in spec:
            other = spec["return"]
            if (text(other) and other.startswith("external:") and text(other[9:])
                    and text(spec.get("evidence")) and other != net):
                nets[net].update(return_net=other, loop_drop_mV=None)
                unknown.append(f"{net} external return {other} not modeled")
                continue
            need(other in nets and other != net, "invalid return " + net)
            path_drop = _sum([nets[net]["drop_mV"], nets[other]["drop_mV"]])
            nets[net].update(return_net=other, loop_drop_mV=path_drop)
            conf = model.get("nets", {}).get(net, {})
            if "loop_drop_mV_max" in conf:
                limit(net, "loop_drop_mV_max", path_drop, read("nets", net, "loop_drop_mV_max"))

    pairs = {}
    for name, spec in model.get("pairs", {}).items():
        need(isinstance(spec, dict) and not set(spec) - {
            "nets", "delta_R_ohm_max", "delta_C_fF_max", "delta_drop_mV_max",
            "delta_ground_fF_max", "delta_neighbor_fF_max"
        } and isinstance(spec.get("nets"), list) and len(spec["nets"]) == 2,
             f"invalid pair budget {name}")
        a, b = spec["nets"]
        if a not in nets or b not in nets or a == b:
            unknown.append(f"{name} unmatched pair {a}/{b}")
            continue
        values = {}
        for key in ("R_ohm", "C_fF", "drop_mV", "ground_fF"):
            x, y = nets[a][key], nets[b][key]
            diff = abs(x-y) if x is not None and y is not None else None
            values["delta_"+key] = diff
            field = "delta_" + key + "_max"
            if field in spec:
                limit(name, field, diff, read("pairs", name, field))
        adjacent = {}
        for other in sorted((neighbors[a].keys() | neighbors[b].keys()) - {a, b}):
            x, y = neighbors[a].get(other, 0.), neighbors[b].get(other, 0.)
            adjacent[other] = abs(x-y) if x is not None and y is not None else None
            if "delta_neighbor_fF_max" in spec:
                limit(f"{name}/{other}", "delta_neighbor_fF_max", adjacent[other],
                      read("pairs", name, "delta_neighbor_fF_max"))
        pairs[name] = dict(values, nets=[a, b], delta_neighbor_fF=adjacent)
    return dict(scope="PRE_ROUTE_ESTIMATE", basis=model.get("basis"),
                status="FAIL" if issues else "UNKNOWN" if unknown else "PASS",
                issues=issues+unknown, nets=nets, pairs=pairs)
