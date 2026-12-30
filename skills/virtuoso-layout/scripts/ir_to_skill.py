"""Compile a screened native candidate into isolated SKILL text, never run it."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import sys

from layout_ir import digest, metal
from native_site import batch, batch_argv, ident, mapping_sha256, new_view, pcell, quote, read, validate, write_new
from plan_source import need


def _coordinates(scale, grid):
    need(all(type(x) is int and 0 < x < 2**31 for x in (scale, grid)), "invalid DBU scale/grid")

    def um(x):
        need(type(x) is int and abs(x) < 2**31 and x % grid == 0, f"invalid or off-grid DBU {x}")
        value = Decimal(x) / Decimal(scale)
        n, d = value.as_integer_ratio()
        need(n * scale == x * d, "inexact decimal DBU conversion")
        return format(value, "f")

    def point(xy):
        need(isinstance(xy, list) and len(xy) == 2, "invalid point")
        return f"list({um(xy[0])} {um(xy[1])})"

    def rect(box):
        need(len(box) == 4 and box[0] < box[2] and box[1] < box[3], "empty rectangle")
        return f"list({point(box[:2])} {point(box[2:])})"

    return um, point, rect


def _attach(net):
    return (f'    unless(fig error("Figure creation failed"))\n'
            f'    dbAddFigToNet(fig dbMakeNet(cv {quote(net)}))\n'
            f'    unless(fig~>net~>name=={quote(net)} error("Net attachment failed"))')


def _contains(r, box):
    return all(r[i] <= box[i] and r[i+2] >= box[i+2] for i in (0, 1))


def compile_skill(ir, site):
    """Low-level pure emitter. For evidence checks use compile_package or the CLI."""
    validate(site)
    need(ir["scope"] == "NATIVE_CANDIDATE" and ir["ir_version"] == 1
         and re.fullmatch("[a-f0-9]{64}", ir["footprints_sha256"]), "need footprint-backed IR")
    need(ir["tech"] == site["tech"], "site/IR technology mismatch")
    if "mapping_sha256" in ir:
        need(ir["mapping_sha256"] == mapping_sha256(site), "site mapping changed since probe")
    need(not ir.get("guard_rings"), "guard rings require a separately verified adapter")
    need(ir["instances"] and ir["segments"] and ir["ports"], "incomplete native IR")
    scale, grid = ir["dbu_per_um"], ir["grid"]
    um, point, rect = _coordinates(scale, grid)
    body = [f'  ; HOLD, IR {digest(ir)} site {digest(site)}',
            new_view(site, ir["top"]),
            f'  unless(cv~>DBUPerUU=={scale} && abs(techGetMfgGridResolution(tf)*{scale}-{grid})<1e-6',
            '    error("Probe scale or manufacturing grid changed"))',
            '  let((inst fig net term viaDef)']
    for uid, u in sorted(ir["instances"].items()):
        need(u["orient"] in u["allowed_orients"] and u["spec_key"], f"invalid footprint {uid}")
        need(set(u["pins"]) == set("DGSB"), f"invalid MOS terminals {uid}")
        body.append(pcell(site["devices"][u["model"]], uid, point(u["origin_xy"]),
                          u["orient"], u["resolved_params"]))
        for pin, net in sorted(u["pins"].items()):
            body.append(f'    unless(dbCreateConnByName(dbMakeNet(cv {quote(net)}) inst {quote(pin)})'
                        ' error("Terminal attachment failed"))')

    metals = {}
    seen = set()
    for s in sorted(ir["segments"], key=lambda row: row["id"]):
        net, layer, width = s["net"], s["layer"], s["width"]
        need(s["id"] not in seen, "duplicate geometry ID")
        seen.add(s["id"])
        point(s["a"])
        point(s["b"])
        need((s["a"][0] == s["b"][0]) != (s["a"][1] == s["b"][1]), "non-Manhattan segment")
        need(type(width) is int and width >= ir["rules"]["min_width"][layer]
             and width % (2*grid) == 0, "invalid wire width")
        box = metal(s)
        metals.setdefault((net, layer), []).append(box)
        name, purpose = site["layers"][layer]
        body.append(f'    fig=dbCreateRect(cv list({quote(name)} {quote(purpose)}) {rect(box)})')
        body.append(_attach(net))

    for v in sorted(ir["vias"], key=lambda row: row["id"]):
        pair = v["lower"] + ":" + v["upper"]
        rows, cols = v.get("rows", 1), v.get("cols", 1)
        need(v["id"] not in seen, "duplicate geometry ID")
        seen.add(v["id"])
        need(v["size"] == ir["rules"]["vias"][pair]["size"] and
             all(type(n) is int and n > 0 for n in (rows, cols)), "bad via definition or array")
        body += [f'    viaDef=techFindViaDefByName(tf {quote(site["vias"][pair])})',
                 '    unless(viaDef error("Missing via definition"))',
                 f'    fig=dbCreateVia(cv viaDef {point(v["xy"])} "R0" '
                 f'list(list("cutRows" {rows}) list("cutColumns" {cols})))',
                 _attach(v["net"])]

    for n, port in sorted(ir["ports"].items()):
        layer, box, xy = port["layer"], port["box"], port["xy"]
        need(n == port["net"] and _contains(box, xy+xy)
             and any(_contains(r, box) for r in metals.get((n, layer), [])), f"unbacked pin {n}")
        name = quote(site["layers"][layer][0])
        height = um(min(box[2]-box[0], box[3]-box[1]))
        body += [f'    net=dbMakeNet(cv {quote(n)})',
                 f'    term=dbCreateTerm(net {quote(n)} "inputOutput")',
                 f'    fig=dbCreateRect(cv list({name} {quote(site["pin_purpose"])}) {rect(box)})',
                 _attach(n),
                 f'    unless(term && dbCreatePin(net fig {quote(n)} term) error("Pin creation failed"))',
                 f'    unless(dbCreateLabel(cv list({name} {quote(site["label_purpose"])}) '
                 f'{point(xy)} {quote(n)} "centerCenter" "R0" "roman" {height}) error("Label failed"))']
    body += ['  )', '  unless(dbSave(cv) error("Save failed"))']
    return batch("\n".join(body))


def compile_package(path, site, packing=None):
    """Re-screen geometry. Binding evidence is necessary but never authenticates the source."""
    import ir_verify
    import ir_gds

    path = Path(path)
    ir = read(path)
    plan, geo, rc = (read(path.parent / name) for name in ("plan.json", "geometry.json", "estimate.json"))
    need(digest(plan) == ir["plan_sha256"], "stale plan")
    need(geo["ir_sha256"] == rc["ir_sha256"] == digest(ir), "stale geometry or RC report")
    need(geo["status"] == "PASS" and not geo["issues"], "geometry blocked")
    need(rc["status"] in ("PASS", "UNKNOWN") and (rc["status"] != "PASS" or not rc["issues"]),
         "RC budget blocked")
    check = ir_verify.verify(ir, plan, (packing or {}).get(ir["candidate"], {}))
    need(check["status"] == "PASS" and digest(check) == digest(geo),
         "geometry replay failed or changed, check packing inputs")
    readback = ir_gds.compare(ir,path.parent/"synthetic.gds")
    need(readback["status"] == "PASS" and digest(readback) == digest(read(path.parent/"readback.json")),
         "synthetic GDS replay failed or changed")
    text = compile_skill(ir, site)
    return text, dict(scope="TEXT_ONLY", release="HOLD", rc=rc["status"], ir_sha256=digest(ir),
                      site_sha256=digest(site), il_sha256=digest(text.encode()),
                      library=site["library"], cell=ir["top"], view=site["view"])


def stream_argv(directory, site, top, oa_sha256):
    """Step B preflight only. Require an unchanged, unlocked candidate in a private run."""
    validate(site)
    root = Path(directory).resolve(strict=True)
    lib, view = site["library"], site["view"]
    oa = root / lib / ident(top) / view / "layout.oa"
    need(oa.resolve(strict=True) == oa and oa.stat().st_size and digest(oa.read_bytes()) == oa_sha256,
         "missing, redirected or changed OA")
    need(not any((root / lib).rglob("*cdslck*")), "candidate still locked")
    need((root / "layers.map").is_file() and
         not any((root / p).exists() for p in ("candidate.gds", "xstream.log")),
         "missing layer map or existing stream output")
    return ["strmout", "-library", lib, "-topCell", top, "-view", view, "-strmFile", "candidate.gds",
            "-layerMap", "layers.map", "-runDir", ".", "-logFile", "xstream.log", "-case", "preserve",
            "-convertPin", "geometry", "-convertPcellPin", "geometry", "-flattenVias"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("ir", "site", "out", "packing"):
        parser.add_argument("--"+flag, type=Path, required=flag != "packing")
    args = parser.parse_args(argv)
    try:
        text, summary = compile_package(args.ir, read(args.site), read(args.packing) if args.packing else None)
        summary["batch_template"] = batch_argv("build_candidate", args.out)
        write_new(args.out, text)
        print(json.dumps(summary, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError) as exc:
        print(json.dumps(dict(status="ERROR", reason=str(exc))), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
