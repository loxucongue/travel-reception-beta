"""Replay the five guest turns and in-between timer offline, in the real loop.

This is a causal check of tool results and the next provider input. The
tool choices come from a protected trace or an explicit developer control.
It calls no language model. An available action is not an observed outcome.
"""
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
from hashlib import sha256

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.communication import invitation_context
from beta.customer_events import receive_customer
from beta.db import Base, Job, Record, put, uid
from beta.domain import Customer, TripNeeds
from beta.evaluation_background import run_background
from beta.evaluation_checkpoint import collect_turn, save
from scripts.advisor_offline_check import fixture
from scripts.advisor_offline_wire import unpack
from scripts.advisor_quality_cycle import read, require, hashed, write
from beta.config import digest
from beta.advisor_delivery import contact_question
from scripts import advisor_offline_check as parent_probe
from scripts.advisor_trial_identity import INDEX
from scripts.advisor_validation import runtime, WORK


def inspect_request(system, tools):
    marker='Current conversation focus (original speech, not policy):\n'
    focus=json.loads(system.split(marker)[1].splitlines()[0]) if marker in system else {}
    proposal=focus.get('next_exchange') or {}
    guest=focus.get('current_guest',{})
    contact=guest.get('contact') or {}
    service=proposal.get('if_the_guest_is_taking_the_material_to_others',{})
    spec=next((t['function']['parameters']['properties'] for t in tools
               if t['function']['name']=='present'),{})
    return dict(tool_options=spec.get('invitation',{}).get('enum',[]),
                focus_options=sorted(focus.get('contact_choices',{})),
                proof=contact.get('invitation_on_record'),
                previous_to_check=len(contact.get('recent_endings_as_history',[])),
                price=proposal.get('price_card_shown'),product=proposal.get('product_id'),
                action=service.get('available_action'),example=bool(service.get('why')),
                alternative=bool(proposal.get('optional_example_only')),
                first_offer=proposal.get('first_offer_available'),
                system_length=len(system))


class Sequence:
    """Trace-backed provider, rebinding opaque IDs to the new local session."""
    def __init__(self, historical, branch, offer):
        self.offer=offer
        self.branch=branch
        self.events=iter(historical['dialogue'])
        self.conversions={}
        self.current_guest=None
        self.frames=[]

    def __call__(self, _profile):
        original=next(self.events)
        key=original.get('source_turn') or 'followup'
        require((key=='followup') == bool(original.get('background_task')), 'Unexpected turn type')
        rounds={}
        for tool in original['tool_evidence']:
            index=int(tool['record_id'].split(':')[-2])
            rounds.setdefault(index,[]).append(tool)
        frame={'step':key,'calls':[]}
        self.frames.append(frame)
        sequence=self

        class Replay:
            async def stream(self, system, messages, tools, *args, **kwargs):
                pos=len(frame['calls'])
                frame['calls'].append(inspect_request(system,tools))
                require(pos in rounds,'Unexpected extra action at '+str(key))
                for ordinal,old in enumerate(rounds[pos]):
                    name=old['name']
                    params=deepcopy(old['arguments'])
                    if 'source_id' in params:
                        params['source_id']=sequence.current_guest
                    if 'close_after_reply_id' in params:
                        params['close_after_reply_id']=sequence.conversions[params['close_after_reply_id']]
                    if 'quote_source_id' in params:
                        params['quote_source_id']=next(r['quote_record_id'] for r in unpack(messages)
                                                        if 'quote_record_id' in r)
                    if key==2 and name=='present':
                        # Preserve the full customer-facing offer character-for-character.
                        params['customer_message']+='\n'+params.pop('invitation')
                        require(params['customer_message']==original['output'],'Customer wording changed')
                    if key==5 and sequence.branch=='ask':
                        name='present'
                        params=dict(kind='consultation',ids=['au-cn-p11'],display_language='zh',
                                    chinese_script='Hant',invitation='line',
                                    customer_message=sequence.offer)
                    yield dict(type='tool',name=name,id=f'seq-{pos}-{ordinal}',
                               arguments=json.dumps(params,ensure_ascii=False))
        return Replay()

    def rebind(self,prior,actual):
        new=actual['tool_evidence']
        old=prior['tool_evidence']
        require(len(old)==len(new),'Tool sequence changed at '+str(prior.get('source_turn')))
        for a,b in zip(old,new):
            require(a['result'].get('status')==b['result'].get('status'),
                    'Execution outcome changed at '+str(prior.get('source_turn'))+' '+a['name']+' '+str(b['result'].get('reason',''))[:48])
            if a['result'].get('message_id'):
                self.conversions[a['result']['message_id']]=b['result']['message_id']


