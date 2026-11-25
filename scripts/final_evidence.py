"""Collect and persist redacted deployment evidence; no service mutations."""
import json
from pathlib import Path
import shlex

from test_host import connect

source = r'''
import json,sys,subprocess,datetime,urllib.request
from pathlib import Path
data=json.load(sys.stdin)
root=Path('/opt/reception-beta')
state=json.loads((root/'evidence/runtime.json').read_text())
assert subprocess.check_output(['hostname'],text=True).strip()=='iZt4n5duosw1toc8qionxnZ'
health=json.load(urllib.request.urlopen('http://127.0.0.1:'+str(state['port'])+'/api/health',timeout=10))
assert health['version']==state['sha']
before=data.pop('containers_before')
after=subprocess.check_output(['docker','ps','--format','{{.ID}} {{.Names}}'],text=True).splitlines()
protected=[line for line in before if 'chatwoot-test' not in line and 'reception-beta' not in line]
assert all(line in after for line in protected),'Unrelated container changed'
for name in (state['api'],state['worker']):
 subprocess.run(['systemctl','is-active','--quiet',name],check=True)
result={**data,'runtime':state,'checked_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
 'protected_containers_unchanged':protected,'memory':subprocess.check_output(['free','-m'],text=True),
 'disk':subprocess.check_output(['df','-h','/opt/reception-beta'],text=True),
 'test_stack_retired':not any('chatwoot-test' in line for line in after)}
path=root/'evidence/final-20261125.json'
path.write_text(json.dumps(result,ensure_ascii=False,indent=2));path.chmod(0o600)
print(json.dumps(result,ensure_ascii=False))
'''

with connect() as c:
    stdin,out,err=c.exec_command('python3 -c '+shlex.quote(source),timeout=90)
    inventory=json.loads(Path('private/inventory-before.json').read_text(encoding='utf8'))
    stdin.write(json.dumps({'containers_before':[item['Id'][:12]+' '+item['Name'].lstrip('/') for item in inventory['containers']],
        'public_checks':json.loads(Path('private/paid-public-acceptance.json').read_text(encoding='utf8')),
        'entrances':json.loads(Path('private/public-final.json').read_text(encoding='utf8')),
        'free_tests':39,'real_models_tested':True,
        'acceptance':json.loads(Path('output/acceptance-20261125/results.json').read_text(encoding='utf8')),
        'summary_recheck':json.loads(Path('private/summary-recheck.json').read_text(encoding='utf8'))}))
    stdin.channel.shutdown_write()
    value,error=out.read().decode(),err.read().decode()
    if out.channel.recv_exit_status():raise RuntimeError(error)
    Path('private/final-evidence.json').write_text(value,encoding='utf8')
    data=json.loads(value)
    print(json.dumps({'runtime':data['runtime']['sha'],'protected_containers':len(data['protected_containers_unchanged']),
        'retired':data['test_stack_retired'],'evidence_saved':True}))
