"""Targeted paid Flash conversations, same cumulative ledger, explicit review."""
import asyncio
import json
import os
import sys
import argparse
import socket
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.rehearsal_environment import environment
from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import reception
from beta.db import Job, Record, put, uid
from beta.domain import Customer, TripNeeds
from beta.evaluation_checkpoint import collect_turn
from beta.business_clock import frozen_business_time

OUT=Path(os.environ.get('BETA_QUALITY_REVIEW_DIR',str(ROOT/'private/quality-review-20261208')))
CASES=[
    {'id':'beijing-quality','mode':'sales','turns':[
        '北京想玩3天，帶爸媽，喜歡老北京和長城，可以怎麼安排？',
        '能看照片嗎？爸媽不太能爬很多樓梯。',
        '包團多少錢？住哪家酒店？',
        '我們一共3位成人，明年5月，暫時想討論一下。']},
    {'id':'holiday-quality','mode':'au_chinese','turns':[
        '我们住新州，想用2027年学校秋假去看桃花，假期够吗？',
        '还不知道航班，也不想请太多年假，你能保证4月10日到就赶上吗？',
        '先不用联系方式，我自己看看。']},
    {'id':'extension-language','mode':'en_advisor','turns':[
        'We are two adults considering the English private 8-day Lhasa and Everest trip. Could we add Chengdu? We like culture and relaxed days.',
        'Could you show a photo and suggest what to do there? No fixed dates yet.',
        '中文也可以，想先和家人商量。請在這裡聊，不用電話。']},
    {'id':'sales-value','mode':'sales','turns':[
        '上海蘇杭烏鎮5天，兩位成人，先告訴我亮點和費用包含什麼，不用全套介紹。',
        '看起來不錯，我先和朋友討論一下。',
        '不用加好友，我們就在這裡聊。宋宴和旅拍都是送的嗎？']},
]


async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('label');parser.add_argument('cases',nargs='*')
    parser.add_argument('--server',action='store_true')
    parser.add_argument('--reasoned',action='store_true',help='Same authorized Flash, separate frozen reasoning profile')
    args=parser.parse_args()
    if args.server:
        from beta.db import factory
        assert socket.gethostname()=='iZt4n5duosw1toc8qionxnZ'
        assert '127.0.0.1:15439/beta' in os.environ['DATABASE_URL']
        _,sessions=factory()
        with sessions() as db:
            budget=db.get(Record,'model-budget').payload
            assert budget.get('approved') and budget.get('allocation_receipts')
            allocations=[db.get(Record,k).payload for k in budget['allocation_receipts']]
            allocation=next(a for a in allocations if a['purpose']=='console-acceptance-20261208')
            ceiling=min(budget['limit_cny'],allocation['remote_ceiling_cny'])
    else:
        sessions=environment()
        auth=json.loads((ROOT/'private/lifecycle-budget-20261206-batch2.json').read_text('utf8'))
        ceiling=auth['task_stop_at_reserved_cny']
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    for p in profiles.values():
        assert p['model']=='deepseek-flash'
        p['cumulative_task_ceiling_cny']=ceiling
    if args.reasoned:
        profiles['flash_quality']={**profiles['flash'],'thinking':'enabled','reasoning_effort':'low'}
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    label=args.label
    path=OUT/(label+'.json')
    if path.exists():raise ValueError('Keep old evidence; choose a new label')
    selected=CASES if not args.cases else [c for c in CASES if c['id'] in args.cases]
    assert selected
    cfg=json.loads((OUT/'configuration.json').read_text('utf8'))
    if args.reasoned:
        cfg['provider']='flash_quality'
        cfg['policy']['max_output_tokens']=8192
    graph=json.loads((OUT/'catalog.json').read_text('utf8'))
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    with sessions() as db:
        release=put(db,'release',snapshot,owner='quality-review-20261208')
        rid=release.id
        before=db.get(Record,'model-budget').payload['reserved_cny']
        db.commit()
    result={'release_id':rid,'digest':snapshot['digest'],'model_spec':snapshot['model_spec'],
            'ceiling_cny':ceiling,'before_reserved_cny':before,
            'cases':selected,'dialogues':[],'assessment':'Pending separate evidence-based review, no paid self-judge',
            'scope':'Targeted regression, not full 40-case/business acceptance'}
    def save():path.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    save()
    with frozen_business_time('2026-12-08T15:00:00+08:00'):
        for case in selected:
            with sessions() as db:
                c=put(db,'customer',Customer().model_dump(mode='json'),owner='evaluation:'+label)
                t=put(db,'trip',TripNeeds(customer_id=c.id).model_dump(mode='json'),owner='evaluation:'+label)
                s=put(db,'session',{'release_id':rid,'mode':case['mode'],'needs':{},'evaluation':label,'trip_id':t.id,'case_id':case['id']},owner='evaluation:'+label)
                c.payload={**c.payload,'trip_ids':[t.id]};t.payload={**t.payload,'conversation_ids':[s.id]}
                sid=s.id;db.commit()
            dialogue={'case_id':case['id'],'session_id':sid,'turns':[]}
            result['dialogues'].append(dialogue);save()
            for text in case['turns']:
                with sessions() as db:
                    s=db.get(Record,sid);s.revision+=1
                    m=put(db,'message',{'role':'user','content':text,'occurred_at':'2026-12-08T15:00:00+08:00'},owner=sid)
                    j=Job(kind='evaluation_turn',dedup_key=uid(),owner=sid,status='running',payload={'revision':s.revision,'message_id':m.id})
                    db.add(j);db.flush();jid=j.id;db.commit()
                result['pending']={'job_id':jid,'case_id':case['id']};save()
                try:await reception(sessions,jid)
                except Exception as exc:
                    result['incomplete']={'job_id':jid,'error':type(exc).__name__+': '+str(exc)[:220]}
                    with sessions() as db:
                        failed=db.get(Job,jid)
                        if failed.status=='running':
                            failed.status='failed';failed.error=result['incomplete']['error']
                        result['after_reserved_cny']=db.get(Record,'model-budget').payload['reserved_cny']
                        db.commit()
                    save();print(json.dumps(result['incomplete']),flush=True);return
                with sessions() as db:
                    output=collect_turn(db,jid,sid,text)
                    result['after_reserved_cny']=db.get(Record,'model-budget').payload['reserved_cny']
                dialogue['turns'].append(output);result.pop('pending',None);save()
                print(json.dumps({'case':case['id'],'turn':len(dialogue['turns']),'status':output['job_status'],'cost_including_reserves':result['after_reserved_cny']-before}),flush=True)
                if output['job_status']!='completed':return
    result['completed']=True;save()


if __name__=='__main__':asyncio.run(main())
