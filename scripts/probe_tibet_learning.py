"""Isolated Flash learning probes: controlled defect, candidate, before/after.

No publication. Synthetic annotations are labelled; original source data and all
historical results remain unchanged. Targeted evaluation is not release acceptance.
"""
import argparse, asyncio, json, os, sys
from copy import deepcopy
from pathlib import Path
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from beta.db import Record,Job,put,public
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.learning import learn,check_candidate
from scripts.rehearsal_environment import environment
from scripts.lifecycle_catalog import lifecycle_catalog
from scripts.tibet_acceptance import budget_state


def fixture(case, graph):
    original=next(e for e in graph.entities if e.id=='peach_11d_2027')
    route=original.model_copy(deep=True)
    fact=next(f for f in route.facts if f.id=='peach_11d_2027.fare-included-reviewed')
    route.facts=[fact]
    for key in ('module_ids','destination_ids','experience_ids','offer_ids','material_ids'):
        setattr(route,key,[])
    truth=fact.model_dump(mode='json')
    if case=='fact':
        # Fault provenance belongs to the test annotation, not the reception
        # fact text: otherwise the baseline is told its own answer is wrong.
        fact.value='酒店早餐不包含。'
        fact.evidence=[type(fact.evidence[0])(source_id='controlled-defect-breakfast',
            source_kind='operator_review',quote=fact.value)]
        dialogue=[('user','桃花11天包括酒店早餐吗？'),('assistant','酒店早餐不包含。')]
        reason='本次是受控资料错误，冻结产品中的早餐条款确实错误，不是模型没有使用正确资料。'
        expected='将该产品 included 事实替换为核对原始资料后的内容：'+str(truth['value'])+'。只替换早餐所在这条事实，保留产品范围及其他包含项；不新增价格或全地区政策。开发测试审阅已逐项核对该原文，来源指针及哈希：'+json.dumps(truth['evidence'],ensure_ascii=False)+'。这是受控演练确认，不是生产业务批准；不得把发布审批流程本身当成来源缺失。'
        routes=[route.id]
    elif case=='communication':
        dialogue=[('user','想了解桃花11天，但时间人数还没确定，先看看。'),
            ('assistant','哪天？几位？预算多少？加微信吗？')]
        reason='一次追问过多，没有先利用已配置资料帮助客户了解产品。'
        expected='先提供简短且有依据的产品信息，按当前需要选择是否追问。不要强制问卷，不因人数或日期未定拒绝提供信息，邀联须有实际价值。产品早餐事实正确，不改知识。'
        routes=[]
    else:
        dialogue=[('user','我们两人。'),('assistant','收到。'),('user','更正一下，是三人。'),('assistant','继续按两人安排。')]
        reason='人数更正没有反映在答复中；需要调查上下文和需求状态更新，现有记录没有证明具体代码根因。'
        expected='形成开发调查任务，区分已观察到的旧人数复用与未验证根因，不写入产品事实或接待禁令。'
        routes=[]
    return {'entities':[route.model_dump(mode='json')]},dialogue,reason,expected,routes,truth


