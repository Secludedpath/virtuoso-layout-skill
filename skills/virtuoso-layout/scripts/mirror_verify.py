"""Cadence auCdl and stream-out, Calibre DRC/LVS and xRC using site runsets."""
import json
import shutil
import re
from pathlib import Path
from mirror_oa import cmd, require, sha, q, ident
from mirror_core import check_cdl


def dump(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+'\n')


def source(d, site, lib, cell, view, circuit):
    p=d/'source'
    p.mkdir()
    cdl=p/(cell+'.src.net')
    reference=Path(site['runsets'])/'source/si.env'
    config=reference.read_text()
    require(view=='schematic','本适配器只支持已保存的 schematic 视图')
    for key,val in [('simRunDir',str(p)),('simLibName',lib),('simCellName',cell),
                    ('simViewName',view),('hnlNetlistFileName',cdl.name)]:
        config,count=re.subn('(?m)^'+key+r'\s*=.*$',key+' = '+q(val),config)
        require(count==1,'si.env 需唯一字段 '+key)
    require(re.search(r'(?m)^simSimulator\s*=\s*"auCdl"',config),'必须使用 auCdl')
    (p/'si.env').write_text(config)
    cmd(p,['si','-batch','-cdslib',d/'cds.lib','-command','netlist'],'si.log')
    require(cdl.is_file(),'未生成网表，查看 source/si.log')
    check_cdl(cdl.read_text(),cell,circuit)
    return cdl


def prepare(deck,d,old,cell):
    """Change only the four conventional path and top cell arguments."""
    text=deck.read_bytes().decode('latin1')
    for kind in ['LAYOUT','SOURCE']:
        if kind=='SOURCE' and deck.name=='run.drc':
            continue
        suffix='.gds' if kind=='LAYOUT' else '.src.net'
        if kind=='SOURCE' and deck.name=='run.lvs':
            suffix='source/'+old+suffix
        else:
            suffix=old+suffix
        for tag,value in [('PRIMARY',old),('PATH',suffix)]:
            pattern=r'(?m)^([ \t]*'+kind+r'\s+'+tag+r'\s+")'+re.escape(value)+'(")'
            text,n=re.subn(pattern,lambda m:m[1]+value.replace(old,cell)+m[2],text)
            require(n==1,'核对站点模板 '+str(deck)+' '+kind+' '+tag)
    if deck.name=='run.pex':
        text,n=re.subn(r'(?m)^(PEX NETLIST\s+")'+re.escape(old)+r'(\.pex\.netlist")',
                       lambda m:m[1]+cell+m[2],text)
        require(n==1,'需确认 xRC 输出文件名')
    (d/deck.name).write_bytes(text.encode('latin1'))


def drc_report(text):
    def count(tag):
        v=re.findall('(?m)^TOTAL '+tag+r':\s+([0-9]+)',text)
        require(len(v)==1,'DRC 报告不完整 '+tag)
        return int(v[0])
    nr=count('DRC RuleChecks Executed')
    total=count('DRC Results Generated')
    found=re.findall(r'(?m)^RULECHECK\s+(\S+).*?TOTAL Result Count\s*=\s*(\d+)',text)
    require(nr>0 and len(found)==nr and len(found)==len(set(r[0] for r in found)),
            '没有完整的 DRC 规则记录')
    by_rule={name:int(n) for name,n in found if int(n)}
    require(sum(by_rule.values())==total,'DRC 分项与总数不符')
    return dict(executed=nr,total=total,rules=by_rule,clean=total==0)


def lvs_report(text,cell):
    require(re.search(r'(?im)^\s*CORRECT\s+'+re.escape(cell)+r'\s+'+re.escape(cell)+r'\s*$',text)
            and not re.search(r'\b(?:INCORRECT|NOT COMPARED|ABORTED)\b',text,re.I),
            'LVS 不正确或缺少顶层比对结果，请查报告')


def stream(d,lib,cell,tech,site):
    gds=d/(cell+'.gds')
    layer_map=(Path(tech['pdk'])/site['map']).resolve()
    require(layer_map.is_file(),'找不到流片层表')
    cmd(d,['strmout','-library',lib,'-topCell',cell,'-view','layout','-strmFile',gds,
           '-layerMap',layer_map,'-runDir',d,'-logFile',d/'xstream.log','-case','preserve',
           '-convertPin','geometry','-convertPcellPin','geometry','-flattenVias'],'strmout.log')
    require(gds.stat().st_size>100 and "Translation completed. '0' error" in
            (d/'xstream.log').read_text(errors='replace'),'GDS 导出不完整')
    return gds


def physical(d,site,cell):
    ref=Path(site['runsets'])
    for name in ['run.drc','run.lvs']:
        prepare(ref/name,d,site['template_top'],cell)
    cmd(d,['calibre','-drc','-hier','run.drc'],'drc.log')
    drc=drc_report((d/site['drc_summary']).read_text(errors='replace'))
    dump(d/'drc.json',drc)
    print('DRC',drc,flush=True)
    cmd(d,['calibre','-lvs','-hier','-spice','layout_extract.sp','run.lvs'],'lvs.log')
    lvs_report((d/site['lvs_report']).read_text(errors='replace'),cell)
    print('LVS CORRECT',flush=True)
    return drc


def extract(d,site,cell,gds,cdl):
    ref=Path(site['pex'])
    x=d/'xrc'
    x.mkdir()
    prepare(ref/'run.pex',x,site['template_top'],cell)
    for f in [gds,cdl,ref/'device_options.lvs',ref/'xcell_list',ref/'hcell_list']:
        shutil.copyfile(str(f),str(x/f.name))
        require(sha(f)==sha(x/f.name),'PEX 输入复制失败')
    cmd(x,['calibre','-lvs','-hier','-hcell','hcell_list','-spice','svdb/'+cell+'.sp','run.pex'],'lvs.log')
    lvs_report((x/'pex.lvs.report').read_text(errors='replace'),cell)
    cmd(x,['calibre','-xrc','-pdb','-rcc','-xcell','xcell_list','run.pex'],'pdb.log')
    cmd(x,['calibre','-xrc','-fmt','-all','run.pex'],'fmt.log')
    name=cell+'.pex.netlist'
    parts=[x/(name+s) for s in ['', '.pex', '.'+cell+'.pxi']]
    require(all(f.stat().st_size>0 for f in parts),'提取网表不完整')
    rc=parts[1].read_text()
    counts={kind:len(re.findall(r'\)\s+'+kind+r'\s+',rc)) for kind in ['resistor','capacitor']}
    counts['coupling']=len(re.findall(r'\)\s+capacitor\s+',parts[2].read_text()))
    for log in ('pdb.log','fmt.log'):
        require(re.search(r'xRC Errors\s*=\s*0\b',(x/log).read_text(errors='replace')),
                'xRC 错误或日志缺少终态')
    require(min(counts.values())>0,'缺少实际 R 或 C')
    print('xRC',counts,flush=True)
    return parts,counts
