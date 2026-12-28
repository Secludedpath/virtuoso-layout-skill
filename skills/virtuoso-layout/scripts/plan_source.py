"""Read a self-contained schematic CDL/SPICE subset. Keep source independent of the plan."""
import hashlib
import json
import math
import re
from collections import defaultdict
from itertools import combinations
from decimal import Decimal

VERSION = 1
LOCAL = {"signal", "sensitive", "bias", "clock", "digital"}
BIG = {"power", "ground"}
LIMITS = {"aspect": 2.0, "gap_frac": 0.08, "rms_ratio": 1.5, "centroid_um": 0.5,
          "signal_max_layer": 2}
PINS = {"M": "DGSB", "Q": "CBE", "R": ("PLUS", "MINUS"), "C": ("TOP", "BOT"), "D": "AK"}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def num(x, field):
    need(type(x) in (int, float) and math.isfinite(x), f"{field}: finite number required")
    return float(x)


def text(x):
    return isinstance(x, str) and x.strip().casefold() not in {
        "", "true", "false", "undefined", "nan", "未提供", "unknown", "null", "none", "n/a", "na", "tbd", "todo", "?", "-", "未知", "未定", "待定", "待补"}


def unique(items):
    out = {}
    for k, v in items:
        need(k not in out and k.strip(), f"duplicate or blank key {k!r}")
        out[k] = v
    return out


def loads(raw):
    def invalid(token):
        raise ValueError(f"invalid JSON number: {token}")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique, parse_constant=invalid)


def scalar(token):
    m = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)(meg|[tgkmunpfa]?)", token.lower())
    need(m, f"unsupported numeric value {token!r}, export evaluated values")
    scales = {"t": 12, "g": 9, "meg": 6, "k": 3, "": 0, "m": -3, "u": -6,
              "n": -9, "p": -12, "f": -15, "a": -18}
    return num(float(Decimal(m[1]).scaleb(scales[m[2]])), token)


def logical_lines(raw):
    stmt = ""
    for line in raw.decode("utf-8-sig").splitlines():
        line = re.split(r"\s+\$(?:\s|$)", line.split(";", 1)[0], maxsplit=1)[0].strip()
        if not line or line.startswith("*"):
            continue
        if line.startswith("+"):
            need(stmt, "orphan continuation")
            stmt += " " + line[1:]
        else:
            if stmt:
                yield stmt.split()
            stmt = line
    if stmt:
        yield stmt.split()


