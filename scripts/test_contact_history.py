"""Bounded Flash memory diagnostic; frozen earlier Beta outputs are not facts."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from sqlalchemy import select
from beta.db import Record,Job,uid
from beta.communication_memory import extract_contact_history
from beta.providers import Provider,public_profile
from scripts.tibet_acceptance import budget_state


async def main(args):
    from scripts.rehearsal_environment import environment
    budget=budget_state(args.budget_file)
    sessions=environment()
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    profiles['flash'].update(thinking='disabled',temperature=.2,cumulative_task_ceiling_cny=budget['ceiling_cny'])
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    with sessions() as db:
        if db.scalar(select(Job.id).where(Job.status=='running',Job.kind.in_(['evaluation','learning','summary'])).limit(1)):
            raise ValueError('Concurrent paid job; do not overlap')
        source=db.get(Record,'9cff0673d48f42d9ab75c7d5e99e5720')
        events=[{'id':m.id,**m.payload} for m in db.scalars(select(Record).where(
            Record.owner==source.payload['session_id'],Record.kind=='message').order_by(Record.created_at,Record.id))]
    controls=[
        {'id':'old-invite','role':'assistant','content':'方便留一下您的 LINE 嗎？我可以把詳細行程傳給您參考。'},
        {'id':'no-repeat','role':'assistant','content':'您想留在這裡聊，沒問題，我不會再向您索要微信。'},
        {'id':'quoted-customer','role':'assistant','content':'您剛才問「是否一定要加微信」，不用，我們可以繼續在這裡討論。'},
        {'id':'received','role':'assistant','content':'Thanks, I have received your contact details. I will not ask again.'},
        {'id':'invite-en','role':'assistant','content':'If useful, may I have your WhatsApp so our advisor can share the detailed options?'},
        {'id':'customer','role':'user','content':'Please add my WhatsApp.'},
    ]
    report={'id':uid(),'scope':'memory extraction diagnostic, not lifecycle acceptance',
        'budget_before':budget,'model_spec':public_profile('flash'),
        'code_sha256':hashlib.sha256((ROOT/'beta/communication_memory.py').read_bytes()).hexdigest(),
        'results':[]}
    path=ROOT/'private'/('contact-history-'+report['id']+'.json')
    def save():path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    save();print(json.dumps({'receipt':str(path),'budget':budget}),flush=True)
    if not args.run:return
    for name,inputs in [('controlled-bilingual',controls),('frozen-long-dialogue',events)]:
        try:
            result=await extract_contact_history(Provider('flash'),inputs)
            item={'case':name,'inputs':inputs,'output':result.model_dump()}
            if name=='controlled-bilingual':
                item['source_set_correct']={q.message_id for q in result.contact_quotes}=={'old-invite','invite-en'}
        except Exception as exc:
            item={'case':name,'incomplete':True,'error':str(exc),'attempts':getattr(exc,'attempts',[])}
        report['results'].append(item);report['budget_after']=budget_state(args.budget_file);save()
        print(json.dumps({k:v for k,v in item.items() if k!='inputs'},ensure_ascii=False),flush=True)
        if item.get('incomplete'):break


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--budget-file',default=str(ROOT/'private/lifecycle-budget-20261205.json'))
    asyncio.run(main(parser.parse_args()))
