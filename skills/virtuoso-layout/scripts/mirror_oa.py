"""Isolated Virtuoso batch operations. Never attach to a shared GUI."""
import json
import re
import os
import subprocess
import hashlib
from pathlib import Path


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def ident(name):
    require(isinstance(name, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,62}', name),
            '仅支持普通 OA 标识符，检查库、器件、引脚和网名')
    return name


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def q(value):
    return json.dumps(str(value))


def cmd(d, args, log, seconds=120):
    with (d/log).open('xb') as f:
        status = subprocess.run(list(map(str, args)), cwd=str(d), stdout=f,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                timeout=seconds, env=dict(os.environ, CDS_Netlisting_Mode='Analog'))
    require(status.returncode == 0, '{} 退出码 {}，检查 {}'.format(args[0], status.returncode, d/log))


def batch(d, tech, device, body, label, lib=None, cell=None, view='layout'):
    header = '''
let((tech dev lib cell view fp cv master ti cc tf nm p ms pin ok)
 tech=%s dev=%s lib=%s cell=%s view=%s
 errset(unwindProtect(progn(
 fp=outfile("%s.tsv")
 ti=ddGetObj(tech)
 unless(ti error("Missing PDK"))
 tf=techGetTechFile(ti)
 unless(tf error("No technology"))
 cc=cdfGetCellCDF(ddGetObj(tech dev))
 unless(cc error("No CDF"))
''' % (q(ident(tech)), q(ident(device)), q(ident(lib)) if lib else 'nil',
       q(ident(cell)) if cell else 'nil', q(ident(view)), ident(label))
    tail = '''
 fprintf(fp "DONE\\n")
 ) progn(when(fp close(fp)) when(cv dbClose(cv)) when(master dbClose(master)))) t))
exit()
'''
    action = d/(label+'.il')
    action.write_text(header+body+tail)
    log = d/(label+'.log')
    cmd(d, ['virtuoso','-nocdsinit','-nograph','-cdslib',d/'cds.lib','-log',log,'-restore',action], label+'.stdout')
    lines = log.read_text(errors='replace').splitlines()
    errors = [line[:200] for line in lines if re.search(r'\*Error\*|ERROR \(|DB-27[0-9]+.*fail',line)]
    table = d/(label+'.tsv')
    rows = table.read_text().splitlines() if table.is_file() else []
    require(not errors and rows and rows[-1]=='DONE',
            'Virtuoso 未完成 {} {} {}'.format(label, log, errors[:3]))
    return [row.split('\t') for row in rows[:-1]]


PROBE = r'''
 fprintf(fp "VERSION\t%s\n" getVersion(t))
 fprintf(fp "TECH\t%s\t%s\t%.9g\n" tech ti~>readPath techGetMfgGridResolution(tf))
 fprintf(fp "ISOLATION\t%L\n" techGetSpacingRule(tf "minSpacing" @ISO@))
 foreach(pair list(list("minWidth" @M@) list("minSpacing" @M@))
   fprintf(fp "RULE\t%s\t%L\n" car(pair) techGetSpacingRule(tf car(pair) cadr(pair))))
 foreach(p cc~>parameters
   fprintf(fp "CDF\t%s\t%L\t%L\t%L\n" p~>name p~>value p~>choices (p~>callback && p~>callback!="")))
 foreach(v list("symbol" "layout" "auCdl")
   master=dbOpenCellViewByType(tech dev v "" "r")
   unless(master error("No master %s" v))
   fprintf(fp "MASTER\t%s\t%L\t%L\n" v master~>terminals~>name master~>DBUPerUU)
   when(v=="layout"
     foreach(p master~>parameters~>value
       fprintf(fp "PAR\t%s\t%L\t%L\n" p~>name p~>valueType p~>value)))
   when(v=="symbol"
     foreach(tm master~>terminals
       foreach(pn tm~>pins
         fprintf(fp "SYMBOL\t%s\t%L\n" tm~>name centerBox(pn~>fig~>bBox)))))
   dbClose(master) master=nil)
'''


def probe(d,site,lib=None,cell=None,view='schematic'):
    body=PROBE.replace('@M@',q(ident(site['metal']))).replace('@ISO@',q(ident(site['isolation'])))
    layers=[site['metal'],site['isolation']]+[site['guard'][k] for k in ('implant','active','contact')]
    body+=r'''
 foreach(ly @LAYERS@
   unless(techGetLayerNum(tf ly) error("Unknown technology layer %s" ly))
   fprintf(fp "LAYER\t%s\t%d\n" ly techGetLayerNum(tf ly)))
 when(lib
   unless(ddGetObj(lib cell view) && techGetTechLibName(ddGetObj(lib))==tech
      error("Input view missing or bound to a different technology"))
   fprintf(fp "INPUT\t%s\n" ddGetObj(lib)~>readPath))
'''.replace('@LAYERS@',il([ident(x) for x in layers]))
    return batch(d,site['tech'],site['device'],body,'probe',lib,cell,view)


