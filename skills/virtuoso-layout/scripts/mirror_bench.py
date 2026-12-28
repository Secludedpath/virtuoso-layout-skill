"""Small reproducible diagnostic only. No assumed tape-out tolerances."""
import math
import re
import shutil
from pathlib import Path
from mirror_oa import cmd,ident,require,q


def make_pair(c,cell,rows,parts,work):
    fields=('ad','as','pd','ps','nrd','nrs','sa','sb','sd')
    dut=['simulator lang=spectre','subckt '+cell+' (ref out ret)']
    names={c['bias']:'ref',c['out']:'out',c['ground']:'ret'}
    for n,e in c['ends'].items():
        params={k:v.strip('"') for tag,name,k,v in [r for r in rows if r[0]=='VALUE']
                if name==n and k in fields}
        require(set(params)==set(fields) and all(re.fullmatch(r'[\d.Ee+-]+[munpf]?',x)
                for x in params.values()),'前仿需要明确的源漏与模型几何')
        pins=' '.join(names[e[k]] for k in 'DGSB')
        dims=' w={}u l={}u m=1 nf=1 '.format(c['w'],c['l'])
        dut.append('M'+n+' ('+pins+') '+c['model']+dims+' '.join(k+'='+params[k] for k in fields))
    dut.append('ends '+cell)
    pre='\n'.join(dut)+'\n'
    raw=parts[0].read_text()
    # Only normalize the model identifier at MOS occurrences in a working copy.
    post,n=re.subn(r'(?m)(\)\s+)'+re.escape(c['model'].upper())+r'(?=\s)',
                   lambda m:m[1]+c['model'],raw)
    require(n==2,'提取网表的器件模型数量或名称不符')
    match=re.search(r'(?im)^subckt\s+'+re.escape(cell)+r'\s+\(([^)]*)\)',post.replace('\\\n',' '))
    order=match[1].split()
    mapping={k.upper():v for k,v in names.items()}
    require(sorted(order)==sorted(mapping),'后仿端序不明')
    for part in parts[1:]:
        shutil.copyfile(str(part),str(work/part.name))
    (work/'before.scs').write_text(pre)
    (work/'after.scs').write_text(post)
    return {'before':'ref out 0','after':' '.join(mapping[p] for p in order).replace('ret','0')}


def run_bench(d,site,tech,c,cell,rows,parts):
    work=d/'bench'
    work.mkdir()
    order=make_pair(c,cell,rows,parts,work)
    cfg=site['bench']
    model=(Path(tech['pdk'])/site['models']).resolve()
    spec=site.get('spectre','spectre')
    ua=float(cfg['uA'])
    temps=float(cfg['temperature'])
    volts=[float(v) for v in cfg['volts']]
    require(model.is_file() and 0<ua<1e5 and len(volts)>=3 and
            all(math.isfinite(x) and x>0 for x in volts) and math.isfinite(temps),'核实仿真条件')
    require(cfg['corners'] and volts==sorted(set(volts)),'需要角和递增、唯一的输出偏置')
    for corner in cfg['corners']:
        for kind,pins in order.items():
            tag=ident(corner)+'_'+kind
            deck=work/(tag+'.scs')
            deck.write_text("""simulator lang=spectre
global 0
include {} section={}
include "{}.scs"
parameters vout={}
simulatorOptions options temp={} reltol=1e-6 iabstol=1e-13 vabstol=1e-8
Xdut ({}) {}
Itest (0 ref) isource dc={}u type=pwl wave=[0 {}u 10n {}u 10.1n {}u 100n {}u]
Vmeas (out 0) vsource dc=vout
save ref out Vmeas:p
sweepout dc param=vout values=[{}]
stepin tran stop=100n maxstep=0.2n errpreset=conservative
""".format(q(model),corner,kind,volts[len(volts)//2],temps,pins,cell,
           ua,ua/2,ua/2,ua,ua,' '.join(map(str,volts))))
            cmd(work,[spec,deck.name,'-format','psfascii','-raw',tag],tag+'.log')
            require('completes with 0 errors' in (work/(tag+'.log')).read_text(errors='replace'),
                    'Spectre 日志缺失正常终态')
            print('Spectre',tag,flush=True)

    return measure(work,cfg)


def psf(file,axis):
    text=file.read_text()
    data=text.split('\nVALUE\n')[-1]
    require(data.rstrip().endswith('END'),'PSF 波形不完整')
    points=[]
    for name,value in re.findall(r'(?m)^"([^"]+)"\s+([^\s]+)$',data):
        v=float(value)
        require(math.isfinite(v),'非有限波形')
        if name==axis:
            require(not points or points[-1][axis]<v,'波形自变量非递增')
            points.append({})
        require(points and name not in points[-1],'波形字段重复')
        points[-1][name]=v
    require(points and all(set(p)=={axis,'ref','out','Vmeas:p'} for p in points),'波形列缺失')
    return points


def measure(work,cfg):
    dc=[]
    trans=[]
    ua=float(cfg['uA'])
    for corner in cfg['corners']:
        for kind in ['before','after']:
            path=work/(corner+'_'+kind)
            points=psf(path/'sweepout.dc','vout')
            volts=cfg['volts']
            require(len(points)==len(volts),'DC 点数不符')
            for row,v in zip(points,volts):
                require(abs(row['out']-float(v))<1e-7 and abs(row['vout']-float(v))<1e-7,
                        '输出偏置不符')
                out=-1e6*row['Vmeas:p']
                dc.append(dict(corner=corner,kind=kind,vout=v,vref=row['ref'],
                               current_uA=out,error_pct=(out/ua-1)*100))
            trace=psf(path/'stepin.tran.tran','time')
            target=-points[len(points)//2]['Vmeas:p']
            require(target>0 and trace[-1]['time']>=99.99e-9 and trace[0]['time']<1e-9
                    and all(abs(p['out']-volts[len(volts)//2])<1e-6 for p in trace),
                    '瞬态覆盖或负载不符')
            # First sampled time after the final excursion from a ±1% band.
            tail=[p for p in trace if p['time']>=10.1e-9]
            fail=[k for k,p in enumerate(tail) if abs(-p['Vmeas:p']/target-1)>.01]
            start=(fail[-1]+1) if fail else 0
            ns=tail[start]['time']*1e9-10.1 if start<len(tail)-1 else None
            trans.append(dict(corner=corner,kind=kind,vout=volts[len(volts)//2],
                              initial_uA=-1e6*trace[0]['Vmeas:p'],final_uA=-1e6*trace[-1]['Vmeas:p'],
                              settling_1pct_ns=ns,samples=len(trace)))
    return dict(dc=dc,transient=trans,conditions=cfg)
