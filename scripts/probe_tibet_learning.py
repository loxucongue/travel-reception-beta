"""Three synthetic annotations over sourced Tibet facts; candidate generation only."""
import asyncio,json,sys
from pathlib import Path
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from beta.db import Record,Job,put,public
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.learning import learn,check_candidate
from scripts.rehearsal_environment import environment
from scripts.tibet_acceptance import rehearsal_catalog

async def main():
    if '--run' not in sys.argv:raise SystemExit('Use --run for paid candidate generation; no automatic evaluation or publication.')
    sessions=environment();graph,_=rehearsal_catalog()
    route=next(e for e in graph.entities if e.id=='peach_11d_2027')
    fact=next(f for f in route.facts if f.id=='route.11.price-3')
    route=route.model_copy(deep=True);route.facts=[fact];route.module_ids=[];route.destination_ids=[];route.experience_ids=[];route.offer_ids=[];route.material_ids=[]
    config=default_configuration('isolated-learning');config['provider']='flash'
    snapshot=compile_catalog_release(config,{'entities':[route.model_dump(mode='json')]},trial=True)
    cases=[('fact',[('user','桃花11天包括酒店早餐吗？'),('assistant','酒店早餐不包含。')],
        '回答与本线路费用包含的原始资料不一致。','按本线路原件解释酒店早餐，不扩大为全西藏，也不修改价格。'),
        ('communication',[('user','我们还没决定时间，想先了解。'),('assistant','哪天？几位？预算多少？加微信吗？')],
        '一次追问过多，没有先回应客户当前诉求。','先简短提供有依据的了解方向，由当前需要决定追问，不变成固定问卷。'),
        ('context',[('user','我们两人。'),('assistant','收到。'),('user','更正一下，是三人。'),('assistant','继续按两人安排。')],
        '系统没有承接客户最新人数更正，需要检查上下文和状态更新。','确认三人并调查为何旧状态覆盖新原话，不给产品知识增加人数规则。')]
    if '--case' in sys.argv:
        selected=sys.argv[sys.argv.index('--case')+1]
        if selected not in {c[0] for c in cases}:raise ValueError('Unknown probe case')
        cases=[c for c in cases if c[0]==selected]
    run_id=uuid4().hex;out=Path('private')/('tibet-learning-probe-'+run_id+'.json');results=[]
    with sessions() as db:
        before=db.get(Record,'model-budget').payload['reserved_cny']
        release=put(db,'release',snapshot,owner='synthetic-learning-probe');db.commit();rid=release.id
    def save():
        with sessions() as db:spent=db.get(Record,'model-budget').payload['reserved_cny']-before
        out.write_text(json.dumps({'synthetic_annotations':True,'source_route':route.id,'source_fact':fact.id,
            'release_id':rid,'results':results,'cost_including_reservations_cny':spent,
            'scope':'Real candidate generation and free structural check, not full learning-effect acceptance'},ensure_ascii=False,indent=2),encoding='utf8')
    for name,dialogue,reason,expected in cases:
        with sessions() as db:
            session=put(db,'session',{'mode':'sales','release_id':rid})
            messages=[put(db,'message',{'role':role,'content':text},owner=session.id) for role,text in dialogue]
            annotation=put(db,'annotation',{'message_id':messages[-1].id,'rating':'problem','reason':reason,'expected':expected,
                'scope':[],'route_ids':[route.id] if name=='fact' else [],'synthetic':True,
                'snapshot':{'session':public(session),'release':public(db.get(Record,rid)),'events':[public(m) for m in messages]}})
            job=Job(kind='learning',owner=annotation.id,dedup_key='learning-probe:'+run_id+':'+name,status='running',payload={})
            db.add(job);db.commit();jid=job.id
        row={'case':name,'job_id':jid};results.append(row);save()
        try:
            await learn(sessions,jid)
            with sessions() as db:
                candidate=db.get(Record,db.get(Job,jid).result['candidate_id']);cid=candidate.id
                check=db.scalar(select(Job).where(Job.kind=='candidate_check',Job.owner==cid))
                check.status='running';db.commit();checkid=check.id
            check_candidate(sessions,checkid)
            with sessions() as db:
                candidate=db.get(Record,cid);row['candidate']=public(candidate)
                for task in db.scalars(select(Job).where(Job.kind=='evaluation',Job.owner==cid)):
                    task.status='evaluation_pending'
                db.commit()
        except Exception as exc:
            row['failure']=type(exc).__name__+': '+str(exc)[:500]
            with sessions() as db:
                task=db.get(Job,jid)
                if task.status=='running':task.status='failed';task.error=row['failure'];db.commit()
        save();print(name,row.get('failure') or row['candidate']['data']['proposal']['change_type'],flush=True)
    print(str(out),flush=True)
if __name__=='__main__':asyncio.run(main())