def flatten(raw, top, x_mos):
    cells, globals_ = {}, {"0"}
    current = None
    ended = False
    for a in logical_lines(raw):
        op = a[0].upper()
        need(not ended, "text after .END")
        if op == ".SUBCKT":
            need(current is None and len(a) >= 2, "invalid .SUBCKT")
            current = a[1]
            need(current not in cells and len(set(a[2:])) == len(a[2:]), "duplicate subckt or port")
            need(not any("=" in x for x in a), "parameterized subckt unsupported")
            cells[current] = (a[2:], [])
        elif op == ".ENDS":
            need(current and (len(a) == 1 or a[1:] == [current]), "unmatched .ENDS")
            current = None
        elif op == ".GLOBAL":
            globals_.update(a[1:])
        elif op == ".END":
            ended = True
        elif op == ".PARAM" and len(a) == 1:
            continue
        else:
            need(current and op[0] in "XMRQCD", f"unsupported statement {a[0]} in {current}")
            cells[current][1].append(a)
    need(current is None and top in cells, "incomplete file or unknown top")
    need(not set(cells).intersection(x_mos), "cannot redefine a subcircuit as a MOS")
    devices, endpoints = {}, defaultdict(list)
    ports = cells[top][0]
    for name in ports:
        endpoints[name] = []

    def visit(cell, prefix, actual, ancestors):
        need(cell in cells and cell not in ancestors, f"unresolved or recursive subckt {cell}")
        formal, body = cells[cell]
        need(len(formal) == len(actual) and body, f"pin count or empty subckt {cell}")
        env = dict(zip(formal, actual))
        seen = set()

        def signal(n):
            need(n not in {"/", ""} and "/" not in n, f"ambiguous net {n}")
            return env.get(n, n if n in globals_ or n.endswith("!") else prefix+n)

        for a in body:
            ref, kind = prefix+a[0], a[0][0].upper()
            need(a[0] not in seen and "/" not in a[0], f"duplicate or ambiguous instance {ref}")
            seen.add(a[0])
            if kind == "X" and len(a) >= 7 and a[5] == "/" and a[6] in x_mos:
                a = a[:5] + a[6:]
            if kind == "X" and len(a) >= 6 and a[5] in x_mos:
                kind = "M"
            if kind == "X":
                need(len(a) >= 2 and "=" not in a[-1], f"{ref}: expected X pins [/ ]cell")
                pins = a[1:-1]
                if pins[-1:] == ["/"]:
                    pins.pop()
                visit(a[-1], ref+"/", [signal(n) for n in pins], ancestors | {cell})
                continue
            labels = PINS[kind]
            end = len(labels)+1
            need(len(a) > end and "=" not in a[end], f"{ref}: invalid terminals or model")
            terms = dict(zip(labels, (signal(n) for n in a[1:end])))
            params = {}
            for item in a[end+1:]:
                key, sep, value = item.partition("=")
                key = key.lower()
                need(sep and key and value and key not in params, f"{ref}: unsupported parameter {item}")
                params[key] = value
            if kind == "M":
                for key in ("w", "l"):
                    need(key in params and scalar(params[key]) > 0, f"{ref}: need positive {key}")
            if "mult" in params:
                mult = scalar(params["mult"])
                need("m" not in params or mult == 1, f"{ref}: ambiguous mult and m")
                params.setdefault("m", params["mult"])
            units = 1
            for key in ("m", "nf"):
                v = scalar(params.get(key, "1"))
                need(v.is_integer() and v > 0, f"{ref}: invalid {key}")
                units *= int(v)
            model = a[end]
            if kind in "RC":
                scalar(model)
                params["value"] = model
                model = params.get("$.model", kind)
            devices[ref] = dict(kind=kind, model=model, units=units, pins=terms, params=params)
            for pin, net in terms.items():
                endpoints[net].append(ref+"."+pin)
    visit(top, "", ports, set())
    need(devices, "no devices")
    return ports, devices, {n: sorted(ids) for n, ids in endpoints.items()}