BIND = r'''
 ms=ddGetObj(lib)
 unless(ms && ms~>readPath==@PATH@ error("Work library collision"))
 unless(techBindTechFile(ms tech) error("Cannot attach technology"))
 unless(techGetTechLibName(ms)==tech error("Wrong PDK binding"))
 fprintf(fp "BOUND\t%s\t%s\n" ms~>readPath techGetTechLibName(ms))
'''


def bind(d, site, lib):
    path=d/lib
    path.mkdir()
    with (d/'cds.lib').open('a') as f:
        f.write('DEFINE {} {}\n'.format(ident(lib), path))
    batch(d,site['tech'],site['device'],BIND.replace('@PATH@',q(path)),'bind',lib)


DEMO = r'''
 when(ddGetObj(lib cell "schematic") error("Existing schematic"))
 cv=dbOpenCellViewByType(lib cell "schematic" "schematic" "w")
 master=dbOpenCellViewByType(tech dev "symbol" "" "r")
 unless(cv && master error("Cannot create schematic"))
 foreach(item @INST@
   let((i cdfgData cdfgForm cb)
     i=dbCreateInst(cv master car(item) cadr(item) caddr(item))
     unless(i error("Missing MOS"))
     cc=cdfGetInstCDF(i)
     cdfgData=cc cdfgForm=nil
     when(cc~>formInitProc && cc~>formInitProc!="" funcall(concat(cc~>formInitProc) cc))
     foreach(entry @PARAM@
         p=get(cc car(entry))
         unless(p error("Missing CDF field"))
         fprintf(fp "SET %s\n" car(entry))
         p~>value=cadr(entry)
         cb=p~>callback
         when(cb && cb!="" unless(errset(evalstring(cb) t) error("Callback failed"))))
       cdfUpdateInstParam(i)
       fprintf(fp "CALLBACK\t%s\t%L\t%L\t%L\n" i~>name cdfGetInstCDF(i)~>w~>value cdfGetInstCDF(i)~>fw~>value cdfGetInstCDF(i)~>l~>value))
   )
 foreach(path @WIRES@
   unless(schCreateWire(cv "route" "full" path 0 0 0 nil nil) error("Wire failed")))
 dbClose(master) master=dbOpenCellViewByType("basic" "iopin" "symbol" "" "r")
 foreach(item @PINS@
   unless(schCreatePin(cv master car(item) "inputOutput" nil cadr(item) caddr(item)) error("Pin failed")))
 schCheck(cv)
 foreach(f cv~>shapes when(f~>objType=="line" fprintf(fp "LINE\t%L\t%L\n" f~>points f~>net~>name)))
 fprintf(fp "CHECK\t%L\t%L\n" cv~>schCheckStatus cv~>terminals~>name)
 unless(dbSave(cv) error("Schematic save failed"))
'''


def il(obj):
    if isinstance(obj,(list,tuple)):
        return 'list('+' '.join(map(il,obj))+')'
    return q(obj) if isinstance(obj,str) else str(obj)


def demo(d, site, lib, cell, width, length, swap, symbols):
    # Generate wires from the actual symbol pin offsets. Keep a vertical
    # diode connection in the space between the two inward-facing gates.
    sx,sy=symbols['S']
    require(sx>0 and sy<0 and symbols['D']==(sx,-sy) and
            symbols['G']==(0,0) and symbols['B']==(sx,0),
            '示例符号端点排列不适用，请直接指定已有的原理图')
    gate=.625
    x=gate+sx
    items=[('M0',(-gate,0),'MY'),('M1',(gate,0),'R0')]
    ref,out,vss='IREF','IOUT','VSS'
    if swap:
        ref,out='BIAS','COPY'
        items=[('M8',(-gate,0),'MY'),('M4',(gate,0),'R0')]
    paths=[[(-gate,0),(0,0)],[(0,0),(gate,0)],[(0,0),(0,.625),(-x,.625)],
           [(-x,-sy),(-x,.625)],[(-x,.625),(-x,1)],[(x,-sy),(x,1)],
           [(0,-.625),(0,-1)]]
    for s in [-1,1]:
        paths += [[(s*x,0),(s*(x+.375),0),(s*(x+.375),-.625),(s*x,-.625)],
                  [(s*x,sy),(s*x,-.625)],[(s*x,-.625),(0,-.625)]]
    pins=[(ref,(-x,1),'R90'),(out,(x,1),'R90'),(vss,(0,-1),'R270')]
    if swap:
        paths=[ [(-u,v) for u,v in path] for path in paths ]
        pins=[(n,(-u,v),orient) for n,(u,v),orient in pins]
    params=[('m','1'),('l',str(length)+'u'),('fingers','1'),('fw',str(width)+'u')]
    paths=[[a,b] for path in paths for a,b in zip(path,path[1:])]
    body=DEMO.replace('@PARAM@',il(params)).replace('@INST@',il(items))
    body=body.replace('@WIRES@',il(paths)).replace('@PINS@',il(pins))
    return batch(d,site['tech'],site['device'],body,'demo',lib,cell)


