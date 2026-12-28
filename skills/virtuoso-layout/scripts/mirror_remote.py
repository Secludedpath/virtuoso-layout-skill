"""Run the packaged mirror flow over an already configured OpenSSH connection."""
import argparse
from pathlib import Path
import re
import subprocess
import sys

FILES=('mirror.py','mirror_oa.py','mirror_core.py','mirror_verify.py','mirror_bench.py','mirror_rc.py','mirror_site.py')


def payload(argv):
    code={name:(Path(__file__).resolve().parent/name).read_text(encoding='utf8') for name in FILES}
    # No shell interpolation. Only the packaged programs and public CLI arguments
    # travel over stdin. The site profile and all results stay on the EDA host.
    return ("""import os,sys,tempfile,subprocess,json
from pathlib import Path
os.umask(0o077)
with tempfile.TemporaryDirectory(prefix='mirror_cli_') as dest:
    d=Path(dest)
    for k,v in %r.items():
        (d/k).write_text(v,encoding='utf8')
    command=[sys.executable,'-B',str(d/'mirror.py')]+%r
    sys.exit(subprocess.call(command,stdin=subprocess.DEVNULL))
""" % (code,argv)).encode('utf8')


def main(argv):
    p=argparse.ArgumentParser(description='通过已授权的 SSH 运行，站点与工程路径均在 EDA 主机')
    p.add_argument('--host',required=True)
    p.add_argument('--config',help='本机已有的 OpenSSH 配置文件')
    p.add_argument('options',nargs=argparse.REMAINDER)
    a=p.parse_args(argv)
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_@.-]*',a.host):
        p.error('请使用 SSH 站点别名或主机名')
    options=a.options
    if options[:1]==['--']:
        options=options[1:]
    if '--work' not in options:
        p.error('请在 -- 后指定 --work 和远程输出目录')
    ssh=['ssh','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=10']
    if a.config:
        ssh.extend(['-F',a.config])
    result=subprocess.run(ssh+[a.host,'python3 -'],input=payload(options))
    if result.returncode:
        print('请先核实远端状态及已输出的目录，连接中断不代表写入失败。不要自动重放。',file=sys.stderr)
    return result.returncode


if __name__=='__main__':
    sys.exit(main(sys.argv[1:]))
