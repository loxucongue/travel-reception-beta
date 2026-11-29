"""Run the pinned catalogue importer under the actual release environment."""
import json,shlex
from pathlib import Path
from test_host import connect
source=r'''
import os,json,runpy,sys,subprocess,io,contextlib
from pathlib import Path
assert subprocess.check_output(['hostname'],text=True).strip()=='iZt4n5duosw1toc8qionxnZ'
root=Path('/opt/reception-beta');state=json.loads((root/'evidence/runtime.json').read_text());release=(root/'current').resolve()
assert release.name==state['sha']
path=root/'config'/('release-'+state['sha'][:8]+'.env')
for line in path.read_text().splitlines():
 if '=' in line:
  k,v=line.split('=',1);os.environ[k]=v
os.environ['BETA_CATALOG']=str(release/'seed/tibet-v2/catalog.json')
os.chdir(release);sys.path.insert(0,str(release))
stream=io.StringIO()
with contextlib.redirect_stdout(stream):runpy.run_path(str(release/'scripts/import_catalog.py'),run_name='__main__')
value=json.loads(stream.getvalue());value['runtime']=state['sha']
(root/'evidence/tibet-v2-candidate-import.json').write_text(json.dumps(value,ensure_ascii=False,indent=2))
print(json.dumps(value))
'''
with connect() as c:
 _,out,err=c.exec_command('/opt/reception-beta/venv/bin/python -c '+shlex.quote(source),timeout=90)
 value,error=out.read().decode(),err.read().decode()
 if out.channel.recv_exit_status():raise RuntimeError(error[:600])
 Path('private/remote-catalog-import.json').write_text(value,encoding='utf8')
 print(value)
