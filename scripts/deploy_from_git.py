"""Fetch the pinned private remote commit; never upload application source."""
import json
import argparse
import os
from pathlib import Path
import shlex
import subprocess

from test_host import connect, command


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--resume-route',action='store_true')
    parser.add_argument('--retire-test-stack',action='store_true')
    parser.add_argument('--rolling',action='store_true')
    parser.add_argument('--fetch-only',action='store_true')
    args=parser.parse_args()
    sha=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    if subprocess.check_output(['git','status','--porcelain'],text=True).strip():
        raise RuntimeError('Commit all deployment code first')
    p=subprocess.run(['git','credential','fill'],input='protocol=https\nhost=github.com\n\n',capture_output=True,text=True,
        env={**os.environ,'GIT_TERMINAL_PROMPT':'0','GCM_INTERACTIVE':'never'},check=True)
    credentials=dict(line.split('=',1) for line in p.stdout.splitlines() if '=' in line)
    remote=r'''
import sys,json,os,subprocess,base64
from pathlib import Path
data=json.load(sys.stdin)
assert subprocess.check_output(['hostname'],text=True).strip()=='iZt4n5duosw1toc8qionxnZ'
sha=data['sha'];assert len(sha)==40 and all(c in '0123456789abcdef' for c in sha)
root=Path('/opt/reception-beta/releases')/sha
root.parent.mkdir(parents=True,exist_ok=True)
header='Authorization: Basic '+base64.b64encode((data['username']+':'+data['password']).encode()).decode()
env={**os.environ,'GIT_TERMINAL_PROMPT':'0','GIT_CONFIG_COUNT':'1','GIT_CONFIG_KEY_0':'http.extraHeader','GIT_CONFIG_VALUE_0':header}
if not root.exists():
 subprocess.run(['git','clone','--quiet','--single-branch','--branch','codex/reception-beta','https://github.com/loxucongue/travel-reception-beta.git',str(root)],env=env,check=True,timeout=120)
subprocess.run(['git','fetch','--quiet','origin',sha],cwd=root,env=env,check=True,timeout=120)
subprocess.run(['git','checkout','--quiet','--detach',sha],cwd=root,check=True,timeout=30)
actual=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
assert actual==sha
print(json.dumps({'checkout':str(root),'sha':actual}))
'''
    with connect() as c:
        stdin,out,err=c.exec_command('python3 -c '+shlex.quote(remote),timeout=180)
        stdin.write(json.dumps({'sha':sha,'username':credentials['username'],'password':credentials['password']}))
        stdin.channel.shutdown_write()
        result,errors=out.read().decode(),err.read().decode()
        if out.channel.recv_exit_status():raise RuntimeError(errors[:600])
        print(result)
        root=json.loads(result)['checkout']
        if args.fetch_only:return
        # Managed remote unit continues if the SSH connection is interrupted.
        unit='reception-beta-bootstrap-'+sha[:8]
        script='rolling_release.py' if args.rolling else 'retire_test_stack.py' if args.retire_test_stack else 'resume_initial_route.py' if args.resume_route else 'bootstrap_remote.py'
        value=command(c,'systemd-run --unit='+unit+' --property=RuntimeMaxSec=1800 --property=CPUQuota=70% --property=MemoryMax=600M --collect /usr/bin/python3 '+shlex.quote(root+'/scripts/'+script))
        Path('private/deploy-task.json').write_text(json.dumps({'sha':sha,'unit':unit,'checkout':root}),encoding='utf8')
        print('Started managed bootstrap:',unit)


if __name__=='__main__':main()