def constraints(raw, top, policy=None):
    """Generate the same reference for initialization and for each subsequent audit."""
    policy = {} if policy is None else policy
    need(isinstance(policy, dict) and not set(policy)-{"classes", "match", "collect", "limits", "budgets", "collect_limits_um", "x_mos", "total_width_models"},
         "invalid independent intent")
    for k in ("x_mos", "total_width_models", "collect"):
        values = policy.get(k, [])
        need(isinstance(values, list) and all(text(v) for v in values) and len(values) == len(set(values)),
             "invalid intent list "+k)
    ports, devices, ends = flatten(raw, top, policy.get("x_mos", []))

    def finger_width(d):
        width = scalar(d["params"]["w"])
        if d["model"] in policy.get("total_width_models", []):
            width /= scalar(d["params"].get("nf", "1"))
        return width
    classes = {}
    for n in ends:
        leaf = n.split("/")[-1].upper().rstrip("!")
        if re.fullmatch(r"(?:[ADI]?VSS|[ADIV]?GND)\w*|0", leaf):
            classes[n] = "ground"
        elif re.fullmatch(r"[ADI]?V(?:DD|CC|PWR)\w*", leaf):
            classes[n] = "power"
        elif re.match(r"(?:FB|V?REF|V?IN[PMN]|SENSE|VFB|VREF|SUM|LPF)(?:\d|_|$)", leaf):
            classes[n] = "sensitive"
        elif "BIAS" in leaf:
            classes[n] = "bias"
        elif re.match(r"(?:CLK|CLOCK|PHI)", leaf):
            classes[n] = "clock"
        else:
            classes[n] = "signal"
    inferred_supply = {n for n, c in classes.items() if c in BIG}
    overrides = policy.get("classes", {})
    for key, val in overrides.items():
        need(key in ends and val in LOCAL | BIG, f"invalid class override {key}")
        classes[key] = val

    def sensitive(n):
        if n not in overrides and classes[n] in {"signal", "bias"}:
            classes[n] = "sensitive"

    # Use electrical connectivity, not names alone. Group within the immediate parent.
    pairs, collectors = {}, {}
    by_source = defaultdict(list)
    supply = {n for n, c in classes.items() if c in BIG}
    for ref, d in devices.items():
        if d["kind"] != "M":
            continue
        t, p = d["pins"], d["params"]
        drain, gate, source = (t[k] for k in "DGS")
        if drain == source:
            continue
        by_source[(ref.rpartition("/")[0], d["model"], scalar(p["l"]), source, t["B"])].append(ref)
        # Replicated supply-to-port devices are candidates, not measured high-current paths.
        for k, v in [("D", "S"), ("S", "D")]:
            # A load output can also be classified as a supply for routing.
            path = any(t[v] in rails and t[k] not in rails for rails in (inferred_supply, supply))
            if (path and t[k] in ports
                    and d["units"] > 1 and gate not in (drain, source)):
                for pin in ("D", "S"):
                    collectors[ref+"."+pin] = {"device": ref, "pin": pin, "net": t[pin]}
                sensitive(gate)
                break
    for members in by_source.values():
        for a, b in combinations(sorted(members), 2):
            x, y = devices[a], devices[b]
            u, v = x["pins"], y["pins"]
            if u["D"] == v["D"] or not math.isclose(finger_width(x), finger_width(y)):
                continue
            if u["G"] == v["G"] and u["G"] in (u["D"], v["D"]):
                kind = "mirror"
            elif (u["G"] != v["G"] and u["S"] not in supply
                  and u["G"] != u["D"] and v["G"] != v["D"]):
                kind = "pair"
            else:
                continue
            sensitive(u["G"])
            sensitive(v["G"])
            pairs[kind+":"+a+"|"+b] = [a, b]
    for name, members in policy.get("match", {}).items():
        need(text(name) and name not in pairs and isinstance(members, list) and len(members) == 2
             and len(set(members)) == 2 and all(r in devices for r in members), "invalid match intent")
        pairs[name] = members
    for item in policy.get("collect", []):
        ref, _, pin = item.rpartition(".")
        need(ref in devices and pin in devices[ref]["pins"], "unknown collector "+item)
        collectors[item] = {"device": ref, "pin": pin, "net": devices[ref]["pins"][pin]}
    tap_limits = policy.get("collect_limits_um", {})
    for key, value in tap_limits.items():
        need(key in collectors and num(value, key) > 0, "invalid collector limit "+key)
    for n, spec in policy.get("budgets", {}).items():
        need(n in ends and isinstance(spec, dict) and spec and
             not set(spec)-{"R_ohm_max", "C_fF_max"}, f"invalid budget {n}")
        for value in spec.values():
            need(num(value, n) > 0, f"invalid budget {n}")
    limits = dict(LIMITS, **policy.get("limits", {}))
    for key, val in limits.items():
        need(key in LIMITS and num(val, key) >= 0, f"bad limit {key}")
    need(limits["aspect"] >= 1 and limits["gap_frac"] <= 1 and limits["rms_ratio"] >= 1
         and type(limits["signal_max_layer"]) is int and limits["signal_max_layer"] >= 1, "invalid limits")
    net_specs = {}
    for n, kind in classes.items():
        entry = dict(endpoints=ends[n], **{"class": kind}, layers=[], channel=None, tracks=1)
        if kind in BIG:
            entry["return"] = None
        if kind == "sensitive":
            entry.update(R_ohm_max=None, C_fF_max=None)
        entry.update(policy.get("budgets", {}).get(n, {}))
        net_specs[n] = entry
    return dict(schema_version=VERSION,
                schematic=dict(top=top, sha256=hashlib.sha256(raw).hexdigest(), ports=ports,
                               intent_sha256=hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()),
                devices={r: dict(d, block=None) for r, d in devices.items()},
                nets=net_specs, channels={}, alternatives=[], frame=None, blocks={}, limits=limits,
                match={n: dict(members=ids, rows=[], pitch_um=None) for n, ids in pairs.items()},
                collect={n: dict(d, finger_um=None, taps_um=[], limit_um=tap_limits.get(n))
                         for n, d in collectors.items()})


