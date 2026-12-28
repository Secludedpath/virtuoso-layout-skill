"""Topology, parameter and physical preflight with no EDA dependencies."""
import re
from mirror_oa import ident, require


def um(s):
    m=re.fullmatch(r'(\d*\.?\d+(?:[Ee][+-]?\d+)?)([unmp]?)',str(s))
    require(m,'尺寸必须是明确的 SI 数值或带单位的常数 '+str(s))
    n=float(m[1])*{'u':1,'n':.001,'m':1000,'p':1e-6,'':1e6}[m[2]]
    require(0<n<1e5,'尺寸超出范围')
    return round(n,9)


def unique(d,k,v):
    require(k not in d,'重复对象或端子 '+k)
    d[k]=v


def recognize(rows,model):
    mos,ends,ports={},{},{}
    for r in rows:
        if r[0]=='PORT':
            require(r[1]==r[2] and r[3] in ('input','output','inputOutput'),'不支持端口别名或未知方向')
            unique(ports,ident(r[1]),r[3])
        if r[0]=='MOS':
            _,n,device,w,l,fw,nf,m=r
            require(device==model and float(nf)==float(m)==1 and um(fw)==um(w),
                    '需要指定模型、单指、单倍且总宽等于指宽的 NMOS')
            unique(mos,ident(n),(um(w),um(l)))
        if r[0]=='END':
            unique(ends.setdefault(r[1],{}),r[2],ident(r[3]))
    require(len(mos)==2 and set(mos)==set(ends) and len(set(mos.values()))==1,
            '需要两只等尺寸 NMOS 且每只都有端点记录')
    require(all(set(e)==set('DGSB') for e in ends.values()),'D/G/S/B 端子缺失')
    ref=[n for n,e in ends.items() if e['D']==e['G']]
    require(len(ref)==1,'需要唯一的二极管连接参考管')
    a=ref[0]
    b=next(n for n in mos if n!=a)
    bias,ground,out=ends[a]['D'],ends[a]['S'],ends[b]['D']
    require(all(e['S']==e['B']==ground and e['G']==bias for e in ends.values()),
            '必须共栅、共源、体端接同一返回网')
    require(len(ports)==len(set(x.upper() for x in ports))==3 and
            set(ports)=={bias,ground,out},'端口集合或大小写冲突')
    return dict(ref=a,copy=b,bias=bias,ground=ground,out=out,ports=ports,
                w=mos[a][0],l=mos[a][1],model=model,ends=ends)


def check_cdl(text,cell,circuit):
    records=[]
    instances=set()
    inside=done=False
    for line in re.sub(r'\r?\n\s*\+',' ',text).splitlines():
        fields=line.split('$')[0].split()
        if not fields or fields[0].startswith('*'):
            continue
        tok=fields[0].upper()
        if tok=='.SUBCKT':
            require(not inside and not done and fields[1]==cell and
                    sorted(fields[2:])==sorted(circuit['ports']),'CDL 顶层和端口必须完全一致')
            inside=True
        elif tok=='.ENDS':
            require(inside and fields[1:] in ([],[cell]),'CDL .ENDS 不匹配')
            inside,done=False,True
        elif inside:
            require(tok.startswith('M') and len(fields)>=8 and fields[5]==circuit['model'],
                    'CDL 含未知器件或模型')
            require(tok not in instances,'CDL 器件名重复 '+tok)
            instances.add(tok)
            options={}
            for item in fields[6:]:
                key,sep,val=item.partition('=')
                require(sep and key.upper() in {'M','L','W','NF'},'不支持的 CDL 参数 '+key)
                unique(options,key.upper(),val)
            require(float(options.get('M','1'))==float(options.get('NF','1'))==1 and
                    um(options['W'])==circuit['w'] and um(options['L'])==circuit['l'],
                    '原生网表的尺寸、指或倍数与 OA 不符')
            records.append(fields[1:5])
        else:
            require(tok in ('.PARAM','.END') and len(fields)==1,'未知 CDL 顶层内容')
    expect=[[e[x] for x in 'DGSB'] for e in circuit['ends'].values()]
    require(done and sorted(records)==sorted(expect),'独立 CDL 端序或逐端连线与 OA 不符')
    return records


def ticks(x,g):
    n=float(x)/g
    require(abs(n-round(n))<1e-6,'不在工程网格上 '+str(x))
    return int(round(n))


def box(s,g):
    a=[ticks(x,g) for x in re.findall(r'[-+.\dEe]+',s)]
    require(len(a)==4 and a[0]<a[2] and a[1]<a[3],'端子矩形非法')
    return a


