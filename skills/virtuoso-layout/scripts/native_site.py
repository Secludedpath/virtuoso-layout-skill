"""Site mapping and isolated batch source fragments. No subprocess or CIW access."""
import json
from pathlib import Path
import re

from layout_ir import digest
from plan_source import loads, need, scalar


def mapping_sha256(site):
    """New candidate names may differ. Probe, write and read must agree on all mappings."""
    return digest({k:v for k,v in site.items() if k != "library"})


def ident(name):
    """Library, cell, view and CDF keys never contain paths or code."""
    need(isinstance(name, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", name),
         "expected a simple OA identifier")
    return name


def quote(text):
    need(isinstance(text, str) and text and text.isascii() and text.isprintable(),
         "expected printable SKILL text")
    return json.dumps(text)


def validate(site):
    fields = {"schema_version", "tech", "library", "view", "layers", "pin_purpose",
              "label_purpose", "vias", "devices", "probe_layers"}
    need(isinstance(site, dict) and set(site) == fields and type(site["schema_version"]) is int
         and site["schema_version"] == 1, "expected site schema 1")
    for key in ("tech", "library", "view", "pin_purpose", "label_purpose"):
        ident(site[key])
    need(site["library"] != site["tech"], "candidate cannot be a technology library")
    layers = site["layers"]
    need(isinstance(layers, dict) and layers, "empty metal mapping")
    for layer, pair in layers.items():
        ident(layer)
        need(isinstance(pair, list) and len(pair) == 2 and
             len({ident(pair[1]), site["pin_purpose"], site["label_purpose"]}) == 3,
             "drawing, pin and label must have distinct purposes")
        ident(pair[0])
    need(len({pair[0] for pair in layers.values()}) == len(layers), "ambiguous metal mapping")
    vias = site["vias"]
    need(isinstance(vias, dict) and len({ident(v) for v in vias.values()}) == len(vias),
         "ambiguous via mapping")
    for pair in vias:
        metals = pair.split(":")
        need(len(metals) == len(set(metals)) == 2 and set(metals) <= layers.keys(), "bad via pair")
    probe = site["probe_layers"]
    models = site["devices"]
    need(models and set(probe) in ({"core", "well"}, {"core", "well", "implant"})
         and set(probe["well"]) == set(models)
         and isinstance(probe["core"], list) and probe["core"], "bad probe layer mapping")
    for layer in probe["core"] + list(probe["well"].values()) + probe.get("implant", []):
        ident(layer)
    seen = set()
    for model, dev in models.items():
        ident(model)
        need(set(dev) == {"lib", "cell", "view", "cdf", "allowed_orients"}, "bad device mapping")
        key = tuple(ident(dev[f]) for f in ("lib", "cell", "view"))
        need(key not in seen and key[0] != site["library"], "ambiguous or unsafe master")
        seen.add(key)
        choices = dev["allowed_orients"]
        need(isinstance(choices, list) and choices and len(set(choices)) == len(choices)
             and set(choices) <= {"R0", "MX", "MY", "R180"}, "bad allowed orientations")
        cdf = dev["cdf"]
        need(set(cdf) == {"w", "l", "nf", "m"}, "require four MOS CDF maps")
        for field, pair in cdf.items():
            need(isinstance(pair, list) and len(pair) == 2 and
                 pair[1] in ({"float", "string"} if field in ("w", "l") else {"int", "float", "string"}),
                 "invalid CDF type")
        need(len({ident(p[0]) for p in cdf.values()}) == len(cdf), "duplicate CDF mapping")
    return site


def batch_argv(stem, script=None):
    """Command template only. Run stages separately in new, private working directories."""
    ident(stem)
    return ["virtuoso", "-nocdsinit", "-nograph", "-cdslib", "cds.lib", "-log",
            stem + ".log", "-restore", Path(script).name if script else stem + ".il"]


def batch(body):
    """Mirror's errset/unwindProtect pattern. Emit DONE only after successful cleanup."""
    return r'''; Isolated batch only. Never load in a shared session.
let((cv master tf fp ok)
  ok=errset(unwindProtect(progn(
''' + body + r'''
    t
  ) progn(
    when(master dbClose(master))
    when(cv dbClose(cv))
  )) t)
  when(fp
    when(ok fprintf(fp "DONE\n"))
    close(fp))
  if(ok then printf("BATCH_DONE\n") else printf("BATCH_FAILED\n"))
)
exit()
'''


def new_view(site, cell, *, probe=False):
    """Never reuse a library, even when the requested view does not exist."""
    lib = ident(site["library"] + ("_probe" if probe else ""))
    return f'''  let((lib cell view tech path target)
    lib={quote(lib)} cell={quote(ident(cell))} view={quote(site["view"])} tech={quote(site["tech"])}
    path=strcat(getWorkingDir() "/" lib)
    when(ddGetObj(lib) || isDir(path) || isFile(path) error("Candidate library already exists"))
    unless(ddGetObj(tech) error("Missing technology"))
    target=ddCreateLib(lib path)
    unless(target && target~>readPath==path error("Unexpected library path"))
    unless(techBindTechFile(target tech) && techGetTechLibName(target)==tech error("Wrong technology"))
    tf=techGetTechFile(target)
    unless(tf error("Missing technology data"))
    when(ddGetObj(lib cell view) error("Existing view is protected"))
    cv=dbOpenCellViewByType(lib cell view "maskLayout" "w")
    unless(cv && cv~>mode!="r" error("Candidate creation failed"))
  )'''


def _param(field, value, kind):
    if field in ("w", "l"):
        value = str(value)
        need(value.isascii() and scalar(value) > 0, "invalid MOS dimension")
        return quote(value) if kind == "string" else repr(scalar(value))
    need(type(value) is int and value == 1, "PCell must be one expanded unit")
    return {"string": '"1"', "int": "1", "float": "1.0"}[kind]


def pcell(dev, name, xy, orient, resolved):
    """The caller supplies a local inst variable and a validated numeric xy expression."""
    need(set(resolved) == set(dev["cdf"]), "unmapped CDF fields")
    need(orient in dev["allowed_orients"], "orientation not permitted by site")
    args = []
    for field in ("m", "l", "nf", "w"):
        key, kind = dev["cdf"][field]
        args.append(f"list({quote(key)} {quote(kind)} {_param(field, resolved[field], kind)})")
    master = " ".join(quote(dev[k]) for k in ("lib", "cell", "view"))
    # Never evaluate a callback supplied by the site JSON. Only CDF callback
    # strings from the bound master are evaluated in a separate licensed batch.
    return f'''  let((args cdfgData cdfgForm p cb)
    master=dbOpenCellViewByType({master} "" "r")
    unless(master error("Missing layout master"))
    args=list({" ".join(args)})
    inst=dbCreateParamInst(cv master {quote(name)} {xy} {quote(orient)} 1 args)
    unless(inst && inst~>master~>superMaster error("Expected editable PCell"))
    cdfgData=cdfGetInstCDF(inst)
    unless(cdfgData error("Missing CDF"))
    when(cdfgData~>formInitProc && cdfgData~>formInitProc!=""
      funcall(concat(cdfgData~>formInitProc) cdfgData))
    foreach(entry args
      p=get(cdfgData car(entry))
      unless(p error("Missing CDF field"))
      p~>value=caddr(entry)
      cb=p~>callback
      when(cb && cb!="" unless(errset(evalstring(cb) t) error("CDF callback failed"))))
    cdfUpdateInstParam(inst)
    dbClose(master) master=nil
  )'''


def read(path):
    return loads(Path(path).read_bytes())


def write_new(path, text):
    with Path(path).open("x", encoding="utf8", newline="\n") as f:
        f.write(text)
