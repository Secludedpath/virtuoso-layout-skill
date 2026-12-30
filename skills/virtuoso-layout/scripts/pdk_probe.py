"""Emit an isolated scratch PCell probe, or normalize its complete TSV. No execution."""
import argparse
from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
import sys

import footprints
from layout_ir import LAYERS, digest
from native_site import batch, batch_argv, mapping_sha256, new_view, pcell, quote, read, validate, write_new
from plan_source import need, scalar


def specifications(plan):
    """Deduplicate source multiplicities, then measure each distinct expanded PCell once."""
    unique = defaultdict(set)
    for dev in plan["devices"].values():
        p = dev["params"]
        need(dev["kind"] == "M" and not set(p) - {"w", "l", "m", "nf", "mult"},
             "probe supports evaluated unit MOS parameters only")
        m, nf = (scalar(p.get(k, "1")) for k in ("m", "nf"))
        need(m.is_integer() and nf.is_integer() and min(m, nf) > 0 and dev["units"] == m*nf,
             "invalid unit count")
        sig = footprints.signature(dev["model"], p)
        unique[sig].add((int(nf), int(m)))
    need(unique, "empty device list")
    return {f"U{i}": dict(model=k[0], source_units=sorted(counts),
                          params=dict(w=str(k[1]), l=str(k[2]), nf=1, m=1))
            for i, (k, counts) in enumerate(sorted(unique.items()))}


# The standard via parameter layout is a site qualification item. Reject
# non-square cuts, offsets and anisotropic enclosures instead of averaging.
_HELPERS = r'''
procedure(vlInt(x scale)
  let((n)
    n=round(x*scale)
    when(abs(n-x*scale)>1e-6 error("Non-integral DBU"))
    n))
procedure(vlBox(fp b scale)
  fprintf(fp "\t%d\t%d\t%d\t%d\n"
    vlInt(xCoord(car(b)) scale) vlInt(yCoord(car(b)) scale)
    vlInt(xCoord(cadr(b)) scale) vlInt(yCoord(cadr(b)) scale)))
procedure(vlVia(fp via key scale)
  let((p s a b)
    p=via~>viaHeader~>viaDef~>params
    unless(length(p)>=11 error("Unknown standard via parameter format"))
    foreach(i list(8 9 10)
      unless(car(nth(i p))==0 && cadr(nth(i p))==0 error("Offset via unsupported")))
    s=nth(5 p) a=nth(6 p) b=nth(7 p)
    fprintf(fp "VIA\t%s\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\n" key
      vlInt(nth(1 p) scale) vlInt(nth(2 p) scale)
      vlInt(car(s) scale) vlInt(cadr(s) scale)
      vlInt(car(a) scale) vlInt(cadr(a) scale)
      vlInt(car(b) scale) vlInt(cadr(b) scale))))
'''


def probe_skill(plan, site):
    validate(site)
    specs = specifications(plan)
    mapping = site["probe_layers"]
    q = quote
    core = "list(" + " ".join(map(q, mapping["core"])) + ")"
    metals = "list(" + " ".join(sorted(q(pair[0]) for pair in site["layers"].values())) + ")"
    body = [new_view(site, "Measure", probe=True),
            '  when(isFile("probe.tsv") error("Existing probe is protected"))',
            '  fp=outfile("probe.tsv")',
            '  unless(fp error("Cannot open table"))',
            '  let((scale inst via dev cc)',
            '    scale=cv~>DBUPerUU',
            f'    fprintf(fp "SOURCE\\t{digest([site, specs])}\\n")',
            r'    fprintf(fp "DBU\t%d\t%d\n" scale vlInt(techGetMfgGridResolution(tf) scale))']
    for layer, (name, _) in sorted(site["layers"].items()):
        body += [f'    fprintf(fp "RULE\\t%s\\t%d\\t%d\\n" {q(layer)}',
                 f'      vlInt(techGetSpacingRule(tf "minWidth" {q(name)}) scale)',
                 f'      vlInt(techGetSpacingRule(tf "minSpacing" {q(name)}) scale))']
    for tag, layers in (("WELL", set(mapping["well"].values())), ("IMPLANT", mapping.get("implant", []))):
        for layer in sorted(layers):
            body += [f'    fprintf(fp "{tag}\\t%s\\t%d\\n" {q(layer)}',
                     f'      vlInt(techGetSpacingRule(tf "minSpacing" {q(layer)}) scale))']
    for pair, name in sorted(site["vias"].items()):
        body += [f'    via=dbCreateVia(cv techFindViaDefByName(tf {q(name)}) 0:0 "R0" nil)',
                 '    unless(via error("Missing via"))',
                 f'    vlVia(fp via {q(pair)} scale)']
    for uid, sample in specs.items():
        model = sample["model"]
        dev = site["devices"][model]
        body += [pcell(dev, uid, "0:0", "R0", sample["params"]),
                 f'    dev={q(uid)}',
                 '    cc=cdfGetInstCDF(inst)',
                 r'    fprintf(fp "BBOX\t%s" dev) vlBox(fp inst~>master~>bBox scale)']
        for field, (key, _) in sorted(dev["cdf"].items()):
            body.append(f'    fprintf(fp "PARAM\\t%s\\t%s\\t%L\\n" dev {q(field)} get(cc {q(key)})~>value)')
        body += [r'    foreach(f inst~>master~>shapes',
                 f'      when(member(f~>layerName {core})',
                 r'        fprintf(fp "CORE\t%s" dev) vlBox(fp f~>bBox scale))',
                 f'      when(f~>layerName=={q(mapping["well"][model])}',
                 r'        fprintf(fp "WELLBOX\t%s" dev) vlBox(fp f~>bBox scale)))',
                 '    foreach(tm inst~>master~>terminals',
                 '      foreach(pn tm~>pins foreach(f pn~>figs',
                 f'        when(member(f~>layerName {metals})',
                 '          unless(f~>objType=="rect" error("Unsupported terminal geometry"))',
                 r'          fprintf(fp "PIN\t%s\t%s\t%s" dev tm~>name f~>layerName)',
                 '          vlBox(fp f~>bBox scale)))))']
    body += ['  )']
    return _HELPERS + batch("\n".join(body))