def tech_info(rows,site):
    tech=next(r for r in rows if r[0]=='TECH')
    masters={r[1]:r for r in rows if r[0]=='MASTER'}
    for v in ('symbol','auCdl'):
        require(sorted(re.findall('"([^"]+)"',masters[v][2]))==sorted('DGSB'),'原生端子不匹配')
    cdf={r[1]:r for r in rows if r[0]=='CDF'}
    par={r[1]:r for r in rows if r[0]=='PAR'}
    require(tech[1]==site['tech'] and cdf['model'][2]=='"'+site['model']+'"','工艺或 CDF 模型不匹配')
    require(all(k in cdf for k in ('w','fw','l','fingers','m')) and
            all(par[k][2]=='"float"' for k in ('fw','l','fingers')) and
            'leftTap' in par and all(k in par and ('"'+v+'"') in cdf[k][3]
            for k,v in [('tap','Integrated'),('connectGates','Top'),('connectSD','None')]),
            '需要已支持的指宽参数和带衬底接触的 PCell')
    rules={r[1]:float(r[2]) for r in rows if r[0]=='RULE'}
    g=float(site['grid_um'])
    require(float(tech[3])>0 and g>0 and ticks(g,float(tech[3]))>=1 and
            ticks(g,1/float(masters['layout'][3]))>=1,'制造网格、DBU 和吸附步长不兼容')
    require(rules['minWidth']>0 and rules['minSpacing']>0,'缺金属宽距')
    iso=next(r[1] for r in rows if r[0]=='ISOLATION')
    least=float(site.get('min_isolation_um') or 0)
    require(least>0 or (iso!='nil' and float(iso)>0),'请核对注入区最小间距')
    return dict(isolation=max(least,float(iso) if iso!='nil' else least),isolation_raw=iso,
                pdk=tech[2],grid=g,min_width=rules['minWidth'],spacing=rules['minSpacing'],
                version=next(r[1] for r in rows if r[0]=='VERSION'),
                dbu=int(float(masters['layout'][3])),
                symbols={r[1]:tuple(map(float,r[2].strip('()').split())) for r in rows if r[0]=='SYMBOL'})


def verify_params(p,c):
    require(um(p['fw'])==c['w'] and um(p['l'])==c['l'] and float(p['fingers'])==1 and
            p['tap']=='"Integrated"' and p['connectGates']=='"Top"' and p['connectSD']=='"None"'
            and p['leftTap']=='"TRUE"' and p['switchSD']=='"FALSE"','PCell 实参或接触选项改变')


