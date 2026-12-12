import asyncio
import json
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from beta.db import Base, Record, Job, put
from beta.catalog import Catalog
from beta.catalog_release import default_configuration, compile_catalog_release
from beta.catalog_execution import CatalogExecutor
from beta.catalog_runtime import reception
from beta.domain import TripNeeds, TravelDateChoices
from beta.communication import invitation_context


@pytest.fixture
def env(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'receipts.db'))
    Base.metadata.create_all(engine)
    factory=sessionmaker(engine,expire_on_commit=False)
    snapshot=compile_catalog_release(default_configuration('c'),Catalog(),trial=True)
    with factory() as db:
        put(db,'release',snapshot,id='r')
        put(db,'trip',TripNeeds(customer_id='c').model_dump(mode='json'),id='t')
        s=put(db,'session',{'release_id':'r','trip_id':'t','mode':'sales'},id='s')
        put(db,'message',{'role':'user','content':'4月15至20日出发'},owner='s',id='u')
        db.add(Job(id='j',owner='s',kind='reply',status='running',payload={'revision':s.revision},dedup_key='j'))
        db.commit()
    return factory,snapshot


def test_date_window_is_not_a_duration_and_correction_keeps_precision(env):
    factory,snapshot=env
    with factory() as db:
        s=db.get(Record,'s');e=CatalogExecutor(db,s,snapshot,s.revision)
        result=e.execute('update_trip',{'field':'dates','topic':'origin_departure','state':'known','source_id':'u','quote':'4月15至20日出发',
            'date_choices':{'meaning':'departure','relation':'window','alternatives':[{'month':4,'day':15},{'month':4,'day':20}]}},'a')
        assert result['claim']['value']['meaning']=='departure'
        assert db.get(Record,'t').payload['duration']['state']=='unknown'
        put(db,'message',{'role':'user','content':'15日左右出发'},owner='s',id='v')
        db.flush()
        result=e.execute('update_trip',{'field':'dates','topic':'origin_departure','state':'undecided','source_id':'v','quote':'15日左右出发',
            'date_choices':{'meaning':'departure','relation':'approximate','alternatives':[{'month':4,'day':15}]}},'b')
        assert len(result['claim']['value']['alternatives'])==1
        assert result['claim']['value']['alternatives'][0]['year'] is None
        assert db.get(Record,'t').payload['duration']['state']=='unknown'
        db.commit()


@pytest.mark.parametrize('args',[
    {'relation':'approximate','alternatives':[{'month':4,'day':14},{'month':4,'day':17}]},
    {'relation':'window','alternatives':[{'month':4,'day':15}]},
    {'relation':'window','alternatives':[{'year':2027,'month':4,'day':20},{'year':2027,'month':4,'day':15}]},
])
def test_invalid_precision_is_recoverable_not_silently_normalized(args):
    with pytest.raises(ValueError):TravelDateChoices.model_validate(args)


def test_committed_invitation_survives_restart_and_does_not_change_customer_consent(env):
    factory,snapshot=env
    args={'kind':'contact_invitation','customer_message':'行程已整理好，需要的話方便留您常用的聯絡方式嗎？'}
    with factory() as db:
        s=db.get(Record,'s');e=CatalogExecutor(db,s,snapshot,s.revision,origin_job_id='j')
        first=e.execute('present',args,'invite')
        assert e.execute('present',args,'invite')==first
        assert 'communication' not in s.payload
        db.commit()
    with factory() as db:
        context=invitation_context(db,'s')
        assert len(context['recorded_contact_invitations'])==1
        assert context['recorded_contact_invitations'][0]['content']==args['customer_message']
        assert context['recorded_contact_invitations'][0]['delivery_confirmed'] is False
        assert invitation_context(db,'other')['recorded_contact_invitations']==[]
        assert len(list(db.scalars(select(Record).where(Record.kind=='message',Record.payload['role'].as_string()=='assistant'))))==1


