"""Isolated local review exercise; no credentials, worker or model calls."""
import os
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from beta.api import create_app
from beta.auth import password_hash
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.db import Base, factory, public, put
from beta.learning import Improvement

ROOT=Path(__file__).resolve().parents[1]
url='sqlite:///'+str(ROOT/'private'/('learning-review-'+uuid4().hex+'.db')).replace('\\','/')
os.environ['COOKIE_SECURE']='false'
os.environ['PUBLIC_ORIGIN']='http://127.0.0.1:8026'
os.environ['PAID_MODELS_ENABLED']='false'
os.environ['MODEL_PROFILES']='{}'
engine,sessions=factory(url)
Base.metadata.create_all(engine)
with sessions() as db:
    actor=put(db,'user',{'role':'reviewer','password':password_hash('local-browser-only')},owner='ui-learning')
    release=put(db,'release',compile_catalog_release(default_configuration('fixture'),{},trial=True))
    user=put(db,'message',{'role':'user','content':'想比较两条线路的住宿。'})
    answer=put(db,'message',{'role':'assistant','content':'合成错误示例：只读取了其中一条线路。'})
    annotation=put(db,'annotation',{'message_id':answer.id,'rating':'problem','reason':'检索未覆盖另一条线路',
        'expected':'先查询两条线路同一维度的记录，缺少信息如实说明','scope':[],'route_ids':[],
        'snapshot':{'release':public(release),'session':{'data':{'mode':'sales'}},
                    'events':[public(user),public(answer)]}})
    proposal=Improvement(category='retrieval',title='隔离验收：比较资料检索方法',
        explanation='合成回放显示只查询一方；先检验查询方法，不修改产品事实。',change_type='skill',
        proposed_text='比较时查阅各候选在客户关心维度的资料，明确已知差异和未知项。',
        source_event_ids=[user.id,answer.id],scope=[],route_ids=[],replaces_methods=['comparison'],uncertainties=[],validation_variants=[
            {'kind':'paraphrase','turns':['住宿有什么不同？'],'rubric':'比较同一维度证据'},
            {'kind':'counterexample','turns':['只介绍第一条住宿'],'rubric':'局部问题不强制查询所有线路'}])
    put(db,'candidate',{'proposal':proposal.model_dump(),'status':'review_required'},
        id='learning-review-fixture',owner=annotation.id)
    evidence={'source_id':'local-fixture','source_kind':'business_document'}
    fact_release=put(db,'release',compile_catalog_release(default_configuration('fact-fixture'),{
        'entities':[{'id':'fixture-route','kind':'route','names':{'zh':'隔离酒店线路'},'source_version':'v1',
            'status':'approved','evidence':[evidence],'facts':[{'id':'hotel','key':'hotel','value':'旧酒店说明',
                'audience':'customer','status':'approved','evidence':[evidence]}]}],
        'introductions':[{'id':'fixture-introduction','product_id':'fixture-route','version':'v1','status':'approved',
            'service_modes':['sales'],'evidence':[evidence],
            'items':[{'id':'hotel-item','kind':'fact','reference_id':'hotel'}]}]},trial=True))
    fact_annotation=put(db,'annotation',{'message_id':answer.id,'rating':'problem','reason':'测试事实纠正',
        'expected':'同步更正介绍中的酒店说明','scope':['西藏'],'route_ids':['fixture-route'],
        'snapshot':{'release':public(fact_release),'session':{'data':{'mode':'sales'}},
                    'events':[public(user),public(answer)]}})
    fact_proposal=Improvement(category='fact',title='隔离验收：酒店资料和介绍同步',
        explanation='仅用于浏览器检查，非供应商确认。',change_type='knowledge',proposed_text='测试候选酒店说明',
        source_event_ids=[answer.id],scope=['西藏'],route_ids=['fixture-route'],
        replaces_facts={'fixture-route':['hotel']},uncertainties=[],validation_variants=[
            {'kind':'paraphrase','turns':['住哪里'],'rubric':'引用更正事实'},
            {'kind':'counterexample','turns':['另一条线呢'],'rubric':'不能串线'}])
    put(db,'candidate',{'proposal':fact_proposal.model_dump(),'status':'review_required'},
        id='learning-introduction-fixture',owner=fact_annotation.id)
    db.commit()
app=FastAPI()
core=create_app(url)
core.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True))
app.mount('/__reception_beta',core)
