import asyncio
import json
from datetime import timedelta
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from beta.db import Base, Record, Job, put
from beta.domain import TripNeeds
from beta.catalog_release import default_configuration, compile_catalog_release
from beta.catalog_execution import CatalogExecutor
from beta.catalog_runtime import reception
from beta.contact_offers import ContactOffer, complete_offer, offer_context


ARGS={'customer_message':'Here is the useful answer. Would sharing a contact help?',
      'invitation_quote':'Would sharing a contact help?','basis':'proactive',
      'customer_source_id':'','customer_quote':''}


@pytest.fixture
def setup(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'offers.db'))
    Base.metadata.create_all(engine);sessions=sessionmaker(engine,expire_on_commit=False)
    snapshot=compile_catalog_release(default_configuration('offers'),{},trial=True)
    with sessions() as db:
        put(db,'release',snapshot,id='r')
        put(db,'trip',TripNeeds(customer_id='c').model_dump(mode='json'),id='t')
        s=put(db,'session',{'release_id':'r','mode':'sales','trip_id':'t'},id='s')
        put(db,'message',{'role':'user','content':'Tell me about this trip'},id='u',owner='s')
        db.add(Job(id='j',kind='reception',owner='s',status='running',payload={'revision':s.revision},dedup_key='j'))
        db.commit()
    return sessions,snapshot


def action(db,snapshot,args=ARGS,call='call'):
    s=db.get(Record,'s')
    return CatalogExecutor(db,s,snapshot,s.revision,origin_job_id='j').execute('offer_contact',args,call)


def test_prepared_offer_is_not_completed_until_reply_commits_and_rollback_is_atomic(setup):
    sessions,snapshot=setup
    with sessions() as db:
        result=action(db,snapshot)
        assert result['status']=='success' and not offer_context(db,'s')['offers']
        reply=put(db,'message',{'role':'assistant','content':result['customer_message']},owner='s')
        complete_offer(db,db.get(Record,'s'),reply,result,db.get(Job,'j'))
        db.rollback()
    with sessions() as db:
        assert not offer_context(db,'s')['offers']
        assert not db.scalars(select(Record).where(Record.kind=='message',Record.payload['role'].as_string()=='assistant')).all()


@pytest.mark.parametrize('kind',['reception','evaluation_turn'])
def test_terminal_action_records_exact_reply_and_offer_once_without_second_model_call(setup,kind):
    sessions,_=setup
    with sessions() as db:
        db.get(Job,'j').kind=kind;db.commit()
    class Model:
        calls=0
        def __init__(self,_):pass
        async def stream(self,*args,**kwargs):
            Model.calls+=1
            yield {'type':'tool','id':'offer','name':'offer_contact','arguments':json.dumps(ARGS)}
    asyncio.run(reception(sessions,'j',Model))
    with sessions() as db:
        job=db.get(Job,'j');offer=offer_context(db,'s')['offers']
        assert job.status=='completed' and len(offer)==1 and Model.calls==1
        reply=db.get(Record,job.result['message_id'])
        assert reply.payload['content']==ARGS['customer_message']
        assert offer[0]['message_id']==reply.id
        assert offer[0]['invitation_quote']==ARGS['invitation_quote']


def seed_completed_offer(db):
    s=db.get(Record,'s');reply=put(db,'message',{'role':'assistant','content':ARGS['customer_message']},owner=s.id)
    row=complete_offer(db,s,reply,ARGS,db.get(Job,'j'));db.flush()
    return row


def test_old_offer_survives_history_window_and_blocks_duplicate_proactive_action(setup):
    sessions,snapshot=setup
    with sessions() as db:
        seed_completed_offer(db)
        for n in range(45):put(db,'message',{'role':'user','content':str(n)},owner='s')
        db.commit()
    with sessions() as db:
        result=action(db,snapshot)
        assert result['reason']=='invitation_already_recorded'
        assert len(offer_context(db,'s')['offers'])==1
        assert action(db,snapshot)==result


def test_customer_can_reopen_contact_with_new_owned_evidence(setup):
    sessions,snapshot=setup
    with sessions() as db:
        offer=seed_completed_offer(db)
        source=put(db,'message',{'role':'user','content':'Yes, I would like to connect now'},owner='s')
        source.created_at=offer.created_at+timedelta(seconds=1);db.flush()
        args={**ARGS,'basis':'customer_requested','customer_source_id':source.id,'customer_quote':'I would like to connect now'}
        assert action(db,snapshot,args)['status']=='success'
        assert len(offer_context(db,'s')['offers'])==1  # new action is only prepared