def _envelope(boxes):
    need(boxes and all(a < c and b < d for a,b,c,d in boxes), "missing or invalid geometry")
    return [fn(points) for fn,points in zip((min, min, max, max), zip(*boxes))]


def normalize(plan, site, table):
    """No PDK assumptions for missing values. LAYERS is for the independent preview only."""
    validate(site)
    specs = specifications(plan)
    rows = [line.split("\t") for line in table.splitlines()]
    need(len(rows) > 3 and rows[0] == ["SOURCE", digest([site, specs])] and rows[-1] == ["DONE"],
         "stale or incomplete probe table")
    tag, scale, grid = rows[1]
    need(tag == "DBU", "missing DBU")
    rules = dict(min_width={}, min_space={}, min_well_space={}, min_implant_space={},
                 via_enclosure={}, vias={})
    result = dict(schema_version=1, tech=site["tech"], mapping_sha256=mapping_sha256(site),
                  dbu_per_um=int(scale), grid=int(grid),
                  layers=deepcopy(LAYERS), rules=rules, devices={})
    shapes = {uid: defaultdict(list) for uid in specs}
    params = {uid: {} for uid in specs}
    metals = {pair[0]: layer for layer,pair in site["layers"].items()}
    mapping = site["probe_layers"]

    def put(items, key, value):
        need(key not in items, f"duplicate probe row {key}")
        items[key] = value

    for kind, key, *values in rows[2:-1]:
        if kind == "RULE":
            width, space = map(int, values)
            put(rules["min_width"], key, width)
            put(rules["min_space"], key, space)
        elif kind in ("WELL", "IMPLANT"):
            space, = map(int, values)
            need(space >= 0, "invalid spacing")
            put(rules["min_"+kind.lower()+"_space"], key, space)
        elif kind == "VIA":
            need(key == "M1:M2", "Step A requires the M1:M2 via")
            w, h, x, y, a, b, c, d = map(int, values)
            need(w == h and x == y and a == b and c == d, "anisotropic via unsupported")
            put(rules["vias"], key, dict(size=w, pitch=w+x))
            rules["via_enclosure"].update(M1=a, M2=c)
        elif kind == "PARAM":
            name, token = values
            value = json.loads(token) if token.startswith('"') else token
            number = scalar(value)
            if name in ("nf", "m"):
                need(number == 1, "unexpected PCell expansion")
                value = 1
            put(params[key], name, value)
        elif kind in ("CORE", "BBOX", "WELLBOX"):
            shapes[key][kind].append(list(map(int, values)))
        elif kind == "PIN":
            pin, name, *dims = values
            if name in metals:
                need(pin in ("D", "G", "S", "B"), "unsupported MOS pin")
                shapes[key][pin].append(dict(layer=metals[name], box=list(map(int, dims))))
        else:
            raise ValueError("unknown probe row " + kind)
    need(set(rules["min_width"]) == set(site["layers"]) and set(rules["vias"]) == set(site["vias"])
         and set(rules["min_well_space"]) == set(mapping["well"].values())
         and set(rules["min_implant_space"]) == set(mapping.get("implant", [])), "incomplete probe rules")
    for uid, sample in specs.items():
        model, geo = sample["model"], shapes[uid]
        need(footprints.signature(model, sample["params"]) == footprints.signature(model, params[uid]),
             f"{uid} callback changed dimensions")
        box, = geo["BBOX"]
        result["devices"][uid] = dict(
            model=model, resolved_params=params[uid], bbox=box, core_box=_envelope(geo["CORE"]),
            well_box=_envelope(geo["WELLBOX"]) if geo["WELLBOX"] else None,
            well_type=mapping["well"][model], allowed_orients=site["devices"][model]["allowed_orients"],
            terminals={p: sorted(geo[p], key=lambda t:(t["layer"], t["box"])) for p in "DGSB"})
    result["probe_sha256"] = digest(result)
    return footprints.validate(result)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("site", "plan", "out", "table"):
        parser.add_argument("--"+flag, type=Path, required=flag != "table")
    args = parser.parse_args(argv)
    try:
        plan, site = read(args.plan), read(args.site)
        if args.table:
            data = normalize(plan, site, args.table.read_text(encoding="utf8"))
            write_new(args.out, json.dumps(data, indent=2) + "\n")
            print(json.dumps(dict(scope="NORMALIZED_TABLE", probe_sha256=data["probe_sha256"])))
        else:
            text = probe_skill(plan, site)
            write_new(args.out, text)
            print(json.dumps(dict(scope="TEXT_ONLY", batch_template=batch_argv("probe", args.out),
                                  il_sha256=digest(text.encode()), specs=specifications(plan))))
        return 0
    except (OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError, AttributeError) as exc:
        print(json.dumps(dict(status="ERROR", reason=str(exc))), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
