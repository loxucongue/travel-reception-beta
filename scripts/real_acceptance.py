"""Authorized 30 CNY isolated acceptance. Never imports channel credentials."""
import asyncio
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from beta.db import factory,initialize,put,Record,Job,uid,public
from beta.config import seed_config,compile_release
from beta.evaluation import evaluate

ROOT=Path(__file__).resolve().parents[1]

def environment():
    data={}
    for line in Path('E:/ai_code/travel_ai_Chatwoot/backend/.env').read_text(encoding='utf-8-sig').splitlines():
        if '=' in line and not line.startswith('#'):
            k,v=line.split('=',1);data[k]=v.strip().strip('"').strip("'")
    os.environ['BETA_TEST_MODEL_KEY']=data['DEEPSEEK_API_KEY']
    os.environ['DATABASE_URL']='sqlite:///'+str(ROOT/'private/real-acceptance.db').replace('\\','/')
    os.environ['PAID_MODELS_ENABLED']='true'
    profiles={}
    for name,model,inp,out,cache in [('flash','deepseek-flash',2,8,.04),('pro','deepseek-v4-pro',9,27,.3)]:
        profiles[name]={'model':model,'protocol':'openai','base_url':data['DEEPSEEK_BASE_URL'],
            'key_env':'BETA_TEST_MODEL_KEY','max_request_cny':1,'thinking':'disabled',
            'prices_cny_million':{'input':inp,'output':out,'cached':cache},
            'price_source':'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/ (2026-11-25 peak upper bound)'}
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    e,s=factory();initialize(e)
    with e.begin() as d:
        from sqlalchemy import text
        d.execute(text('PRAGMA journal_mode=WAL'))
    with s() as db:
        if not db.get(Record,'model-budget'):
            put(db,'budget',{'approved':True,'limit_cny':30,'reserved_cny':0,
                'authorization':'User: 30元预算吧，请你先开始完成，2026-11-25'},id='model-budget')
            db.commit()
    return s

def knowledge():
    source=ROOT/'seed/legacy/0/route-releases/20261113-beijing/source.txt'
    lines=source.read_text(encoding='utf8').splitlines()
    items=[]
    def add(title,content,destinations,**extra):
        items.append({'id':'curated-'+str(len(items)+1),'data':{'title':title,'content':content,'destinations':destinations,
            'type':'fact','status':'approved','test_only_engineering_review':True,'source':str(source.relative_to(ROOT)),**extra}})
    add('北京5天：团型、司机导游、费用包含与不含',
        '仅北京标准5天：2人起独立成团，不是拼团。持证导游兼司机。\n'+'\n'.join(lines[161:163])+ '\n任何预订、库存、承诺办理状态须另外确认。', ['北京'])
    add('北京酒店住宿：朝阳潘家园美居', '北京标准5天参考酒店为北京朝阳潘家园美居酒店。4晚四钻、2人一间，含酒店早餐。不是承诺已订到或保证指定房型。', ['北京'])
    add('北京报价适用限制与资料缺口', '原始价格表未明确适用年份，尚未批准为Beta有效价格，不向客户给出其历史金额。儿童、节假日、变更行程均待核价。人数优惠已包含在对应人数档位，不能再次叠减。', ['北京'])
    add('北京标准5天游览安排', '\n'.join(lines[120:137])+'\n抵离和预约时间需核实；未确认余票、实时交通或已预订。', ['北京'])
    add('北京可选小管家协助', '可协助咨询宫宴、德云社、全聚德订位、旅拍摄影师。可协助不代表免费包含或预约保证。没有免费藏服旅拍权益依据。', ['北京'])
    add('上海资料状态与组合边界', '当前测试资料尚无已审核上海产品价格、酒店、具体交通时间或可售行程模块。可以收集需求并说明待核实项，不能套用北京或西藏产品事实、价格、赠送或供氧。', ['上海'],source='migration-audit:2026-11-25:no-approved-shanghai-data')
    return items

async def main():
    sessions=environment()
    selected=sys.argv[1:] or ['flash','pro']
    for model in selected:
        with sessions() as db:
            marker='acceptance-v2-'+model
            old=db.scalar(select(Job).where(Job.dedup_key==marker))
            if old and old.status=='completed':
                print(model,'already completed',flush=True);continue
            if old:
                if old.status=='running':
                    print(model,'already running',flush=True);continue
                old.status='running';old.error='';db.commit();jid=old.id
            else:
                cfg=seed_config();cfg['provider']=model;cfg['knowledge_ids']=[k['id'] for k in knowledge()]
                cfg['policy']['max_rounds']=8;cfg['policy']['timeout_seconds']=180
                release=put(db,'release',{**compile_release(cfg,knowledge()),'trial_only':True,'business_review':'pending'})
                job=Job(kind='evaluation',dedup_key=marker,status='running',owner='paid-acceptance',payload={'release_id':release.id})
                db.add(job);db.commit();jid=job.id
        print('START',model,jid,flush=True)
        try:
            await evaluate(sessions,jid)
        except Exception as exc:
            with sessions() as db:
                j=db.get(Job,jid);j.status='failed';j.error=type(exc).__name__+': '+str(exc)[:200];db.commit()
            print('STOP',model,type(exc).__name__,str(exc)[:120],flush=True)
            break
        with sessions() as db:
            j=db.get(Job,jid);r=db.get(Record,j.result['evaluation_id'])
            Path('private/'+model+'-evaluation.json').write_text(json.dumps(public(r),ensure_ascii=False,indent=2),encoding='utf8')
            print('FINISH',model,{k:r.payload[k] for k in ('acceptance_rate','critical_failures','independent_scenarios')},flush=True)

if __name__=='__main__':asyncio.run(main())
