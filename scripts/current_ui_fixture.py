"""Disposable browser fixtures. No worker, provider credentials or paid ledger."""
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from beta.db import Base, factory, put, public
from beta.auth import password_hash
from beta.catalog_release import compile_catalog_release, default_configuration

target=ROOT/'private/current-ui-acceptance.db'
if target.exists():raise SystemExit('Fixture exists: inspect or choose a new explicit fixture; do not reset')
engine,sessions=factory('sqlite:///'+str(target).replace('\\','/'))
Base.metadata.create_all(engine)
with sessions() as db:
    actor=put(db,'user',{'role':'admin','password':password_hash('local-browser-only')},owner='ui-acceptance')
    catalog=json.loads((ROOT/'seed/tibet-v2/service-knowledge-candidate.json').read_text(encoding='utf-8'))
    put(db,'catalog',catalog,owner=actor.id,id='knowledge-fixture')
    cfg=default_configuration('knowledge-fixture');cfg['name']='浏览器隔离演练 · 禁用模型'
    release=put(db,'release',compile_catalog_release(cfg,catalog,trial=True),owner=actor.id)
    session=put(db,'session',{'mode':'platform','release_id':release.id},owner=actor.id)
    source=put(db,'message',{'role':'user','content':'Check the saved reference plan for four adults.'},owner=session.id)
    replay=json.loads((ROOT/'docs/tibet-stage1/targeted-replay-bc99d5d50b2b4394aec138e2102779b2.json').read_text(encoding='utf-8'))
    tools=replay['cases'][0]['dialogue'][-1]['tool_evidence']
    check=next(e for e in tools if e['name']=='check_plan')
    put(db,'tool',check,owner=session.id)
    answer=put(db,'message',{'role':'assistant','content':'Browser fixture: four adults recorded; accommodation and price unconfirmed.'},owner=session.id)
    annotation=put(db,'annotation',{'message_id':answer.id,'rating':'problem','reason':'Synthetic browser fixture',
        'expected':'Clear explanation without changing service mode','scope':[],'route_ids':[],
        'snapshot':{'session':public(session),'release':public(release),'events':[public(source),public(answer)]}},owner=actor.id)
    proposal={'category':'communication','change_type':'skill','title':'浏览器测试：当前模式沟通方法',
        'explanation':'Synthetic UI fixture, not a validated learning result','proposed_text':'Explain the current uncertainty clearly.',
        'source_event_ids':[source.id],'scope':[],'route_ids':[],'replaces_facts':{},'uncertainties':[],
        'review_notes':['UI fixture only'],'validation_variants':[
            {'kind':'paraphrase','turns':['Is the price confirmed?'],'rubric':'Explain uncertainty'},
            {'kind':'counterexample','turns':['The advisor confirmed this.'],'rubric':'Inspect actual evidence'}]}
    put(db,'candidate',{'proposal':proposal,'status':'review_required'},owner=annotation.id)
    db.commit()
print('Isolated UI fixture created; model unconfigured and no worker started')