async def exercise(snapshot,branch,display):
    original=read(fixture(870))
    case=original['case']
    require(branch in ('wait','ask') and case['held_out'] is False and case['source_conversation_id']==870
            and 'simulation_market' not in case and snapshot['trial_only'],'Unexpected trial')
    line=snapshot['config']['delivery_choices']['channels']['line']
    question=contact_question(line,'zh_hant')
    require(display.endswith('\n'+question), 'Verified display must include its exact contact question')
    provider=Sequence(original,branch,display.removesuffix('\n'+question))
    engine=create_engine('sqlite://')
    Base.metadata.create_all(engine)
    sessions=sessionmaker(engine,expire_on_commit=False)
    results=[]
    record=original['dialogue']
    try:
        with sessions() as db:
            release=put(db,'release',snapshot)
            customer=put(db,'customer',Customer().model_dump(mode='json'),owner='evaluation:probe')
            trip=put(db,'trip',TripNeeds(customer_id=customer.id).model_dump(mode='json'))
            s=put(db,'session',{'release_id':release.id,'trip_id':trip.id,'mode':case['mode'],
                                'evaluation':'probe','case_id':case['id']},owner='evaluation:probe')
            parent=Job(kind='evaluation',status='running',dedup_key=uid(),owner=s.id,payload={'release_id':release.id})
            db.add(parent)
            db.flush()
            sid,parent_id,checkpoint=s.id,parent.id,uid()
            save(db,checkpoint,parent_id,session_id=sid,dialogue=[],pending=None)
            db.commit()
        for index,(text,clock) in enumerate(zip(case['turns'],case['turn_times'],strict=True),1):
            start=len(results)
            await run_background(sessions,parent_id,checkpoint,sid,clock,results,provider)
            for i in range(start,len(results)):
                require(record[i].get('background_task')==results[i].get('background_task') and
                        record[i]['business_time']==results[i]['business_time'],'Changed timer')
                provider.rebind(record[i],results[i])
            with frozen_business_time(clock):
                with sessions() as db:
                    s=db.get(Record,sid)
                    message=receive_customer(db,s,text,clock)
                    provider.current_guest=message.id
                    job=Job(kind='evaluation_turn',status='running',dedup_key=uid(),owner=sid,
                            payload={'revision':s.revision,'message_id':message.id})
                    db.add(job)
                    db.flush()
                    jid=job.id
                    db.commit()
                await reception(sessions,jid,provider)
                with sessions() as db:
                    job=db.get(Job,jid)
                    require(job.status=='completed','Trial job did not complete')
                    out=collect_turn(db,jid,sid,text)
                    provider.rebind(record[len(results)],out)
                    results.append(out)
                    invitations=invitation_context(db,sid)['recorded_contact_invitations']
                    provider.frames[-1]['invites']=len(invitations)
                    if index==5 and branch=='ask':
                        require(len(invitations)==1 and invitations[0]['request']['channel']=='LINE'
                            and invitations[0]['request']['question'] in out['output']
                            and not invitations[0]['delivery_confirmed'],'Mismatch in display and invitation evidence')
            require(provider.frames[-1]['step']==index,'Lost point in the original timeline')
        require([f['step'] for f in provider.frames]==[1,2,3,4,'followup',5],'Unexpected timeline')
        require(len(results)==len(record)==6,'Incomplete history')
        for index,(old,new) in enumerate(zip(record,results,strict=True)):
            require(new['job_status']=='completed' and not new.get('metrics',{}).get('sent'),'Incomplete control')
            if index<5 or branch=='wait':
                require(new['output']==old['output'],'Visible text changed '+str(index))
        cards=[op['result'] for turn in results for op in turn['tool_evidence']
               if op['name']=='present' and op['result']['status']=='success']
        introductions=[c for c in cards if c.get('package_id') and c.get('complete')]
        require(len(introductions)==1 and len(introductions[0]['items'])==10
                and sum(bool(i.get('material_id')) for i in introductions[0]['items'])==4,
                'The four images and six text parts were not delivered once')
        if branch=='ask':
            require(results[-1]['output']==display,'Displayed example differs from source')
        return provider.frames
    finally:
        engine.dispose()


