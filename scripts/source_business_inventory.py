"""Read-only China2Go inventory: business configuration and material schema only."""
import json
import os
from pathlib import Path
import paramiko

def connect_source():
    cfg={}
    for line in Path(os.environ.get('CHINA2GO_DEPLOY_ENV','E:/ai_code/travel_ai_Chatwoot/.env.deploy')).read_text(encoding='utf-8-sig').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k,v=line.split('=',1);cfg[k.strip()]=v.strip().strip('"').strip("'")
    assert cfg['DEPLOY_HOST']=='47.84.62.157'
    c=paramiko.SSHClient();c.load_host_keys('private/china2go-known-hosts')
    c.set_missing_host_key_policy(paramiko.RejectPolicy())
    c.connect(cfg['DEPLOY_HOST'],username=cfg['DEPLOY_SSH_USER'],password=cfg['DEPLOY_SSH_PASSWORD'],timeout=20,
              banner_timeout=20,auth_timeout=20,look_for_keys=False,allow_agent=False)
    return c

if __name__=='__main__':
    source=r'''
import sqlite3,json,subprocess
from pathlib import Path
d=sqlite3.connect('file:/opt/china2go-ai/backend/data/app.db?mode=ro',uri=True)
tables=[r[0] for r in d.execute("select name from sqlite_master where type='table'")]
selected=[t for t in tables if any(x in t for x in ('config','setting','media','material_assets','route','knowledge'))]
result={'hostname':subprocess.check_output(['hostname'],text=True).strip(),'tables':tables,'schemas':{}}
result['settings_keys']=[]
for key,value in d.execute('select key,value from app_settings'):
 try:value=json.loads(value) if isinstance(value,str) else value
 except ValueError:pass
 result['settings_keys'].append({'key':key,'type':type(value).__name__,'keys':list(value) if isinstance(value,dict) else [],'size':len(json.dumps(value))})
for t in selected:
 assert t.replace('_','').isalnum()
 result['schemas'][t]=[r[1:3] for r in d.execute('pragma table_info('+t+')')]
print(json.dumps(result,ensure_ascii=False))
'''
    with connect_source() as c:
        stdin,out,err=c.exec_command('python3 -',timeout=60);stdin.write(source);stdin.channel.shutdown_write()
        data=out.read().decode();error=err.read().decode()
        if out.channel.recv_exit_status():raise RuntimeError(error[:300])
        Path('private/business-inventory.json').write_text(data,encoding='utf8')
        print(json.dumps(json.loads(data)['settings_keys'],ensure_ascii=False))
