"""Read a saved schematic and create a new two-NMOS mirror in isolated OA."""
import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

from mirror_oa import (bind,characterize,demo,draw,ident,probe,read_source,require,sha)
from mirror_core import compare_saved,plan,recognize,tech_info,ticks
from mirror_verify import dump,extract,physical,source,stream
from mirror_bench import run_bench
from mirror_rc import analyze

DEFAULT='~/.config/virtuoso-layout/mirror.json'
PHASES=['layout','physical','pex','bench']


def args(argv=None):
    ap=argparse.ArgumentParser(description='Virtuoso 两管电流镜。在 EDA 主机独立运行。')
    ap.add_argument('--site',default=os.environ.get('VIRTUOSO_MIRROR_SITE',DEFAULT),help='工程私有配置')
    ap.add_argument('--work',help='现有的独立输出根目录。默认当前目录')
    ap.add_argument('--cdslib',help='明确指定当前工程的 cds.lib，只读')
    ap.add_argument('--tech',help='用户指定的技术库名，必须与工程绑定一致')
    sub=ap.add_subparsers(dest='action')
    cfg=sub.add_parser('setup',help='由已核对的器件适配表与工程模板生成私有配置')
    cfg.add_argument('--kit',required=True,help='私有工艺适配 JSON')
    cfg.add_argument('--runsets',required=True,help='含 source/si.env 的参考运行目录')
    cfg.add_argument('--pex',help='可选，参考提取目录')
    sub.add_parser('doctor',help='检查工具、PDK、层及参数，只写诊断日志')
    for name in ['inspect','build','demo']:
        command=sub.add_parser(name,help={'inspect':'只读原理图和独立 CDL',
            'build':'由已有原理图创建新库中的候选','demo':'在空白库中创建示例并生成候选'}[name])
        if name=='demo':
            command.add_argument('--width',type=float,default=2.1,help='微米')
            command.add_argument('--length',type=float,default=.56,help='微米')
            command.add_argument('--swap',action='store_true',help='翻转参考支路并更换名称做回归')
        else:
            command.add_argument('--lib',required=True,type=ident)
            command.add_argument('--cell',required=True,type=ident)
            command.add_argument('--view',default='schematic',type=ident)
        if name!='inspect':
            command.add_argument('--until',choices=PHASES,default='layout')
    a=ap.parse_args(argv)
    if not a.action:
        ap.error('请选择 doctor、inspect、build 或 demo')
    return a


def checked_path(s):
    path=Path(s).expanduser().resolve()
    require(re.fullmatch(r'/[A-Za-z0-9_./+-]+',str(path)),
            '当前批处理适配器使用 Linux 绝对路径，路径不可含空格或特殊字符')
    return path


