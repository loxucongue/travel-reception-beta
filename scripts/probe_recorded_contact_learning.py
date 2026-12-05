"""Generate, never publish, a method candidate from a saved rehearsal review."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from beta.db import Record,Job,put,public
from beta.learning import learn,check_candidate
from scripts.tibet_acceptance import budget_state
from scripts.rehearsal_environment import environment


async def main(args):
    budget=budget_state(args.budget_file)
    sessions=environment()
    with sessions() as db:
        source=db.get(Record,args.result_id)
        if not source or source.kind!='evaluation_case':raise ValueError('Saved evaluation case required')
        session=db.get(Record,source.payload['session_id'])
        job=db.get(Job,source.owner)
        release=db.get(Record,job.payload['release_id'])
        if session.payload['release_id']!=release.id or session.payload['mode']!='sales':
            raise ValueError('Expected original sales rehearsal release')
        target_id=next(t['metrics']['message_id'] for t in reversed(source.payload['dialogue'])
            if t.get('output') and t.get('metrics',{}).get('message_id'))
        events=list(db.scalars(select(Record).where(Record.owner==session.id)
                    .order_by(Record.created_at,Record.id)))
        target=next(i for i,e in enumerate(events) if e.id==target_id)
        events=events[:target+1]
        data={'message_id':target_id,'rating':'problem','route_ids':[],'scope':[],
            'review_origin':'development review of real model rehearsal; not production business approval',
            'source_result_id':source.id,
            'reason':'这段销售咨询在连续三次答复中反复提出Email或微信邀请，客户没有回应前一次邀请，而是继续问住宿、再说和家人讨论。已有可用事实，问题在交流推进方法，不是产品资料。',
            'expected':'修订现有 contact 基础方法在 sales 模式的实现，保留一次有具体价值、明确自愿的联系方式邀请。区分还没邀请和已提出但未回应；未回应时继续在当前平台服务，不因每次有新的资料可分享就再次询问联系方式。客户主动重开联系方式话题时正常承接。反例覆盖尚未邀请的新客准备和家人讨论、明确拒联、已留资以及原平台模式。留给主模型判断时机和措辞，不加固定触发词、轮数、时间阈值或全局禁止句，不修改价格权益。',
            'snapshot':{'session':public(session),'release':public(release),'events':[public(e) for e in events]}}
        original_hash=hashlib.sha256(json.dumps(source.payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if not args.run:
            print(json.dumps({'status':'prepared','source_result':source.id,'target':target_id,
                'event_count':len(events),'budget':budget,'paid_calls':0}));return
        if budget['remaining_cny']<1:raise ValueError('Insufficient existing authorization')
        if db.scalar(select(Job.id).where(Job.kind.in_(['learning','evaluation']),Job.status=='running').limit(1)):
            raise ValueError('Another paid learning/evaluation is running')
        annotation=put(db,'annotation',data)
        learning=Job(kind='learning',owner=annotation.id,dedup_key='recorded-contact:'+annotation.id,status='running',payload={})
        db.add(learning);db.commit();jid=learning.id
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    profiles['flash'].update(thinking='disabled',temperature=.2,cumulative_task_ceiling_cny=budget['ceiling_cny'])
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    receipt={'source_result_id':args.result_id,'original_sha256':original_hash,'job_id':jid,
             'published':False,'business_approved':False,'budget_before':budget}
    try:
        await learn(sessions,jid)
        with sessions() as db:
            candidate_id=db.get(Job,jid).result['candidate_id']
            check=db.scalar(select(Job).where(Job.kind=='candidate_check',Job.owner==candidate_id))
            check.status='running';db.commit();check_id=check.id
        check_candidate(sessions,check_id)
        with sessions() as db:
            candidate=db.get(Record,candidate_id)
            receipt['candidate']=public(candidate)
            tasks=list(db.scalars(select(Job).where(Job.kind=='evaluation',Job.owner==candidate_id)))
            for task in tasks:task.status='evaluation_pending'
            receipt['evaluation_ids']=[t.id for t in tasks]
            db.commit()
    except Exception as exc:
        receipt['error']=type(exc).__name__+': '+str(exc)[:300]
        with sessions() as db:
            task=db.get(Job,jid)
            if task.status=='running':task.status='failed';task.error=receipt['error'];db.commit()
    receipt['budget_after']=budget_state(args.budget_file)
    path=Path('private')/('recorded-contact-learning-'+jid+'.json')
    path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'job_id':jid,'candidate_id':receipt.get('candidate',{}).get('id'),
        'error':receipt.get('error'),'receipt':str(path),'published':False},ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--result-id',required=True);p.add_argument('--budget-file',required=True)
    p.add_argument('--run',action='store_true')
    asyncio.run(main(p.parse_args()))