READ = r'''
 unless(techGetTechLibName(ddGetObj(lib))==tech error("Input library not bound to this technology"))
 cv=dbOpenCellViewByType(lib cell view "" "r")
 unless(cv && cv~>cellViewType=="schematic" error("Missing source schematic"))
 fprintf(fp "PATH\t%s\t%s\t%s\n" ddGetObj(lib)~>readPath cell view)
 foreach(tm cv~>terminals
   fprintf(fp "PORT\t%s\t%s\t%s\n" tm~>name tm~>net~>name tm~>direction))
 foreach(i cv~>instances
   unless(i~>libName=="basic" && member(i~>cellName list("iopin" "ipin" "opin"))
     unless(i~>libName==tech && i~>cellName==dev error("Unsupported device: %s" i~>name))
     ms=cdfGetInstCDF(i)
     fprintf(fp "MOS\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" i~>name ms~>model~>value ms~>w~>value ms~>l~>value ms~>fw~>value ms~>fingers~>value ms~>m~>value)
     foreach(par ms~>parameters fprintf(fp "VALUE\t%s\t%s\t%L\n" i~>name par~>name par~>value))
     foreach(it i~>instTerms
       fprintf(fp "END\t%s\t%s\t%s\n" i~>name it~>term~>name it~>net~>name))))
'''


def picture(filename,view_type):
    return r'''
 let((win)
   unwindProtect(progn(
     win=deOpenCellView(lib cell view "%s" nil "r")
     unless(win && geGetWindowCellView(win)~>mode=="r" error("Expected read-only view"))
     when("%s"=="maskLayout" win~>stopLevel=32)
     unless(hiExportImage(?window win ?fileName "%s.png" ?exportRegion 'entireDesign
                  ?width 2400 ?transparentBG nil ?decorations nil) error("Image export failed"))
   ) when(win hiCloseWindow(win))))
''' % (view_type,view_type,filename)


def read_source(d,site,lib,cell,view):
    return batch(d,site['tech'],site['device'],READ+picture('schematic','schematic'),'source_oa',lib,cell,view)


ACCESS = r'''
 when(ddGetObj(lib cell "layoutProbe") error("Probe already exists"))
 cv=dbOpenCellViewByType(lib cell "layoutProbe" "maskLayout" "w")
 master=dbOpenCellViewByType(tech dev "layout" "" "r")
 ms=dbCreateParamInst(cv master "TEST" 0:0 "R0" 1 @PARAM@)
 unless(ms && ms~>master error("PCell evaluation failed"))
 fprintf(fp "BOX\t%L\n" ms~>master~>bBox)
 foreach(f ms~>master~>shapes
   when(f~>objType=="rect" && f~>layerName==@CUT@
     fprintf(fp "CUT\t%L\n" f~>bBox)))
 foreach(p ms~>master~>parameters~>value
   fprintf(fp "PV\t%s\t%L\n" p~>name p~>value))
 foreach(tm ms~>master~>terminals
   foreach(pn tm~>pins
     foreach(fig pn~>figs
       when(fig~>layerName==@M@
         fprintf(fp "LAND\t%s\t%L\n" tm~>name fig~>bBox)))))
'''


def params(w,l):
    return il([('l','float',l*1e-6),('fw','float',w*1e-6),('fingers','float',1.0),
               ('connectGates','string','Top'),('connectSD','string','None'),
               ('tap','string','Integrated'),('leftTap','string','TRUE')])


def characterize(d,site,lib,cell,w,l):
    body=ACCESS.replace('@PARAM@',params(w,l)).replace('@M@',q(site['metal']))
    body=body.replace('@CUT@',q(ident(site['guard']['contact'])))
    return batch(d,site['tech'],site['device'],body,'access',lib,cell)


