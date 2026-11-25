"""Executed from pinned checkout; only model credential arrives on encrypted stdin."""
import json,os,sys,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from beta.db import factory,Record,put
from beta.config import seed_config,compile_release
from scripts.real_acceptance import knowledge

assert subprocess.check_output(['hostname'],text=True).strip()=='iZt4n5duosw1toc8qionxnZ'
secret=json.load(sys.stdin)
root=Path('/opt/reception-beta');path=root/'config/runtime.env'
env=dict(line.split('=',1) for line in path.read_text().splitlines() if '=' in line)
os.environ.update(env)
_,sessions=factory()
with sessions() as db:
    budget=db.get(Record,'model-budget')
    if budget:
        assert budget.payload['limit_cny']<=5,'Do not overwrite a different allocation'
    else:
        put(db,'budget',{'approved':True,'limit_cny':5,'reserved_cny':0,'authorization':'2026-11-25 user 30 CNY; local25 + server5'},id='model-budget')
    key='paid-rehearsal-20261125'
    if not db.get(Record,key):
        cfg=seed_config();cfg['name']='北京上海 · 工程演练候选（未业务发布）';cfg['provider']='flash'
        cfg['knowledge_ids']=[k['id'] for k in knowledge()]
        cfg['policy']['max_rounds']=8;cfg['policy']['timeout_seconds']=180
        put(db,'release',{**compile_release(cfg,knowledge()),'trial_only':True,'business_review':'pending'},id=key)
    db.commit()
env['PAID_MODELS_ENABLED']='true';env['BETA_TEST_MODEL_KEY']=secret['key'];env['MODEL_PROFILES']=json.dumps(secret['profiles'],separators=(',',':'))
pending=path.with_suffix('.pending')
pending.write_text(''.join(k+'='+v+'\n' for k,v in env.items()))
pending.chmod(0o640);subprocess.run(['chown','root:reception-beta',str(pending)],check=True)
pending.replace(path)
print('Configured rehearsal models, trial release and 5 CNY server sub-budget; running services unchanged until rolling release')
