"""Read-only runtime map for the next Beta release. Never prints environment secrets."""
import json,shlex,datetime
from pathlib import Path
from test_host import connect

source=r'''
import json,subprocess
from pathlib import Path
def output(args):return subprocess.check_output(args,text=True,timeout=30)
assert output(['hostname']).strip()=='iZt4n5duosw1toc8qionxnZ'
root=Path('/opt/reception-beta');state=json.loads((root/'evidence/runtime.json').read_text())
containers=[]
for id in output(['docker','ps','-q']).split():
 r=json.loads(output(['docker','inspect',id]))[0]
 containers.append({k:r.get(k) for k in ('Id','Name','Image','Mounts','State','NetworkSettings')})
print(json.dumps({'runtime':state,'current':str((root/'current').resolve()),'containers':containers,
 'nginx':output(['nginx','-T']),'memory':output(['free','-m']),'disk':output(['df','-h','/opt/reception-beta']),
 'units':output(['systemctl','show',state['api'],state['worker'],'-p','Id,ActiveState,MainPID,ExecMainStartTimestamp,WorkingDirectory'])}))
'''
with connect() as c:
 _,out,err=c.exec_command('python3 -c '+shlex.quote(source),timeout=90)
 value=out.read().decode();error=err.read().decode()
 if out.channel.recv_exit_status():raise RuntimeError(error[:500])
 data=json.loads(value)
 path=Path('private/current-deploy-inventory.json');path.write_text(value,encoding='utf8')
 print(json.dumps({'runtime':data['runtime'],'containers':len(data['containers']),'memory':data['memory'],'disk':data['disk'],'units':data['units']}))
