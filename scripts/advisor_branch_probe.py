"""Local causal controls. Never pass a held-out answer into model context.

A node holds a contiguous 1.0 prefix only. A synthetic branch consumes actual
execution receipts and never plays a historical lead over a missing invitation.
No network provider, customer channel or acceptance score is involved.
"""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from types import SimpleNamespace

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from beta.advisor_context import conversation_focus, history_message
from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception, system_text
from beta.customer_events import receive_customer
from beta.db import Base, Record, Job, put, uid
from beta.domain import TripNeeds
from scripts.advisor_history_probe import history
from scripts.advisor_quality_cycle import read, require, write
from scripts.advisor_validation import HISTORY, release, runtime
from scripts.advisor_validation_ledger import WORK


def nodes(log):
    """Preserve adjacent customer bubbles as a single decision point."""
    prefix = []
    anchor = 0
    gaps = 0
    for pos, item in enumerate(log):
        role = 'user' if item['who']=='guest' else 'assistant'
        words = '\n'.join(x['text'] for x in item['items'] if x.get('text'))
        gaps += sum(bool(x.get('missing')) for x in item['items'])
        if words:
            prefix.append(SimpleNamespace(id=str(pos), payload={
                'role':role, 'content':words,
                'actor':'advisor' if item['who']=='advisor' else role}))
        if role != 'user':
            continue
        if item.get('anchor'):
            anchor = item['anchor']
        if pos+1 < len(log) and log[pos+1]['who']=='guest' and not log[pos+1].get('anchor'):
            continue
        require(words and anchor, 'A decision node needs a customer text and anchor')
        yield anchor, tuple(prefix), gaps


def historical_nodes(snap, cases):
    records = []
    for case in cases:
        cid = case['source_conversation_id']
        if cid not in HISTORY:
            continue
        log = history(case)['turns']
        marks = []
        for turn, prefix, missing in nodes(log):
            marks.append(turn)
            ctx = dict(conversation_focus=conversation_focus(prefix),
                       business_time=case['turn_times'][turn-1])
            from beta.reception_entry import entry_fields
            ctx.update(entry_fields(snap,case['mode'],case.get('simulation_market',''),case.get('simulation_entry_id','')))
            prompt = system_text(snap,case['mode'],ctx)
            frame = json.loads(prompt.split('Current conversation focus (original speech, not policy):\n')[1].splitlines()[0])
            require(frame['turn_task']['guest_event']==prefix[-1].id, 'Wrong latest guest')
            messages = [history_message(e) for e in prefix[-40:]]
            fingerprint = sha256(json.dumps([prompt,messages],sort_keys=True).encode()).hexdigest()
            records.append(dict(cid=cid,turn=turn,missing=missing,visible=len(messages),input_sha=fingerprint,
                                market=ctx.get('market',''),entry_id=ctx.get('entry_id','')))
        require(marks==list(range(1,len(case['turns'])+1)), 'Non-contiguous decision points')
    require(len(records)==55 and {r['cid'] for r in records}==set(HISTORY), 'Incomplete history')
    return records


def guest_branch(invited, preference):
    """Two different test customers may react differently to the same offer."""
    if not invited:
        return '我想先知道包團可以怎麼安排。', 'question'
    if preference == 'platform':
        return '就在這裡聊就好，先不用再主動傳訊息。', 'decline'
    if preference == 'share':
        return 'LINE: testguest1813', 'share'
    raise ValueError('Unknown simulation')


def tool(name,args):
    return {'type':'tool','id':uid(),'name':name,'arguments':json.dumps(args)}


async def exercise(snap, incoming, plan, continuation=None):
    """Run a local conversation, using explicitly scripted actions only."""
    engine=create_engine('sqlite://')
    Base.metadata.create_all(engine)
    sessions=sessionmaker(engine,expire_on_commit=False)
    transcript=[]
    try:
        with sessions() as db:
            rel=put(db,'release',snap)
            trip=put(db,'trip',TripNeeds(customer_id='local').model_dump(mode='json'))
            s=put(db,'session',{'release_id':rel.id,'trip_id':trip.id,'mode':'sales'})
            sid=s.id
            db.commit()
        clock=datetime(2026,12,2,8,tzinfo=timezone.utc)
        for i in range(2 if continuation else 1):
            with frozen_business_time(clock+timedelta(minutes=i)):
                with sessions() as db:
                    s=db.get(Record,sid)
                    guest=receive_customer(db,s,incoming,(clock+timedelta(minutes=i)).isoformat())
                    jid=uid()
                    db.add(Job(id=jid,owner=sid,kind='reception',status='running',dedup_key=jid,
                               payload={'revision':s.revision,'message_id':guest.id}))
                    db.commit()
                class Script:
                    def __init__(self,*args):
                        self.n=0

                    async def stream(self,system,messages,tools,*args,**kwargs):
                        self.n+=1
                        require(self.n<=3,'Unexpected tool loop')
                        for action in plan(self.n,guest.id,incoming,messages):
                            yield action

                await reception(sessions,jid,Script)
                with sessions() as db:
                    job=db.get(Job,jid)
                    require(job.status=='completed','Incomplete local control')
                    message=db.get(Record,job.result['message_id']).payload
                    invited=bool(db.scalar(select(Record).where(Record.kind=='contact_invitation',
                                                                  Record.owner==sid)))
                    transcript.append(dict(text=message['content'],invited=invited,
                                           receipt=message.get('source_receipt',{})))
                    if i==0 and continuation:
                        incoming,plan=continuation(invited)
        return transcript
    finally:
        engine.dispose()