DRAW = r'''
 unless(ddGetObj(lib)~>readPath==@PATH@ && techGetTechLibName(ddGetObj(lib))==tech
    error("Candidate library mismatch"))
 when(ddGetObj(lib cell view) error("Existing layout is protected"))
 cv=dbOpenCellViewByType(lib cell view "maskLayout" "w")
 unless(cv && cv~>mode!="r" error("Layout not writable"))
 master=dbOpenCellViewByType(tech dev "layout" "" "r")
 foreach(item @INST@
    ms=dbCreateParamInst(cv master car(item) cadr(item) caddr(item) 1 @PARAM@)
    unless(ms && ms~>master error("Missing PCell"))
    foreach(pair cadddr(item)
       unless(dbCreateConnByName(dbMakeNet(cv cadr(pair)) ms car(pair)) error("Connect failed"))))
 foreach(shape @RECT@
    p=dbCreateRect(cv list(cadr(shape) "drawing") caddr(shape))
    unless(p error("Rectangle not created"))
    unless(car(shape)=="" dbAddFigToNet(p dbMakeNet(cv car(shape)))))
 foreach(item @PINS@
    nm=car(item)
    ms=dbMakeNet(cv nm)
    pin=dbCreateTerm(ms nm cadr(item))
    p=dbCreateRect(cv list(@M@ "drawing") caddr(item))
    dbAddFigToNet(p ms)
    unless(dbCreatePin(ms p nm pin) error("Pin failed"))
    dbCreateLabel(cv list(@M@ "drawing") centerBox(p~>bBox) nm "centerCenter" "R0" "roman" @HEIGHT@))
 unless(dbSave(cv) error("Cannot save candidate"))
 fprintf(fp "SAVED\t%L\n" cv~>bBox)
'''

REREAD = r'''
 cv=dbOpenCellViewByType(lib cell view "" "r")
 unless(cv && cv~>cellViewType=="maskLayout" error("Candidate not readable"))
 fprintf(fp "BBOX\t%L\n" cv~>bBox)
 foreach(i cv~>instances
   unless(i~>libName==tech && i~>cellName==dev && i~>master~>superMaster
      error("Expected editable PCell"))
   fprintf(fp "LOC\t%s\t%L\t%s\n" i~>name i~>xy i~>orient)
   foreach(pp i~>master~>parameters~>value
     fprintf(fp "PARAM\t%s\t%s\t%L\n" i~>name pp~>name pp~>value))
   foreach(it i~>instTerms
     fprintf(fp "JOIN\t%s\t%s\t%s\n" i~>name it~>term~>name it~>net~>name)
     foreach(pn it~>term~>pins
       foreach(f pn~>figs
         when(f~>layerName==@M@
           fprintf(fp "CONTACT\t%s\t%s\t%L\n" i~>name it~>term~>name dbTransformBBox(f~>bBox i~>transform)))))))
 foreach(tm cv~>terminals
   foreach(pn tm~>pins
     foreach(f pn~>figs
       fprintf(fp "PIN\t%s\t%s\t%s\t%L\n" tm~>name tm~>direction f~>layerName f~>bBox))))
 foreach(f cv~>shapes
   when(f~>objType=="rect" fprintf(fp "RECT\t%s\t%L\n" f~>layerName f~>bBox)))
'''


def draw(d,site,lib,cell,c,p,view='layout'):
    g=p['grid']
    def bb(r):
        return [[round(x*g,9) for x in r[:2]],[round(x*g,9) for x in r[2:]]]
    inst=[(n,(round(x*g,9),0),orient,sorted(c['ends'][n].items()))
          for n,(x,orient) in p['instances'].items()]
    ops={'PATH':q(d/lib),'PARAM':params(c['w'],c['l']),'INST':il(inst),
         'PINS':il([(n,c['ports'][n],bb(b)) for n,b in p['pins'].items()]),
         'RECT':il([(n or '',layer,bb(b)) for n,layer,b,role in p['shapes']]),
         'M':q(p['metal']),'HEIGHT':str(round(g*p['min_width']*.8,5))}
    body=DRAW
    for name,value in ops.items():
        body=body.replace('@'+name+'@',value)
    batch(d,site['tech'],site['device'],body,'draw',lib,cell,view)
    oa=d/lib/cell/view/'layout.oa'
    before=sha(oa)
    rows=batch(d,site['tech'],site['device'],REREAD.replace('@M@',ops['M'])+picture('layout','maskLayout'),'saved',lib,cell,view)
    require(sha(oa)==before and not list((d/lib).rglob('*cdslck*')),'版图读回变化或写锁尚未释放')
    return rows,oa