@pytest.mark.parametrize('source_kind',['old','foreign','assistant','mismatch'])
def test_reopen_cannot_reuse_old_or_wrong_source(setup,source_kind):
    sessions,snapshot=setup
    with sessions() as db:
        offer=seed_completed_offer(db)
        source=put(db,'message',{'role':'assistant' if source_kind=='assistant' else 'user','content':'Please connect'},
            owner='other' if source_kind=='foreign' else 's')
        source.created_at=offer.created_at+timedelta(seconds=-1 if source_kind=='old' else 1);db.flush()
        args={**ARGS,'basis':'customer_requested','customer_source_id':source.id,
              'customer_quote':'invented' if source_kind=='mismatch' else 'Please connect'}
        if source_kind=='old':assert action(db,snapshot,args)['reason']=='request_precedes_last_invitation'
        else:
            with pytest.raises(ValueError):action(db,snapshot,args)


def test_platform_proactive_disabled_but_customer_requested_contact_remains_possible(setup):
    sessions,snapshot=setup
    with sessions() as db:
        s=db.get(Record,'s');s.payload={**s.payload,'mode':'platform'};db.flush()
        assert action(db,snapshot)['reason']=='service_mode_disallows_proactive_contact'
        assert action(db,snapshot,{**ARGS,'basis':'customer_requested','customer_source_id':'u',
            'customer_quote':'Tell me about this trip'},'requested')['status']=='success'
        # The deliberately unrelated quotation demonstrates the boundary:
        # code validates ownership, not semantics. Model/quality review must
        # reject this interpretation; this is not proof of customer consent.


def test_completed_invitation_cancels_pending_invite_task_not_value_followup(setup):
    sessions,_=setup
    with sessions() as db:
        for id,purpose in [('invite','contact_invitation'),('value','value_followup')]:
            db.add(Job(id=id,kind='followup',owner='s',status='scheduled',dedup_key=id,payload={'purpose':purpose}))
        db.flush();seed_completed_offer(db)
        assert db.get(Job,'invite').status=='cancelled'
        assert db.get(Job,'value').status=='scheduled'


def test_invitation_quote_is_provenance_not_fixed_wording():
    args={**ARGS,'customer_message':'资料可以一起看。要換個方便的聯絡方式嗎？','invitation_quote':'要換個方便的聯絡方式嗎？'}
    assert ContactOffer.model_validate(args).customer_message==args['customer_message']
    with pytest.raises(ValueError):ContactOffer.model_validate({**args,'invitation_quote':'wrong'})


def test_generation_superseded_by_customer_has_no_offer_or_reply(setup):
    from beta.execution_guard import Superseded
    sessions,_=setup
    class Model:
        def __init__(self,_):pass
        async def stream(self,*args,**kwargs):
            with sessions() as db:
                db.get(Record,'s').revision+=1;db.commit()
            yield {'type':'tool','id':'offer','name':'offer_contact','arguments':json.dumps(ARGS)}
    with pytest.raises(Superseded):asyncio.run(reception(sessions,'j',Model))
    with sessions() as db:
        assert not offer_context(db,'s')['offers']
        assert not db.scalars(select(Record).where(Record.kind=='message',Record.payload['role'].as_string()=='assistant')).all()


def test_known_refusal_prevents_proactive_offer_but_new_explicit_event_can_reopen(setup):
    from beta.communication import CommunicationState
    from beta.domain import Claim, Evidence
    sessions,snapshot=setup
    with sessions() as db:
        s=db.get(Record,'s')
        state=CommunicationState(channel_preference=Claim(value='current_platform',state='known',
            evidence=[Evidence(source_id='u',source_kind='customer_event',quote='Tell me about this trip')]))
        s.payload={**s.payload,'communication':state.model_dump(mode='json')};db.flush()
        assert action(db,snapshot)['reason']=='customer_prefers_current_platform'
        old=db.get(Record,'u')
        source=put(db,'message',{'role':'user','content':'I changed my mind, let us connect'},owner='s')
        source.created_at=old.created_at+timedelta(seconds=1);db.flush()
        args={**ARGS,'basis':'customer_requested','customer_source_id':source.id,'customer_quote':'let us connect'}
        assert action(db,snapshot,args,'new')['status']=='success'