def branch_test(preference, invite):
    def first(n,source,words,messages):
        payload={'customer_message':'我可以幫您整理兩種走法，方便和朋友討論。'}
        if invite:
            payload.update(invitation='line',display_language='zh',chinese_script='Hant')
        yield tool('consult_guest',payload)

    def respond(invited):
        msg,branch=guest_branch(invited,preference)
        def second(n,source,words,messages):
            if branch=='question':
                yield tool('consult_guest',{'customer_message':'有沒有特別想調整的地方呢？'})
                return
            if branch=='share':
                yield tool('update_communication',dict(field='contact_status',value='provided',
                                                        quote=words,source_id=source))
                yield tool('present',dict(kind='contact_receipt',display_language='zh',chinese_script='Hant'))
            else:
                yield tool('update_communication',dict(field='proactive_permission',value='declined',
                                                        quote=words,source_id=source))
                yield tool('consult_guest',{'customer_message':'好的，先不打擾您。'})
        return msg,second
    return first,respond


def fare_control(query, advice):
    def run(n,source,words,messages):
        if n==1:
            yield tool('quote',deepcopy(query))
            return
        result=json.loads(messages[-1]['content'])
        args={**result['gap_reply'],'display_language':'zh','chinese_script':'Hant'}
        if advice:
            args['related_advice']=advice
        yield tool('present',args)
    return run


async def run():
    snap,cases,_=release('integrated')
    old=read(WORK/'integrated/m3/candidate.json')
    require(snap['model_spec']==old['model_spec'] and snap['catalog']==old['catalog'],
            'Changed product or model')
    root=WORK/'integrated'/('n-'+runtime()[:10]+'-'+snap['digest'][:10])
    root.mkdir(exist_ok=True)
    write(root/'candidate.json',snap)
    print(root,flush=True)
    original=read(WORK/'integrated/j/D/1674-B-1.json')['dialogue'][0]
    query=next(tool['arguments'] for tool in original['tool_evidence'] if tool['name']=='quote')
    advice='先把北京抵達時間和火車出發時間對一下，再看當地五天可以怎麼安排。'
    old_action,=await exercise(snap,original['input'],fare_control(query,None))
    combined,=await exercise(snap,original['input'],fare_control(query,advice))
    require(old_action['text']==original['output'] and combined['text']==advice+'\n\n'+old_action['text'],
            'Review actual unpriced line or loss of the other topic')
    write(root/'fare-control.json',dict(source='J #1674 / quote arguments only',
          scripted=True,old_action=old_action,combined=combined))
    print('Verified fare control',flush=True)
    branches=[]
    package=next(c for c in cases if c['source_conversation_id']==1813)['turns'][1]
    for invite,preference in ((False,'share'),(True,'share'),(True,'platform')):
        turns=await exercise(snap,package,*branch_test(preference,invite))
        require(turns[0]['invited']==invite,'Incorrect receipt')
        guest,route=guest_branch(turns[0]['invited'],preference)
        require('testguest' not in turns[1]['text'],'Identifier repeated')
        branches.append(dict(route=route,guest=guest,scripted=True,turns=turns))
    write(root/'branches.json',branches)
    print('Verified scripted branches',flush=True)
    index=historical_nodes(snap,cases)
    write(root/'nodes.json',dict(nodes=index,paid_calls=0,runtime=runtime(),config=snap['digest']))
    print('Rebuilt',len(index),'text-only prefixes',flush=True)
    return root, snap, cases


def audit(root, snap, cases):
    from shutil import copyfile
    from pathlib import Path
    from scripts.advisor_quality_cycle import hashed
    from scripts.advisor_context_diff import sales_inputs
    from scripts.advisor_history_probe import probe
    from scripts.advisor_binding_review import review

    require(root.name=='n-'+runtime()[:10]+'-'+snap['digest'][:10], 'Runtime changed')
    manifest=dict(digest=snap['digest'],cases=cases,release_id='offline-'+snap['digest'][:12],
                  model_spec=snap['model_spec'],files={})
    for src in [*Path('beta').rglob('*.py'), Path('scripts/advisor_validation_revision.py'),
                Path('seed/advisor-service-decisions.json'), Path(__file__).relative_to(Path.cwd()),
                Path('scripts/advisor_turn_report.py')]:
        dest=root/'frozen-source'/src
        dest.parent.mkdir(exist_ok=True, parents=True)
        copyfile(src,dest)
        manifest['files'][str(src)]=hashed(dest)
    write(root/'manifest.json',manifest)
    write(root/'sales-inputs.json',sales_inputs(root))
    write(root/'prefixes.json',probe(root))
    write(root/'bindings.json',review(snap,examples=True))
    require(all(hashed(Path(k))==v for k,v in manifest['files'].items()), 'Source changed during audit')
    print('Offline checks complete')


if __name__=='__main__':
    import sys
    result=asyncio.run(run())
    if '--audit' in sys.argv:
        audit(*result)