def prereq(site,level):
    tools=['virtuoso','si','strmout','calibre',site.get('spectre','spectre')]
    need=[1,2,3,4,4,5][level+2]
    found={Path(x).name:shutil.which(x) for x in tools}
    missing=[x for x in tools[:need] if not shutil.which(x)]
    require(not missing,'EDA 命令不可用，先加载环境 '+', '.join(missing))
    files=[Path(site['cdslib'])]
    if level>=-1:
        files.append(Path(site['runsets'])/'source/si.env')
    if level>=1:
        require(all(site.get(k) for k in ('template_top','drc_summary','lvs_report')),
                '请提供一致的 run.drc 和 run.lvs 并重新生成站点配置')
        files.extend(Path(site['runsets'])/f for f in ['run.drc','run.lvs'])
        ident(site['template_top'])
        for key in ['drc_summary','lvs_report']:
            require(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*',site[key]),'报告必须在任务目录内')
    if level>=2:
        require(site.get('pex'),'请提供包含 run.pex 和依赖文件的提取目录')
        files.extend(Path(site['pex'])/f for f in ['run.pex','hcell_list','xcell_list','device_options.lvs'])
    if level>=3:
        require(site.get('bench'),'缺少授权测试条件')
    for f in files:
        require(f.is_absolute() and f.is_file() and os.access(str(f),os.R_OK),'缺少可读文件 '+str(f))
    checks={str(f):sha(f) for f in files}
    for path,h in site.get('runset_hashes',{}).items():
        if path in checks:
            require(checks[path]==h,'验证模板已改动，需重新确认 '+path)
    return found,checks


def protect(path):
    require(path.is_file() and not list(path.parent.glob('*cdslck*')),
            '保存版不存在或有写锁。请先核对编辑状态 '+str(path))
    return sha(path)


def verify_unchanged(checks):
    for f,h in checks.items():
        require((protect(Path(f)) if f.endswith('.oa') else sha(f))==h,'输入或候选已变化，废弃本轮结论 '+str(f))


def findings(d):
    issues={}
    for f in (d/'source/si.log',d/'xstream.log',d/'erc.rep',d/'xrc/pdb.log',d/'xrc/fmt.log'):
        if f.is_file():
            notes=[line[:350] for line in f.read_text(errors='replace').splitlines()
                   if re.search(r'^(?:\*Error\*|WARNING[ :]|ERROR[ :]|Invalid PATHCHK)',line)]
            if notes:
                issues[str(f.relative_to(d))]=notes
    return issues


def execute(a,d,state):
    site_file=Path(a.site).expanduser().resolve()
    require(site_file.is_file(),'缺少站点配置。按 references/mirror.md 在 EDA 主机配置 '+str(site_file))
    site=json.loads(site_file.read_text())
    if hasattr(a,'view'):
        require(a.view=='schematic','当前只支持保存的 schematic 视图')
    if a.action=='demo':
        require(len({site['model'].upper(),'MIRROR2'})==2,'模型名和示例单元名冲突')
    level={'doctor':-2,'inspect':-1}.get(a.action,PHASES.index(getattr(a,'until','layout')))
    if a.tech:
        require(a.tech==site['tech'],'指定工艺与当前配置不一致，请选择正确站点配置')
    ident(site['model'])
    require(site['metal']=='M1','首个适配器只允许 M1 信号与回流')
    site['cdslib']=str(checked_path(a.cdslib or site['cdslib']))
    state['tools'],checks=prereq(site,level)
    checks[str(site_file)]=sha(site_file)
    state['bindings']=checks
    state['runner']={f.name:sha(f) for f in Path(__file__).resolve().parent.glob('mirror*.py')}
    (d/'cds.lib').write_text('INCLUDE '+site['cdslib']+'\n')
    newlib='Mirror_'+uuid.uuid4().hex[:12]
    is_demo=a.action=='demo'
    lib=newlib if is_demo else getattr(a,'lib',None)
    cell='MIRROR2' if is_demo else getattr(a,'cell',None)
    view=getattr(a,'view','schematic')
    pp=probe(d,site,None if is_demo else lib,cell,view)
    tech=tech_info(pp,site)
    state['technology']=tech
    for key,phase in [('map',0),('models',3)]:
        if level>=phase:
            f=checked_path(Path(tech['pdk'])/site[key])
            require(f.is_file(),'缺少 '+str(f))
            checks[str(f)]=sha(f)
    print('工艺',site['tech'],site['device'],tech['version'],'M1 宽距',tech['min_width'],tech['spacing'],
          '隔离间距',tech['isolation'],'µm',flush=True)
    if a.action=='doctor':
        state['available']={}
        for i,phase in enumerate(PHASES):
            try:
                prereq(site,i)
                for k in ['map']+(['models'] if i==3 else []):
                    require((Path(tech['pdk'])/site[k]).is_file(),'缺少 '+k)
                state['available'][phase]='依赖文件就绪，实际许可需运行确认'
            except (ValueError,KeyError,OSError) as e:
                state['available'][phase]=str(e)
        print(state['available'])
        return
    if is_demo:
        for v in [a.width,a.length]:
            require(0<v<100 and ticks(v,tech['grid'])>0,'演示尺寸超出范围')
        bind(d,site,lib)
        demo(d,site,lib,cell,a.width,a.length,a.swap,tech['symbols'])
        srcdir=d/lib
    else:
        srcdir=Path(next(r[1] for r in pp if r[0]=='INPUT'))
    sch=srcdir/cell/view/'sch.oa'
    checks[str(sch)]=protect(sch)
    rows=read_source(d,site,lib,cell,view)
    circuit=recognize(rows,site['model'])
    if is_demo:
        require((circuit['w'],circuit['l'])==(a.width,a.length),'CDF 回调或保存后尺寸改变')
    state['source']=[lib,cell,view]
    state['circuit']=circuit
    cdl=source(d,site,lib,cell,view,circuit)
    checks[str(cdl)]=sha(cdl)
    verify_unchanged(checks)
    print('原理图与 CDL 一致',circuit['ref'],'→',circuit['copy'],circuit['w'],circuit['l'],flush=True)
    if level<0:
        print('已核对连接与尺寸，尚未创建 PCell 或版图。',circuit['ends'],flush=True)
        return
    if not is_demo:
        bind(d,site,newlib)
    access=characterize(d,site,newlib,cell,circuit['w'],circuit['l'])
    cuts=[r[1] for r in access if r[0]=='CUT']
    state['sample_contact_count']=len(cuts)
    state['sample_contact_off_snap']=[b for b in cuts if any(abs(float(v)/tech['grid']-
             round(float(v)/tech['grid']))>1e-6 for v in re.findall(r'[-+.\dEe]+',b))]
    if not cuts or state['sample_contact_off_snap']:
        print('请复核原生接触孔的吸附与制造网格。保持源参数及 PCell 原样。')
    layout=plan(access,circuit,tech,site)
    dump(d/'layout.json',layout)
    verify_unchanged(checks)
    saved,oa=draw(d,site,newlib,cell,circuit,layout)
    compare_saved(saved,circuit,layout)
    checks[str(oa)]=protect(oa)
    state['candidate']=[newlib,cell,'layout']
    state['layer']=layout['metal']
    state['open_with']=['virtuoso','-cdslib',str(d/'cds.lib')]
    state['bbox_um']=[round(x*tech['grid'],9) for x in layout['bbox']]
    print('已保存并重开',' / '.join(state['candidate']),state['bbox_um'],flush=True)
    gds=stream(d,newlib,cell,tech,site)
    checks[str(gds)]=sha(gds)
    verify_unchanged(checks)
    if level==0:
        return
    drc=physical(d,site,cell)
    state.update(drc=drc,lvs='CORRECT')
    contexts=set(site.get('chip_context',[]))
    state['context_rules']=[k for k in drc['rules'] if k in contexts]
    if drc['total']:
        print('全规则 DRC 有结果。请分开复核芯片环境与模块自身规则。')
    blockers=[k for k in drc['rules'] if k not in contexts]
    require(not blockers,'本地 DRC 需修复，查看结果数据库 '+str(blockers))
    if level==1:
        return
    verify_unchanged(checks)
    parts,counts=extract(d,site,cell,gds,cdl)
    state['xrc']=counts
    state['parasitics']=analyze(parts,cell,circuit)
    dump(d/'parasitics.json',state['parasitics'])
    checks.update({str(f):sha(f) for f in parts})
    verify_unchanged(checks)
    if level==3:
        data=run_bench(d,site,tech,circuit,cell,rows,parts)
        dump(d/'measurements.json',data)
        state['measurements']=data
    verify_unchanged(checks)


def main(argv=None):
    a=args(argv)
    os.umask(0o077)
    if a.action=='setup':
        from mirror_site import configure
        configure(a,checked_path(a.site))
        return 0
    parent=checked_path(a.work or Path.cwd())
    require(parent.is_dir() and os.access(str(parent),os.W_OK),'请选择已存在的可写工作目录')
    d=Path(tempfile.mkdtemp(prefix='mirror_',dir=str(parent)))
    print('本轮输出',d,flush=True)
    state=dict(action=a.action,completed=False,acceptance='未验收',run=str(d))
    try:
        execute(a,d,state)
        verify_unchanged(state['bindings'])
        require(not list(d.glob('Mirror_*/*/*/*cdslck*')),'检查已生成视图的锁')
        state['completed']=True
    except Exception as exc:
        state['error']=str(exc)
        raise
    finally:
        state['review']=findings(d)
        if state['review']:
            print('以下日志存在需复核的事项',', '.join(state['review']))
        state['evidence']={str(f.relative_to(d)):sha(f) for f in d.rglob('*')
                           if f.is_file() and f.suffix in ('.tsv','.png','.json','.report','.summary',
                              '.results','.il','.drc','.lvs','.pex','.log','.rep','.dc','.tran','.scs')}
        dump(d/'result.json',state)
        print('记录',d/'result.json','。执行完成不代表签核，当前未验收。',flush=True)
    return 0


if __name__=='__main__':
    try:
        sys.exit(main())
    except Exception as e:
        print('停止，保留现场。',type(e).__name__,str(e),file=sys.stderr)
        sys.exit(1)