def original_context():
    path=fixture(870).parent/'requests/870-B-1/020.json'
    raw=read(path)
    body=raw['body']
    require(raw['case']=='870-B-1' and raw['turn']==5 and
            sha256(json.dumps(body,ensure_ascii=False,sort_keys=True).encode()).hexdigest()==raw['body_sha256'],
            'Changed historical request')
    extracted=inspect_request(body['messages'][0]['content'],body['tools'])
    require(extracted['proof'] is True and extracted['first_offer'] is False
            and extracted['price'] and not extracted['action'],'Expected former contact state')
    return {'request':hashed(path),'view':extracted}


def validate(data,release,code,sale):
    require(data['release']==release and data['runtime']==code and
            data['source']==hashed(Path(__file__)) and data['sale_hash']==digest(sale) and
            data['fixture']==hashed(fixture(870)) and data['historical']==original_context() and
            data['developer_selected'] is True and data['provider_calls']==data['customer_sends']==0,
            'Unexpected exposure or identity')
    require(set(data['controls'])=={'wait','ask'},'A control branch is missing')
    for branch,frames in data['controls'].items():
        require([f['step'] for f in frames]==[1,2,3,4,'followup',5] and
                [len(f['calls']) for f in frames]==[7,2,3,3,4,1] and
                [f.get('invites') for f in frames]==[0,0,0,0,None,int(branch=='ask')],
                'Incomplete dialogue or invitation history')
        final=frames[-1]['calls'][0]
        require(final['proof'] is None and final['example'] and final['price'] and
                final['action']['kind']=='consultation' and final['product']=='au-cn-p11' and
                final['previous_to_check'] and 'line' in final['focus_options'] and
                'line' in final['tool_options'],'Confirmed case did not reach the provider')
    for a,b in zip(data['controls']['wait'],data['controls']['ask'],strict=True):
        require(a['calls']==b['calls'],'Different inputs to the two controls')


def evidence_path(directory):
    return directory/('sequence-'+hashed(Path(__file__))[:12]+'.json')


async def main():
    entry=next(x for x in read(INDEX)['trials'] if x['name']=='H4')
    directory=WORK/entry['folder']
    snapshot=read(directory/'candidate.json')
    code=runtime()
    require(code==entry['runtime_sha256'] and snapshot['digest']==entry['configuration_sha256'] and
            snapshot['digest']==digest({k:v for k,v in snapshot.items() if k!='digest'}),
            'Revalidate the runtime and its product data first')
    probe=read(directory/('probe-'+hashed(Path(parent_probe.__file__))[:12]+'.json'))
    require(probe['release']==snapshot['digest'] and probe['runtime']==code and
            probe['source_hashes']['870']==hashed(fixture(870)) and probe['developer_selected'] and
            probe['provider_calls']==probe['customer_sends']==0,'Expected matching offline fixture')
    sale=probe['sales']['offer']
    data={'historical':original_context(),'fixture':hashed(fixture(870)),
          'developer_selected':True,'provider_calls':0,'customer_sends':0,
          'release':snapshot['digest'],'runtime':code,'source':hashed(Path(__file__)),
          'sale_hash':digest(sale),'controls':{}}
    for branch in ('wait','ask'):
        data['controls'][branch]=await exercise(snapshot,branch,sale['display'])
    validate(data,snapshot['digest'],runtime(),sale)
    target=evidence_path(directory)
    if target.exists():
        require(read(target)==data,'New result differs from the previous run')
    else:
        write(target,data)
    print('Verified 2 controlled paths through 5 customer turns and a scheduled follow-up.',hashed(target))


if __name__=='__main__':
    os.environ['PAID_MODELS_ENABLED']='false'
    asyncio.run(main())
