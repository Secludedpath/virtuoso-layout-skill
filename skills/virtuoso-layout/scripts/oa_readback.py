"""Compile a read-only batch or normalize its TSV. Never consumes candidate geometry."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

from layout_ir import digest
from native_site import batch, batch_argv, ident, mapping_sha256, quote, read, validate, write_new
from plan_source import need, scalar


_HELPERS = r'''
procedure(vrCoord(x scale)
  let((n)
    n=round(x*scale)
    when(abs(n-x*scale)>1e-6 error("Nonintegral coordinate"))
    n))
procedure(vrXY(fp xy scale)
  fprintf(fp "\t%d\t%d" vrCoord(xCoord(xy) scale) vrCoord(yCoord(xy) scale)))
procedure(vrBox(fp box scale)
  vrXY(fp car(box) scale)
  vrXY(fp cadr(box) scale)
  fprintf(fp "\n"))
procedure(vrCount(v name index)
  let((p default)
    p=assoc(name v~>viaHeader~>overrideParams)
    default=nth(index v~>viaHeader~>viaDef~>params)
    if(p then cadr(p) else default)))
'''


def readback_skill(site, top):
    """Reopen by name in a fresh process. No write-mode branch or CDF callback."""
    validate(site)
    q = quote
    masters = []
    for model,dev in sorted(site["devices"].items()):
        test = " && ".join("i~>"+key+"=="+q(dev[field]) for key,field in
                           (("libName","lib"),("cellName","cell"),("viewName","view")))
        masters.append(f'      when({test}\n        model={q(model)}')
        for name,(key,_) in sorted(dev["cdf"].items()):
            masters.append(f'        fprintf(fp "CDF\\t%s\\t%s\\t%L\\n" i~>name {q(name)} get(cc {q(key)})~>value)')
        masters.append("      )")
    lib,view,cell = q(site["library"]),q(site["view"]),q(ident(top))
    body = rf'''
  unless(ddGetObj({lib} {cell} {view}) error("Missing saved layout"))
  cv=dbOpenCellViewByType({lib} {cell} {view} "maskLayout" "r")
  unless(cv && cv~>mode=="r" error("Read-only open failed"))
  tf=techGetTechFile(cv)
  when(isFile("readback.tsv") error("Readback exists"))
  fp=outfile("readback.tsv")
  unless(fp && tf error("Missing tech file or output"))
  let((scale cc model)
    scale=cv~>DBUPerUU
    fprintf(fp "OA\t%s\t%s\t%s\t%s\t%d\t%d\t%s\n" cv~>libName cv~>cellName cv~>viewName
      techGetTechLibName(ddGetObj(cv~>libName)) scale vrCoord(techGetMfgGridResolution(tf) scale)
      "{digest(site)}")
    when(cv~>mosaics error("Unexpected mosaic"))
    foreach(i cv~>instances
      model=nil cc=cdfGetInstCDF(i)
      {chr(10).join(masters)}
      unless(model error("Unmapped master"))
      fprintf(fp "INST\t%s\t%s\t%s" i~>name model i~>orient)
      vrXY(fp i~>xy scale)
      vrBox(fp i~>bBox scale)
      foreach(it i~>instTerms
        fprintf(fp "END\t%s\t%s\t%s\n" i~>name it~>term~>name it~>net~>name))
      foreach(tm i~>master~>terminals
        foreach(pn tm~>pins foreach(f pn~>figs
          when(f~>objType=="rect"
            fprintf(fp "ACCESS\t%s\t%s\t%s" i~>name tm~>name f~>layerName)
            vrBox(fp dbTransformBBox(f~>bBox i~>transform) scale))))))
    foreach(v cv~>vias
      unless(v~>orient=="R0" error("Unexpected via transform"))
      fprintf(fp "VIA\t%s\t%s\t%d\t%d" v~>net~>name v~>viaHeader~>viaDef~>name
        vrCount(v "cutRows" 3) vrCount(v "cutColumns" 4))
      vrXY(fp v~>origin scale)
      fprintf(fp "\n"))
    foreach(f cv~>shapes
      cond(
        (f~>objType=="rect"
          fprintf(fp "RECT\t%s\t%s\t%s" f~>net~>name f~>layerName f~>purpose)
          vrBox(fp f~>bBox scale))
        (f~>objType=="label"
          fprintf(fp "LABEL\t%s\t%s\t%s" f~>theLabel f~>layerName f~>purpose)
          vrXY(fp f~>xy scale)
          fprintf(fp "\n"))
        (t error("Unsupported top-level shape"))))
    foreach(tm cv~>terminals
      foreach(pn tm~>pins foreach(f pn~>figs
        fprintf(fp "PORT\t%s\t%s\t%s\t%s" tm~>name tm~>net~>name f~>layerName f~>purpose)
        vrBox(fp f~>bBox scale))))
  )'''
    return _HELPERS + batch(body)


def normalize(site, top, table, archive, ir_sha256, parent_ports=None):
    """Decode database facts only. A separately recorded IR hash binds the intended run."""
    validate(site)
    need(re.fullmatch("[a-f0-9]{64}",ir_sha256) and archive, "need IR digest and nonempty OA")
    rows = [line.split("\t") for line in table.splitlines()]
    need(len(rows)>2 and rows[-1]==["DONE"], "incomplete readback")
    tag,lib,cell,view,tech,scale,grid,binding = rows[0]
    need((tag,lib,cell,view,tech,binding)==("OA",site["library"],ident(top),site["view"],
                                             site["tech"],digest(site)), "wrong site or cell")
    layers = {name:k for k,(name,_) in site["layers"].items()}
    defs = {v:k.split(":") for k,v in site["vias"].items()}
    instances, ports, labels = {},{},{}
    params, pins, access = defaultdict(dict),defaultdict(dict),defaultdict(list)
    shapes, vias, pin_figs = [],[],[]
    def unique(d,k,v):
        need(k not in d, "duplicate observation "+k)
        d[k] = v
    def point(a):
        need(len(a)==2, "invalid point")
        return list(map(int,a))
    def box(a):
        values = list(map(int,a))
        need(len(a)==4 and all(values[i]<values[i+2] for i in (0,1)), "invalid observed rectangle")
        return values
    for tag,*r in rows[1:-1]:
        if tag=="INST":
            uid,model,orient,x,y,*bounds = r
            need(model in site["devices"], "unknown model")
            unique(instances,uid,dict(model=model,orient=orient,origin_xy=point([x,y]),box=box(bounds)))
        elif tag=="CDF":
            uid,k,v = r
            raw = str(json.loads(v)) if v.startswith('"') else v
            val = scalar(raw)
            need(val>0 and (k in ("w","l") or (k in ("m","nf") and val.is_integer())), "bad CDF")
            unique(params[uid],k,raw if k in ("w","l") else int(val))
        elif tag=="END":
            uid,k,net = r
            unique(pins[uid],k,net)
        elif tag=="ACCESS":
            uid,pin,layer,*bounds = r
            need(uid in instances and pin in ("D","G","S","B"), "unmapped terminal")
            if layer in layers:
                access[uid+"."+pin].append(dict(layer=layers[layer],box=box(bounds)))
        elif tag=="VIA":
            net,name,n,m,*xy = r
            lo,hi = defs[name]
            need(min(int(n),int(m))>0,"empty via array")
            vias.append(dict(net=net,xy=point(xy),lower=lo,upper=hi,rows=int(n),cols=int(m)))
        elif tag=="RECT":
            net,layer,purpose,*bounds = r
            item = dict(net=net,layer=layers[layer],box=box(bounds))
            if purpose==site["pin_purpose"]:
                pin_figs.append(item)
            else:
                need(purpose==site["layers"][layers[layer]][1], "unexpected metal purpose")
                shapes.append(item)
        elif tag=="LABEL":
            name,layer,purpose,*xy = r
            need(purpose==site["label_purpose"], "unexpected label purpose")
            unique(labels,name,(layers[layer],point(xy)))
        elif tag=="PORT":
            name,net,layer,purpose,*bounds = r
            need(purpose==site["pin_purpose"], "unexpected pin purpose")
            unique(ports,name,dict(net=net,layer=layers[layer],box=box(bounds)))
        else:
            raise ValueError("unrecognized readback record "+tag)
    need(instances and instances.keys()==params.keys()==pins.keys(), "incomplete instance readback")
    need(ports and ports.keys()==labels.keys() and
         sorted(map(digest,pin_figs))==sorted(map(digest,ports.values())), "unmatched pin or label")
    for uid,instance in instances.items():
        instance.update(resolved_params=params[uid],pins=pins[uid])
    for name,port in ports.items():
        layer,xy = labels[name]
        need(port["layer"]==layer, "label layer mismatch")
        port.update(xy=xy)
    observed = dict(top=cell,tech=tech,dbu_per_um=int(scale),grid=int(grid),instances=instances,
                    terminals=dict(access),ports=ports,shapes=shapes,vias=vias)
    if parent_ports is not None:
        observed["parent_ports"] = parent_ports
    return dict(kind="NORMALIZED_OA_V1", ir_sha256=ir_sha256, oa_sha256=digest(archive),
                mapping_sha256=mapping_sha256(site),
                observed=observed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("site","out","table","oa","parent-ports"):
        parser.add_argument("--"+key,type=Path,required=key in ("site","out"))
    parser.add_argument("--top",required=True)
    parser.add_argument("--ir-sha256")
    args = parser.parse_args(argv)
    try:
        site = read(args.site)
        if args.table:
            need(args.oa and args.ir_sha256, "need --oa and --ir-sha256")
            result = normalize(site,args.top,args.table.read_text(encoding="utf8"),
                               args.oa.read_bytes(), args.ir_sha256,
                               read(args.parent_ports) if args.parent_ports else None)
            write_new(args.out,json.dumps(result,indent=2)+"\n")
            print(json.dumps(dict(kind=result["kind"],oa_sha256=result["oa_sha256"])))
        else:
            need(not (args.oa or args.ir_sha256 or args.parent_ports), "need --table for normalization")
            write_new(args.out,readback_skill(site,args.top))
            print(json.dumps(dict(scope="TEXT_ONLY",batch_template=batch_argv("readback",args.out))))
        return 0
    except (ValueError,OSError,KeyError,IndexError,TypeError,AttributeError,ArithmeticError) as exc:
        print(json.dumps(dict(status="ERROR",reason=str(exc))),file=sys.stderr)
        return 2


if __name__=="__main__":
    sys.exit(main())
