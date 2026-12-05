import asyncio
import json
import pytest
from sqlalchemy import select
from beta.db import put,Record,Job,public
from beta.memory import summarize
from beta.communication_memory import AssistantHistory,validate_contact_quotes,history_context,extract_contact_history
from beta.catalog_release import default_configuration,compile_catalog_release
from beta.annotation_replay import annotated_case
from beta.evaluation_fixtures import install_fixture
from test_learning_memory import store


def setup(store):
    with store() as db:
        release=put(db,'release',compile_catalog_release(default_configuration('test'),{},trial=True))
        session=put(db,'session',{'release_id':release.id,'mode':'sales'})
        user=put(db,'message',{'role':'user','content':'Dates are undecided'},owner=session.id)
        offer=put(db,'message',{'role':'assistant','content':'The material is here. May I share the itinerary through your preferred contact channel?'},owner=session.id)
        job=Job(kind='summary',status='running',dedup_key='summary',owner=session.id,payload={'revision':session.revision})
        db.add(job);db.commit();return session.id,user.id,offer.id,job.id


def model(user,offer,*,interrupt=None):
    class Model:
        customer_calls=0
        assistant_calls=0
        def __init__(self,_):pass
        async def stream(self,system,messages,*_):
            data=json.loads(messages[0]['content'])
            if 'recent_events' in data:
                Model.customer_calls+=1
                assert all(e['role']=='user' for e in data['recent_events'])
                value={'summary':'Dates undecided','event_ids':[user]}
            else:
                Model.assistant_calls+=1
                assert all(e['role']=='assistant' for e in data['assistant_events'])
                if interrupt:interrupt()
                value={'contact_quotes':[{'message_id':offer,'quote':'May I share the itinerary through your preferred contact channel?'}]}
            yield {'type':'text','text':json.dumps(value)}
    return Model


def test_completed_memory_keeps_customer_and_assistant_sources_separate(store):
    sid,uid,aid,jid=setup(store)
    Model=model(uid,aid);asyncio.run(summarize(store,jid,Model))
    with store() as db:
        session=db.get(Record,sid)
        assert session.payload['summary']['event_ids']==[uid]
        history=history_context(db,session)
        assert history['contact_quotes'][0]['message_id']==aid
        assert 'not customer consent' in history['scope']
        assert 'communication' not in session.payload
        assert db.scalar(select(Record).where(Record.kind=='memory_checkpoint')).owner==sid
        assert db.get(Job,jid).status=='completed'
    assert Model.customer_calls==Model.assistant_calls==1


@pytest.mark.parametrize('change',['revision','release','cancel'])
def test_late_second_extraction_cannot_commit_after_new_event_or_release(store,change):
    sid,uid,aid,jid=setup(store)
    def interrupt():
        with store() as db:
            session=db.get(Record,sid)
            if change=='revision':session.revision+=1
            elif change=='release':session.payload={**session.payload,'release_id':'different-release'}
            else:db.get(Job,jid).status='cancelled'
            db.commit()
    asyncio.run(summarize(store,jid,model(uid,aid,interrupt=interrupt)))
    with store() as db:
        assert db.get(Job,jid).status=='cancelled'
        assert 'summary' not in db.get(Record,sid).payload
        assert 'assistant_contact_history' not in db.get(Record,sid).payload
        assert not db.scalar(select(Record.id).where(Record.kind=='memory_checkpoint'))


def test_resume_reuses_paid_customer_draft_but_not_a_partial_live_memory(store):
    sid,uid,aid,jid=setup(store)
    def fail():raise RuntimeError('background request failed')
    first=model(uid,aid,interrupt=fail)
    with pytest.raises(RuntimeError):asyncio.run(summarize(store,jid,first))
    with store() as db:
        assert 'summary' not in db.get(Record,sid).payload
        assert db.get(Job,jid).result['customer_summary_draft']['event_ids']==[uid]
    second=model(uid,aid);asyncio.run(summarize(store,jid,second))
    assert second.customer_calls==0 and second.assistant_calls==1


@pytest.mark.parametrize('bad',['customer','foreign','paraphrase','duplicate'])
def test_quote_validator_checks_actual_source_not_semantic_keywords(bad):
    events=[{'id':'u','role':'user','content':'send me info'},
        {'id':'a','role':'assistant','content':'Contact invitation in any language'}]
    quote={'message_id':'a','quote':'Contact invitation'}
    if bad=='customer':quote={'message_id':'u','quote':'send me info'}
    elif bad=='foreign':quote['message_id']='other-conversation'
    elif bad=='paraphrase':quote['quote']='similar but not verbatim'
    model=AssistantHistory(contact_quotes=[quote,quote] if bad=='duplicate' else [quote])
    with pytest.raises(ValueError):validate_contact_quotes(model,events)


def test_old_proven_quotation_survives_recent_source_window(store):
    events=[{'id':str(i),'role':'assistant','content':f'Original message {i}'} for i in range(80)]
    previous={'contact_quotes':[{'message_id':'0','quote':'Original message 0'}]}
    class Model:
        async def stream(self,system,messages,*args):
            data=json.loads(messages[0]['content'])
            assert len(data['assistant_events'])==61
            assert any(e['id']=='0' for e in data['assistant_events'])
            assert data['omitted_older_assistant_events']==19
            yield {'type':'text','text':json.dumps(previous)}
    result=asyncio.run(extract_contact_history(Model(),events,previous))
    assert result.contact_quotes[0].message_id=='0'


def test_runtime_context_rechecks_owner_role_quote_and_release(store):
    sid,uid,aid,jid=setup(store)
    asyncio.run(summarize(store,jid,model(uid,aid)))
    with store() as db:
        session=db.get(Record,sid);source=db.get(Record,aid)
        source.owner='another-session';db.flush()
        assert history_context(db,session)['contact_quotes']==[]
        source.owner=sid
        session.payload={**session.payload,'release_id':'new-release'}
        assert history_context(db,session) is None


def test_annotation_replay_preserves_only_checkpoint_before_decision(store):
    sid,uid,aid,jid=setup(store)
    asyncio.run(summarize(store,jid,model(uid,aid)))
    with store() as db:
        session=db.get(Record,sid);release=db.get(Record,session.payload['release_id'])
        customer=put(db,'message',{'role':'user','content':'Can we keep chatting here?'},owner=sid)
        target=put(db,'message',{'role':'assistant','content':'Of course'},owner=sid);db.flush()
        # Deterministic snapshot order, excluding a later invalid memory.
        cp=db.scalar(select(Record).where(Record.kind=='memory_checkpoint'))
        events=[public(db.get(Record,uid)),public(db.get(Record,aid)),public(cp),public(customer),public(target),
            {'id':'later','kind':'memory_checkpoint','data':{'assistant_contact_history':{'contact_quotes':[{'message_id':'foreign','quote':'bad'}]}}}]
        annotation={'snapshot':{'session':public(session),'release':public(release),'events':events},'message_id':target.id,'reason':'review','expected':'respect preference'}
        case=annotated_case(annotation)
        assert case['fixture']['replay_contact_quotes'][0]['history_index']==1
        replay=put(db,'session',{'release_id':release.id,'mode':'sales'})
        install_fixture(db,replay,case['fixture']);db.flush()
        restored=history_context(db,replay)['contact_quotes']
        assert restored[0]['message_id']!=aid
        assert restored[0]['quote']=='May I share the itinerary through your preferred contact channel?'
        assert case['replay_scope']['restored_contact_quotes']==1