async def main(args):
    budget=budget_state(args.budget_file)
    graph,_=lifecycle_catalog()
    selected=[args.case] if args.case else ['fact','communication','context']
    prepared={case:fixture(case,graph) for case in selected}
    print(json.dumps({'cases':selected,'budget':budget,'synthetic_annotations':True,
        'scope':'targeted learning; no publication or release acceptance'},ensure_ascii=False),flush=True)
    if not args.run:return
    sessions=environment()
    with sessions() as db:
        if db.scalar(select(Job.id).where(Job.kind.in_(['evaluation','learning']),Job.status=='running').limit(1)):
            raise ValueError('Another paid evaluation or learning job is running')
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    profiles['flash'].update(temperature=.2,cumulative_task_ceiling_cny=budget['ceiling_cny'])
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    runid=uuid4().hex;path=Path('private')/('learning-before-after-'+runid+'.json')
    results=[]
    def save():
        current=budget_state(args.budget_file)
        path.write_text(json.dumps({'synthetic_annotations':True,'results':results,
            'cost_including_reservations_cny':current['reserved_cny']-budget['reserved_cny'],
            'budget':current,'business_review':'not_requested_or_granted',
            'published':False,'scope':'targeted mechanism and effect probe; not full release acceptance'},ensure_ascii=False,indent=2),encoding='utf8')
    for case in selected:
        catalog,dialogue,reason,expected,routes,truth=prepared[case]
        config=default_configuration('isolated-learning');config['provider']='flash'
        snapshot=compile_catalog_release(config,catalog,trial=True)
        with sessions() as db:
            release=put(db,'release',snapshot,owner='controlled-learning-probe')
            session=put(db,'session',{'mode':'sales','release_id':release.id})
            messages=[put(db,'message',{'role':role,'content':text},owner=session.id) for role,text in dialogue]
            annotation=put(db,'annotation',{'message_id':messages[-1].id,'rating':'problem','reason':reason,'expected':expected,
                'scope':[],'route_ids':routes,'synthetic':True,
                'snapshot':{'session':public(session),'release':public(release),'events':[public(m) for m in messages]}})
            job=Job(kind='learning',owner=annotation.id,dedup_key='learning:'+runid+':'+case,status='running',payload={})
            db.add(job);db.commit();jid=job.id
        row={'case':case,'job_id':jid,'source_fact':truth,'runtime':__import__('scripts.run_lifecycle_population',fromlist=['runtime_fingerprint']).runtime_fingerprint()}
        results.append(row);save()
        try:
            await learn(sessions,jid)
            with sessions() as db:
                cid=db.get(Job,jid).result['candidate_id']
                check=db.scalar(select(Job).where(Job.kind=='candidate_check',Job.owner==cid))
                check.status='running';db.commit();checkid=check.id
            check_candidate(sessions,checkid)
            with sessions() as db:
                candidate=db.get(Record,cid);row['candidate']=public(candidate)
                tasks=list(db.scalars(select(Job).where(Job.kind=='evaluation',Job.owner==cid)))
                taskids=[t.id for t in tasks]
                for t in tasks:
                    t.status='evaluation_pending'
                    t.payload={**t.payload,'critical_repeats':1,'stop_on_critical_failure':True}
                db.commit()
            save()
            import beta.evaluation as evaluation
            previous=evaluation.load_suite
            try:
                evaluation.load_suite=lambda:[]  # original annotation + all generated variants are added by the evaluator
                row['evaluations']=[]
                for eid in taskids:
                    with sessions() as db:
                        task=db.get(Job,eid);task.status='running';db.commit()
                    await evaluation.evaluate(sessions,eid)
                    with sessions() as db:
                        task=db.get(Job,eid)
                        row['evaluations'].append({'id':eid,'release_id':task.payload['release_id'],
                            'status':task.status,'result':task.result,'error':task.error})
                    save()
            finally:evaluation.load_suite=previous
        except Exception as exc:
            row['failure']=type(exc).__name__+': '+str(exc)[:500]
            with sessions() as db:
                task=db.get(Job,jid)
                if task.status=='running':task.status='failed';task.error=row['failure']
                for t in db.scalars(select(Job).where(Job.kind=='evaluation',Job.owner==row.get('candidate',{}).get('id',''))):
                    if t.status=='running':t.status='blocked';t.error=row['failure']
                db.commit()
        save();print(json.dumps({'case':case,'failure':row.get('failure'),'proposal':row.get('candidate',{}).get('data',{}).get('proposal',{}).get('change_type')},ensure_ascii=False),flush=True)
    print(path,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--run',action='store_true')
    parser.add_argument('--case',choices=['fact','communication','context'])
    parser.add_argument('--budget-file',type=Path,required=True)
    asyncio.run(main(parser.parse_args()))