def plan(rows,c,tech,site):
    """All coordinates in integer multiples of the project snap grid."""
    g=tech['grid']
    t=lambda x:ticks(x,g)
    verify_params({r[1]:r[2] for r in rows if r[0]=='PV'},c)
    span=box(next(r[1] for r in rows if r[0]=='BOX'),g)
    physical={}
    for r in rows:
        if r[0]=='LAND':
            unique(physical,r[1],box(r[2],g))
    require(set(physical)==set('DGSB') and physical['S']==physical['B'],
            '需要四个单矩形落点及源体共接，禁止猜测体端')
    m=ident(site['metal'])
    width=t(tech['min_width'])
    gap=t(tech['spacing'])
    require(width>0 and gap>0 and t(site['gap_um'])>=gap,'无效的间距')
    off=span[2]+(max(t(site['gap_um']),t(tech['isolation']))+1)//2
    guard=site['guard']
    aw,ext,mw,cut,pitch,margin=[t(guard[k]) for k in
                       ('active_width','implant_extension','metal_width','cut_size','pitch','clearance')]
    require(min(aw,mw)>cut>0 and mw>=width and pitch>cut and
            not any(v%2 for v in (aw,mw,cut)) and margin>=gap and ext>0,'护环配置需核实')
    bx=off-span[0]+margin+max(aw//2+ext,mw//2)
    lo=span[1]-margin-max(aw//2+ext,mw//2)
    hi=span[3]+margin+max(aw//2+ext,mw//2)
    vss,bias=c['ground'],c['bias']
    a,b=c['ref'],c['copy']
    inst={a:[-off,'R0'], b:[off,'MY']}
    lands={}
    for n in (a,b):
        for term,(x,y,u,v) in physical.items():
            lands[n+'.'+term]=[c['ends'][n][term], [x-off,y,u-off,v] if n==a else [off-u,y,off-x,v]]
    shapes=[]
    pins={}
    def rect(net,layer,r,role):
        require(r[2]>r[0] and r[3]>r[1],'退化图形 '+role)
        shapes.append([net,layer,r,role])
    for layer,h,net in [(ident(guard['active']),aw//2,None),
                        (ident(guard['implant']),aw//2+ext,None),(m,mw//2,vss)]:
        for y in [lo,hi]:
            rect(net,layer,[-bx-h,y-h,bx+h,y+h],'guard')
        for x in [-bx,bx]:
            rect(net,layer,[x-h,lo+h,x+h,hi-h],'guard')
    require(len({m,guard['active'],guard['implant'],ident(guard['contact'])})==4,'层映射冲突')
    def contacts(start,stop):
        count=(stop-start)//pitch
        require(count>=2,'护环接触不足')
        return [start+round(k*(stop-start)/count) for k in range(count+1)]
    pts=[(x,y) for x in contacts(-bx,bx) for y in (lo,hi)]
    pts+=[(x,y) for y in contacts(lo,hi)[1:-1] for x in (-bx,bx)]
    h=cut//2
    for x,y in pts:
        rect(None,guard['contact'],[x-h,y-h,x+h,y+h],'tap')
    gl,gr=[lands[n+'.G'][1] for n in (a,b)]
    dl,dr=[lands[n+'.D'][1] for n in (a,b)]
    require(gl[1]-dl[3]>=gap and dl[0]>gl[2] and dr[0]-dl[2]>=gap,
            '没有足够的栅漏间距，需调整器件或通道')
    rect(bias,m,[gl[2],gl[1],gr[0],gl[3]],'gate')
    rect(bias,m,[dl[0],dl[3],dl[2],gl[1]],'diode')
    for n,drain in [(a,dl),(b,dr)]:
        x,y,u,v=lands[n+'.S'][1]
        low=(y+v-mw)//2
        require(v-y>=mw,'源极落点不足以接护环')
        left,right=(-bx+mw//2,x) if n==a else (u,bx-mw//2)
        rect(vss,m,[left,low,right,low+mw],'return')
        require(drain[3]-drain[1]>=width,'漏极落点不足')
        pins[c['ends'][n]['D']]=drain[:3]+[drain[1]+width]
    pins[vss]=[-mw//2,lo-mw//2,mw//2,lo+mw//2]
    p=dict(instances=inst,lands=lands,shapes=shapes,pins=pins,metal=m,grid=g,min_width=width,
           min_space=gap,bbox=[-bx-aw//2-ext,lo-aw//2-ext,bx+aw//2+ext,hi+aw//2+ext])
    audit(p)
    return p


def audit(p):
    """Check actual conducting components before attaching any pin."""
    parts=[(n,b,name) for name,(n,b) in p['lands'].items()]
    parts.extend((n,b,role) for n,l,b,role in p['shapes'] if l==p['metal'])
    labels=list(range(len(parts)))
    for i,(n,(x,y,u,v),role) in enumerate(parts):
        require(min(u-x,v-y)>=p['min_width'],'线宽不足 '+role)
        for j,(other,(a,b,c,d),_) in enumerate(parts[:i]):
            dx,dy=min(u,c)-max(x,a),min(v,d)-max(y,b)
            if n!=other:
                require(max(-dx,-dy)>=p['min_space'],
                        ('短路 ' if min(dx,dy)>=0 else '间距不足 ')+n+' / '+other+' '+role)
            elif min(dx,dy)>=0 and max(dx,dy)>0:
                original=labels[i]
                labels=[labels[j] if label==original else label for label in labels]
    require(set(n for n,_,_ in parts)==set(p['pins']),'端口和导体网名不匹配')
    for net,(x,y,u,v) in p['pins'].items():
        require(len({labels[i] for i,r in enumerate(parts) if r[0]==net})==1,'开路 '+net)
        require(x<u and y<v and any(n==net and a<=x<u<=c and b<=y<v<=d for n,(a,b,c,d),_ in parts),
                '未由实际导体承托的引脚 '+net)


def compare_saved(rows,c,p):
    from collections import Counter
    g=p['grid']
    def select(key):
        return [r[1:] for r in rows if r[0]==key]
    for name in p['instances']:
        verify_params({k:v for n,k,v in select('PARAM') if n==name},c)
    require(sorted(select('JOIN'))==sorted([n,k,net] for n,e in c['ends'].items()
                                          for k,net in e.items()),'重开后端点不符')
    actual=sorted((n,[ticks(x,g) for x in xy.strip('()').split()],o) for n,xy,o in select('LOC'))
    expect=sorted((n,[x,0],o) for n,(x,o) in p['instances'].items())
    require(actual==expect,'重开后位置或朝向不符')
    require(sorted((n+'.'+k,box(b,g)) for n,k,b in select('CONTACT'))==
            sorted((name,s[1]) for name,s in p['lands'].items()),'重开后 PCell 落点变化')
    require(sorted((n,v,m,box(b,g)) for n,v,m,b in select('PIN'))==
            sorted((n,c['ports'][n],p['metal'],b) for n,b in p['pins'].items()),'重开后端口变化')
    expect=Counter((layer,tuple(b)) for _,layer,b,_ in p['shapes'])
    expect.update((p['metal'],tuple(b)) for b in p['pins'].values())
    require(expect==Counter((layer,tuple(box(b,g))) for layer,b in select('RECT')),
            '重开后图形、层或数量不匹配')
