"""Measure small flat Spectre xRC networks. Resistances use a 1 A test."""
import math
import re
from mirror_oa import require


def scalar(s):
    scales={'a':1e-18,'f':1e-15,'p':1e-12,'n':1e-9,'u':1e-6,'m':1e-3,'k':1e3}
    v=float(s[:-1])*scales[s[-1]] if s[-1] in scales else float(s)
    require(v>=0 and math.isfinite(v),'非法寄生值')
    return v


def resistance(edges,a,b):
    if a==b:
        return 0.
    nodes=sorted({n for x,y,_ in edges for n in (x,y)}-{b})
    require(0<len(nodes)<=400 and a in nodes,'电阻端口缺失或超出小信号网络范围')
    n=len(nodes)
    index={name:k for k,name in enumerate(nodes)}
    matrix=[[0.]*(n+1) for _ in nodes]
    matrix[index[a]][n]=1.
    for x,y,r in edges:
        require(r>0,'需正电阻')
        for u,v in ((x,y),(y,x)):
            if u!=b:
                row=matrix[index[u]]
                row[index[u]]+=1/r
                if v!=b:
                    row[index[v]]-=1/r
    for i in range(n):
        best=max(range(i,n),key=lambda k:abs(matrix[k][i]))
        matrix[i],matrix[best]=matrix[best],matrix[i]
        scale=matrix[i][i]
        require(abs(scale)>1e-12,'浮置电阻网络')
        matrix[i]=[v/scale for v in matrix[i]]
        for j in range(n):
            if i!=j and matrix[j][i]:
                factor=matrix[j][i]
                matrix[j]=[v-factor*u for v,u in zip(matrix[j],matrix[i])]
    return matrix[index[a]][n]


def analyze(files,cell,c):
    top,rc,pxi=[x.read_text().replace('\\\n',' ') for x in files]
    nets={k.upper() for k in c['ports']}
    network={}
    owners={}
    capacitance={}
    coupling={}
    for net in sorted(nets):
        tag=re.escape('PM_'+cell.upper()+'\\%'+net)
        header=re.search(r'(?im)^subckt\s+'+tag+r'\s*\(([^)]+)\)\s*\n([\s\S]*?)^ends\s+'+tag+r'\s*$',rc)
        mapped=re.search(r'(?im)^x_\S+ +\(([^)]+)\)\s+'+tag+r'\s*$',pxi)
        require(header and mapped,'缺少 RC 子网端序 '+net)
        names=mapped[1].split()
        pins=header[1].split()
        require(len(names)==len(pins)==len(set(names)) and net in names,'RC 端序不一致')
        nodes=dict(zip(names,pins))
        require(not set(nodes).intersection(owners),'跨网节点别名')
        owners.update({k:net for k in nodes})
        edges=[]
        cap=0.
        for line in header[2].splitlines():
            if not line.strip() or line.lstrip().startswith('//'):
                continue
            m=re.fullmatch(r'\s*\S+\s+\(\s*(\S+)\s+(\S+)\s*\)\s+(resistor|capacitor)\s+[rc]=(\S+)\s*',line)
            require(m,'未知 RC 元件')
            if m[3]=='resistor':
                edges.append((m[1],m[2],scalar(m[4])))
            else:
                require(m[2]=='0','参考电容另一端应为 0')
                cap+=scalar(m[4])*1e15
        capacitance[net]=cap
        network[net]=nodes,edges
    for a,b,token in re.findall(r'\(\s*(\S+)\s+(\S+)\s*\)\s+capacitor\s+c=(\S+)',pxi):
        pair=' / '.join(sorted([owners[a],owners[b]]))
        coupling[pair]=coupling.get(pair,0.)+scalar(token)*1e15
    result={}
    for role in ('ref','copy'):
        instance=c[role]
        match=re.search(r'(?im)^M'+re.escape(instance)+r'\s+\(([^)]+)\)\s+'+re.escape(c['model'])+r'\s',top)
        require(match and len(match[1].split())==4,'提取器件未映射 '+instance)
        for k,pin in zip('DGSB',match[1].split()):
            net=c['ends'][instance][k].upper()
            nodes,edges=network[net]
            result[role+'.'+k]=resistance(edges,nodes[net],nodes[pin])
    return dict(port_to_terminal_ohm=result,to_reference_fF=capacitance,coupling_fF=coupling)
