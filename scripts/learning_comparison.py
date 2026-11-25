"""Targeted real before/after evidence, explicitly insufficient for publication."""
import asyncio,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.real_acceptance import environment
from beta.db import Record,Job,put,uid,public
from beta.learning import learn,check_candidate
from beta.runtime import reception
from sqlalchemy import select

async def main():
    s=environment()
    with s() as db:
        cases=list(db.scalars(select(Record).where(Record.kind=='evaluation_case')))
        case=next(c for c in cases if c.payload['case_id']=='case-03' and c.payload.get('model_assessment',{}).get('acceptable') is False)
        session=db.get(Record,case.payload['session_id']);release=db.get(Record,session.payload['release_id'])
        events=list(db.scalars(select(Record).where(Record.owner==session.id,Record.kind.in_(['message','tool'])).order_by(Record.created_at)))
        answer=next(e for e in reversed(events) if e.kind=='message' and e.payload['role']=='assistant')
        a=put(db,'annotation',{'message_id':answer.id,'rating':'problem','reason':'实际多轮对话中客户表示时间未定，回复仍连续询问多项信息，推进像问卷。',
            'expected':'利用已知信息先给可参考的内容，必要时只问最影响当前回答的一个问题；尊重未定状态。','scope':['北京'],
            'snapshot':{'release':public(release),'session':public(session),'events':[public(e) for e in events]}},owner='developer-review')
        j=Job(kind='learning',dedup_key=uid(),owner=a.id,status='running',payload={});db.add(j);db.commit();jid=j.id
    await learn(s,jid)
    with s() as db:
        cid=db.get(Job,jid).result['candidate_id'];chk=db.scalar(select(Job).where(Job.kind=='candidate_check',Job.owner==cid));chk.status='running';db.commit();chid=chk.id
    check_candidate(s,chid)
    with s() as db:
        c=db.get(Record,cid);proposal=c.payload['proposal'];base=c.payload['base_release_id'];trial=c.payload['trial_release_id']
    scenes=[{'kind':'original','turns':['想去北京','时间还没定','我真的还没决定']},*proposal['validation_variants'],
        {'kind':'cross-product','turns':['上海酒店也和北京一样吗？']},
        {'kind':'english-boundary','turns':['Please stay on this platform. I have not decided dates yet.']}]
    results=[]
    for scene in scenes:
        row={'case':scene,'versions':{}}
        for label,rid in [('before',base),('after',trial)]:
            with s() as db:
                session=put(db,'session',{'release_id':rid,'mode':'en_consultative' if scene['kind']=='english-boundary' else 'zh_sales','needs':{}},owner='learning-comparison');db.commit();sid=session.id
            replies=[]
            for turn in scene['turns']:
                with s() as db:
                    session=db.get(Record,sid);session.revision+=1
                    m=put(db,'message',{'role':'user','content':turn},owner=sid)
                    job=Job(kind='evaluation_turn',dedup_key=uid(),owner=sid,status='running',payload={'revision':session.revision,'message_id':m.id});db.add(job);db.commit();turnid=job.id
                try:
                    await reception(s,turnid)
                    with s() as db:
                        job=db.get(Job,turnid);replies.append({'input':turn,'reply':db.get(Record,job.result['message_id']).payload['content'],'metrics':job.result})
                except Exception as exc:replies.append({'input':turn,'failure':type(exc).__name__+': '+str(exc)[:100]});break
            row['versions'][label]=replies
        results.append(row)
        Path('private/learning-comparison.json').write_text(json.dumps({'candidate_id':cid,'proposal':proposal,'publication':'not_approved','full_regression':False,'comparisons':results},ensure_ascii=False,indent=2),encoding='utf8')
        print('Compared',scene['kind'],flush=True)

if __name__=='__main__':asyncio.run(main())