@pytest.mark.parametrize('blocked',['mode','new_message','human','declined','contact_provided'])
def test_blocked_invitation_does_not_create_message_or_receipt(env,blocked):
    factory,snapshot=env
    with factory() as db:
        s=db.get(Record,'s');revision=s.revision
        if blocked=='mode':s.payload={**s.payload,'mode':'platform'}
        elif blocked=='new_message':s.revision+=1
        elif blocked=='human':s.payload={**s.payload,'handoff':True}
        else:
            key,value=('proactive_permission','declined') if blocked=='declined' else ('contact_status','provided')
            s.payload={**s.payload,'communication':{key:{'value':value,'state':'known','evidence':[{'source_id':'u','source_kind':'customer_event'}]}}}
        db.flush()
        result=CatalogExecutor(db,s,snapshot,revision,origin_job_id='j').execute('present',{
            'kind':'contact_invitation','customer_message':'May I have your contact details?'},'blocked')
        assert result['status']=='not_applicable'
        assert not list(db.scalars(select(Record).where(Record.kind=='contact_invitation')))
        assert not list(db.scalars(select(Record).where(Record.kind=='message',Record.payload['role'].as_string()=='assistant')))


def test_sourced_reply_with_invitation_ends_turn_and_preserves_contact_history(env):
    factory,_=env
    class Model:
        def __init__(self,_): self.round=0
        async def stream(self,system,messages,*args,**kwargs):
            self.round+=1
            if self.round==1:
                yield {'type':'tool','id':'dates','name':'calculate_dates',
                       'arguments':json.dumps({'start':'2027-04-15','end':'2027-04-20'})}
                return
            assert self.round==2
            reply=json.loads(messages[-1]['content'])['presentation_arguments']
            yield {'type':'tool','id':'answer','name':'present','arguments':json.dumps(
                {**reply,'invitation':'方便加 LINE 嗎？我可以把日期整理給您比較。'})}
    asyncio.run(reception(factory,'j',Model))
    with factory() as db:
        job=db.get(Job,'j')
        assert job.status=='completed' and job.result['action']=='contact_invitation'
        assert job.result['sent'] is False
        msg=db.get(Record,job.result['message_id'])
        assert msg.payload['source_receipt']['calendar_source_id']
        assert '6 天' in msg.payload['content'] and 'LINE' in msg.payload['content']
        invites=invitation_context(db,'s')['recorded_contact_invitations']
        assert [i['message_id'] for i in invites]==[msg.id]
        assert db.get(Record,'s').payload.get('communication') is None


def test_invitation_is_complete_reply_no_second_generation_and_available_next_turn(env):
    factory,snapshot=env
    text='可以先與家人討論；若方便，我把資料整理給您，您常用哪個聯絡方式呢？'
    class Model:
        def __init__(self,_):self.round=0
        async def stream(self,system,messages,*args,**kwargs):
            self.round+=1
            assert self.round==1
            yield {'type':'tool','id':'invite','name':'present','arguments':json.dumps({'kind':'contact_invitation','customer_message':text})}
    asyncio.run(reception(factory,'j',Model))
    with factory() as db:
        job=db.get(Job,'j')
        assert job.status=='completed' and job.result['action']=='contact_invitation'
        assert db.get(Record,job.result['message_id']).payload['content']==text
        s=db.get(Record,'s');s.revision+=1
        put(db,'message',{'role':'user','content':'住宿呢？'},owner='s')
        db.add(Job(id='next',owner='s',kind='reply',status='running',payload={'revision':s.revision},dedup_key='next'))
        db.commit()
    class Next:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args,**kwargs):
            assert text not in system and 'recorded_contact_invitations' in system
            assert any(m['role']=='assistant' and m['content']=='[Assistant reply] [Prior wording only · claims unverified] '+text for m in messages)
            yield {'type':'text','text':'我先幫您確認住宿安排。'}
    asyncio.run(reception(factory,'next',Next))