def migrate(old, expected):
    """Reconcile older agent plans against the independently parsed schematic."""
    from copy import deepcopy
    plan = deepcopy(expected)
    notes = []
    if set(old) == {"source", "net"}:
        def index(names, device=False):
            reverse = {}
            for name in names:
                pieces = name.split("/")
                alias = "_".join(s[1:] for s in pieces[:-1]) + ("_" if len(pieces) > 1 else "")
                alias += pieces[-1][1:] if device else pieces[-1]
                need(alias and alias not in reverse, "ambiguous legacy name "+alias)
                reverse[alias] = name
            return reverse

        devices = index(plan["devices"], True)
        nets = index(plan["nets"])
        for label, mapping in (("source", devices), ("net", nets)):
            need(set(old[label]) == set(mapping),
                 f"legacy {label}: missing {sorted(set(mapping)-set(old[label]))}, "
                 f"extra {sorted(set(old[label])-set(mapping))}")
        model_changes = defaultdict(list)
        for alias, values in old["source"].items():
            dev = plan["devices"][devices[alias]]
            model, length, width, units, signals = values
            if model != dev["model"]:
                model_changes[(model, dev["model"])].append(alias)
            need([nets[s] for s in signals] == list(dev["pins"].values()) and units == dev["units"],
                 f"legacy instance mismatch {alias}")
            if dev["kind"] == "M":
                for key, value in (("l", length), ("w", width)):
                    need(math.isclose(num(value, alias), scalar(dev["params"][key])*1e6),
                         f"legacy MOS {key} mismatch {alias}")
        for (before, after), refs in model_changes.items():
            notes.append(f"Verify legacy model {before!r} against CDL {after!r} for {', '.join(refs)}.")
        for alias, entry in old["net"].items():
            target = plan["nets"][nets[alias]]
            pins = []
            for ep in entry["endpoints"]:
                instance, pin = ep.rsplit(".", 1)
                pins.append(devices[instance]+"."+pin)
            need(sorted(pins) == target["endpoints"], "legacy endpoints mismatch "+alias)
            target["layers"] = ["M"+str(k) if type(k) is int else k for k in entry.get("layers", [])]
            if text(entry.get("return_net")):
                target["return"] = nets[entry["return_net"]]
            for k in ("R_ohm_max", "C_fF_max"):
                if k in entry:
                    target[k] = entry[k]
        notes.append("Mapped legacy devices, multiplicities, MOS sizes, ordered pins, nets, layers and returns. "
                     "Recheck PCell/model mapping, passive sizes and electrical_limits against the original.")
    elif set(old) == {"trunks", "bands", "count"}:
        notes.append("Legacy routing bands have no endpoint or block contract. Rebuilt inventory only.")
    else:
        need("nets" in old and set(old) <= {"frame", "blocks", "alternatives", "nets", "channels",
                                            "match", "collect", "limits"}, "unknown plan format")
        for k in ("frame", "blocks", "channels", "alternatives"):
            if k in old:
                plan[k] = old[k]
        for n, record in old["nets"].items():
            need(n in plan["nets"] and isinstance(record, dict), "unmapped legacy net "+n)
            plan["nets"][n].update(record)
        for k in ("match", "collect"):
            for name, spec in old.get(k, {}).items():
                if name in plan[k]:
                    plan[k][name].update(spec)
                else:
                    notes.append(f"Rebind legacy {k}.{name} by device ID using the independent intent.")
        if "limits" in old:
            plan["limits"].update(old["limits"])
        notes.append("Recheck legacy plan against source. Bind devices to blocks and supply alternative geometry.")
    return plan, notes
