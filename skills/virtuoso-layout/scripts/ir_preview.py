"""Render a synthetic OTA IR as a standalone SVG. No PDK or display required."""
from collections import Counter
from html import escape
from pathlib import Path
from xml.etree import ElementTree

from layout_ir import metal, square, cut_centers


PALETTE = ("#f59178", "#67c7ff", "#95efca", "#ffc66e", "#d4a4ff", "#fc91c5",
           "#f3ee92", "#8c9aff")
BLUE, MUTED, INK, BG = "#8daac4", "#abc2d4", "#ecf5ff", "#0b1623"


def compact(name, limit):
    name = str(name)
    if len(name) <= limit:
        return name
    return name[:limit//2] + "…" + name[1 - (limit-limit//2):]


def write(ir, path):
    """Write immutable preview geometry in the IR frame. Labels are annotations."""
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="1040" '
           'viewBox="0 0 1440 1040" font-family="Segoe UI,Arial,sans-serif">',
           '<title>OTA layout • Synthetic routing preview</title>']
    if "rules" in ir:
        out[-1] = '<title>Footprint routing preview</title>'
    emit = out.append

    def text(x, y, label, size=16, color=INK, weight=400, anchor="start", limit=50):
        emit(f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size:.1f}" font-weight="{weight}" '
             f'fill="{color}" text-anchor="{anchor}"><title>{escape(str(label))}</title>'
             f'{escape(compact(label, limit))}</text>')

    def rect(x, y, width, height, color, label="", attrs=""):
        title = f"<title>{escape(label)}</title>" if label else ""
        emit(f'<rect x="{x:.2f}" y="{y:.2f}" width="{width:.2f}" height="{height:.2f}" '
             f'fill="{color}" {attrs}>{title}</rect>')

    def line(x, y, u, v, color):
        emit(f'<path d="M{x:.2f} {y:.2f} L{u:.2f} {v:.2f}" stroke="{color}" fill="none"/>')

    x, y, X, Y = ir["frame"]
    dbu = ir["dbu_per_um"]
    scale = min(790/(X-x), 790/(Y-y))
    left, top = 490 - scale*(X-x)/2, 539 - scale*(Y-y)/2

    def project(point):
        return left+(point[0]-x)*scale, top+(Y-point[1])*scale

    def box(bounds, color, label="", attrs=""):
        a, b = project([bounds[0], bounds[3]])
        c, d = project([bounds[2], bounds[1]])
        rect(a, b, c-a, d-b, color, label, attrs)

    lengths = Counter()
    for seg in ir["segments"]:
        lengths[seg["net"]] += sum(abs(b-a) for a,b in zip(seg["a"], seg["b"]))
    vias = Counter(v["net"] for v in ir["vias"])
    nets = list(dict.fromkeys([*ir["source"]["ports"], *sorted(lengths)]))
    colors = dict(zip(nets, PALETTE, strict=False))
    rect(0, 0, 1440, 1040, BG)
    rect(954, 0, 486, 1040, "#101f30")
    text(42, 48, ir["top"], 31, INK, 650, limit=30)
    title = "FOOTPRINT PREVIEW" if "rules" in ir else "SYNTHETIC OTA"
    text(43, 76, title + "   /   " + str(ir["candidate"]), 16, "#8ce4ce", 650, limit=45)
    text(886, 48, f"{(X-x)/dbu:g} × {(Y-y)/dbu:g} µm", 23, INK, 600, "end")
    text(886, 76, f"{len(ir['instances'])} units    /    {len(ir['vias'])} vias", 16, BLUE, 400, "end")

    for name, group in ir["blocks"].items():
        box(group, "#132539" if name == "input" else "#101e2e",
            name, 'stroke="#304961" stroke-dasharray="6 4"')
        center = project([x, (group[1]+group[3])/2])[1]
        text(left-11, center+5, name.upper(), 14, BLUE, 600, "end")

    for uid, unit in ir["instances"].items():
        polarity = unit["polarity"]
        color = "#2e6872" if polarity == "n" else "#80556d"
        outline = "#85d9d4" if polarity == "n" else "#f4adba"
        box(unit["box"], color, uid + " / " + unit["device"] + " / " + unit["orient"],
            f'stroke="{outline}" stroke-width="1"')
        a, b, c, d = unit["box"]
        cx, cy = project([(a+c)/2, (b+d)/2])
        font = min(15, (d-b)*scale*.65, (c-a)*scale/5)
        text(cx, cy+font*.33, unit["device"], font, INK, 700, "middle", 6)

    for layer in ("M1", "M2"):
        for seg in ir["segments"]:
            if seg["layer"] == layer:
                # A narrow outline keeps unsoldered crossings visually distinct.
                box(metal(seg), colors[seg["net"]], f"{seg['net']} / {layer} / {seg['id']}",
                    f'stroke="{BG}" stroke-width="0.55"')
    for via in ir["vias"]:
        for point in cut_centers(ir,via):
            box(square(point, via["size"]), "white", f"{via['net']} / {via['id']}",
            'stroke="#112638" stroke-width=".45"')
    for uid, term in ir["terminals"].items():
        cx, cy = project(term["xy"])
        title = escape(uid + " / " + term["endpoint"] + " / " + term["net"])
        emit(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{min(3, 90*scale):.2f}" '
             f'stroke="{colors[term["net"]]}" fill="{BG}"><title>{title}</title></circle>')

    # Space annotation callouts separately from the actual, closely pitched pins.
    for side in ("top", "bottom"):
        ports = sorted((p["xy"], n) for n,p in ir["ports"].items() if p["side"] == side)
        for i, (point, net) in enumerate(ports):
            color = colors[net]
            cx, cy = project(point)
            box(ir["ports"][net]["box"], color, net, 'stroke="white" stroke-width="1"')
            tx = left + (X-x)*scale*i/max(1, len(ports)-1)
            dy = -1 if side == "top" else 1
            ty = cy+dy*24
            line(cx, cy, tx, ty, color)
            text(tx, ty+dy*12+5, net, 15, color, 650, "middle", 10)

    text(43, 1010, "Synthetic geometry only. No PDK masks, process checks or electrical signoff.",
         15, MUTED, limit=90)
    text(992, 55, "Routing inventory", 26, INK, 650)
    text(992, 88, "Length sums all segments in the IR.", 16, MUTED)
    for sx, label in ((992, "NET"), (1228, "TYPE"), (1338, "µm"), (1402, "V12")):
        text(sx, 148, label, 14, BLUE, 650, "start" if sx < 1300 else "end")
    for i, net in enumerate(nets):
        cy = 192 + 48*i
        line(992, cy-28, 1402, cy-28, "#2b4054")
        rect(992, cy-8, 21, 5, colors[net])
        text(1026, cy, net, 17, colors[net], 650, limit=15)
        kind = "Port" if net in ir["ports"] else "Local"
        text(1228, cy, kind, 14, MUTED)
        text(1338, cy, f"{lengths[net]/dbu:.2f}", 16, INK, 400, "end")
        text(1402, cy, vias[net], 16, INK, 400, "end")
    text(992, 624, "How to read this view", 21, INK, 650)
    rect(992, 660, 33, 20, "#2e6872")
    rect(1031, 660, 33, 20, "#80556d")
    text(1084, 676, "NMOS / PMOS unit footprints", 16, MUTED)
    rect(1005, 705, 5, 26, PALETTE[1])
    rect(1040, 715, 26, 5, PALETTE[1])
    text(1084, 724, "M1 access / M2 rails" if "rules" in ir else "Vertical M1 / horizontal M2", 16, MUTED)
    rect(1004, 762, 9, 9, "white")
    emit(f'<circle cx="1051" cy="766" r="5" stroke="{PALETTE[1]}" fill="{BG}"/>')
    text(1084, 772, "Via / unit terminal", 16, MUTED)
    line(992, 823, 1402, 823, "#304961")
    text(992, 868, "Colors identify nets.", 17)
    text(992, 903, "Only white cuts connect M1 and M2.", 17)
    text(992, 938, "Hover over a shape for its full name.", 17)
    emit("</svg>")
    svg = "\n".join(out)
    ElementTree.fromstring(svg)
    with Path(path).open("x", encoding="utf-8") as stream:
        stream.write(svg)
