"""Topology and plan v1 for a synthetic five-MOS, single-ended OTA.

The pitch, fallback R/C budgets, tap distance and pin access assumptions are
planning examples from assets/examples/ota5.json.example, never PDK values.
"""
from copy import deepcopy
import math

from plan_gate import check
from plan_source import BIG, need, scalar


def recognize(reference, models):
    """Trace the mirror diode, output branch, common source and bias tail.

    The model polarity map is independent of instance and node names.
    The first input is the one feeding the diode branch, not a claim about
    polarity of the transfer function.
    """
    devices = reference["devices"]
    need(len(devices) == 5 and all(d["kind"] == "M" for d in devices.values()),
         "OTA5 requires exactly five MOS devices")
    pins = {name: d["pins"] for name, d in devices.items()}
    polarity = {}
    for name, dev in devices.items():
        model = dev["model"]
        need(isinstance(models, dict) and models.get(model) in ("n", "p"),
             f"{name}: missing or invalid polarity for model {model}")
        polarity[name] = models[model]

    def one(names, role):
        found = list(names)
        need(len(found) == 1, f"OTA5 requires one {role}, found {found}")
        return found[0]

    diode = one((n for n, p in pins.items() if p["D"] == p["G"]), "diode load")
    ref, supply = pins[diode]["D"], pins[diode]["S"]
    mirror = one((n for n, p in pins.items() if n != diode and p["G"] == ref
                  and p["S"] == supply), "mirror output")
    output = pins[mirror]["D"]
    load = [diode, mirror]
    remaining = set(devices) - set(load)
    pair = [one((n for n in remaining if pins[n]["D"] == net), f"input driving {net}")
            for net in (ref, output)]
    tail = one(remaining - set(pair), "tail")
    common, bias, ret = (pins[tail][pin] for pin in "DGS")
    inputs = [pins[n]["G"] for n in pair]
    need(all(pins[n]["S"] == common for n in pair), "input sources must join tail drain")
    need(all(pins[n]["B"] == supply for n in load)
         and all(pins[n]["B"] == ret for n in pair + [tail]), "unsupported body connection")
    need(polarity[diode] == polarity[mirror]
         and all(polarity[n] != polarity[diode] for n in pair + [tail]),
         "inconsistent OTA model polarities")
    vdd, vss = (supply, ret) if polarity[diode] == "p" else (ret, supply)
    ports = {vdd, vss, bias, output, *inputs}
    need(len(ports | {common, ref}) == 8 and ports == set(reference["schematic"]["ports"]),
         "expected distinct inputs, bias, output and supply ports and two internal nodes")
    rails = {n: net["class"] for n, net in reference["nets"].items() if net["class"] in BIG}
    need(rails == {vdd: "power", vss: "ground"},
         f"check model polarities and intent.classes for power {vdd} and ground {vss}")
    return dict(input=pair, load=load, tail=tail, output=output, ref=ref, common=common,
                bias=bias, vdd=vdd, vss=vss, inputs=inputs)


def _groups(plan, roles):
    devices = plan["devices"]
    count = {n: d["units"] for n, d in devices.items()}
    need(all(1 <= n <= 64 for n in count.values()), "synthetic generator supports 1..64 units per MOS")
    devices[roles["tail"]]["block"] = "tail"
    need(len(plan["match"]) == 2, "require exactly the input pair and mirror match groups")
    widths = [count[roles["tail"]]]
    for block in ("input", "load"):
        a, b = roles[block]
        matches = [m for m in plan["match"].values() if set(m["members"]) == {a, b}]
        need(len(matches) == 1, f"{block}: check model, dimensions and match members for {a}/{b}")
        n = count[a]
        need(n == count[b] and n % 2 == 0, f"{block}: equal even units required, got {n}/{count[b]}")
        devices[a]["block"] = devices[b]["block"] = block
        # Each column and each row contains both members in equal numbers.
        first = "ABBA" * (n // 4) + "AB" * ((n % 4) // 2)
        rows = [first, first.translate(str.maketrans("AB", "BA"))]
        # Plan v1 sorts member names. Keep the same branch at each site
        # even if a schematic rename reverses the sorted order.
        if matches[0]["members"][0] != a:
            rows.reverse()
        matches[0].update(rows=rows, pitch_um=[4, 3])
        widths.append(n)
    return max(widths)


def _regions(columns, limits, tail_at_bottom):
    # Both layouts have identical frames. Move the tail by one micron away
    # from the pair in the second trial, preserving the other two blocks.
    width = max(24, 4 * columns + 8)
    height = max(24, math.ceil(width / limits["aspect"]))
    tail = height // 4
    middle = (height + tail) // 2

    def blocks(offset):
        y = {"tail": (1 - offset, tail - offset), "input": (tail, middle),
             "load": (middle, height)}
        if not tail_at_bottom:
            y = {k: (height - b, height - a) for k, (a, b) in y.items()}
        return {k: [0, a, width, b] for k, (a, b) in y.items()}

    return [width, height], blocks(0), blocks(1)


def make_plan(reference, models, footprints=None):
    """Produce two synthetic options without changing the independent reference."""
    roles = recognize(reference, models)
    plan = deepcopy(reference)
    columns = _groups(plan, roles)
    tail_low = plan["devices"][roles["tail"]]["pins"]["S"] == roles["vss"]
    plan["frame"], plan["blocks"], spread = _regions(columns, plan["limits"], tail_low)
    plan["alternatives"] = [
        dict(name="compact", chosen=True),
        dict(name="spread", chosen=False, blocks=spread,
             rejected_because="Adds one micron of tail-to-pair separation before routing"),
    ]
    for n, net in plan["nets"].items():
        if net["class"] in BIG:
            channel = "rails"
            net["return"] = roles["vss"] if n == roles["vdd"] else roles["vdd"]
        else:
            channel = "inputs" if n in roles["inputs"] else "core"
        net.update(channel=channel, layers=["M1", "M2"])
        if net["class"] == "sensitive":
            for field, fallback in (("R_ohm_max", 25), ("C_fF_max", 12)):
                if net[field] is None:
                    net[field] = fallback
        ch = plan["channels"].setdefault(channel, dict(width=0, pitch=0.5))
        ch["width"] += ch["pitch"] * net["tracks"]

    for name, c in plan["collect"].items():
        dev = plan["devices"][c["device"]]
        need(c["pin"] in ("D", "S"), f"{name}: only source/drain collectors supported")
        width = scalar(dev["params"]["w"]) * 1e6
        limit = c["limit_um"] if c["limit_um"] is not None else 1.25
        need(width <= 1024 * limit, f"{name}: unsupported tap count")
        n = max(1, math.ceil(width / (2 * limit)))
        c.update(finger_um=width, limit_um=limit, taps_um=[width * (i + 0.5) / n for i in range(n)])
    if footprints is not None:
        from footprints import fit
        fit(plan, roles, footprints)
    result = check(plan, reference)
    need(not result["first_blocked_gate"], f"OTA5 plan blocked: {result['issues']} {result['unknown']}")
    return plan
