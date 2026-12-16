import asyncio
from types import SimpleNamespace
import json
import pytest
from sqlalchemy import select
from beta.advisor_desk import act, Action, desk
from beta.catalog_execution import CatalogExecutor
from beta.catalog_runtime import reception
from beta.communication import invitation_block_reason
from beta.consultation import work_context
from beta.db import Job, Record, put, uid
from test_runtime_safety import store, setup


def start(db,sid):
    session=db.get(Record,sid)
    snapshot=db.get(Record,session.payload['release_id']).payload
    def guest(text):
        session.revision+=1
        event=put(db,'message',dict(role='user',content=text,revision=session.revision),owner=sid)
        db.flush()
        return dict(source_id=event.id,quote=text)
    def call(name,**args):
        return CatalogExecutor(db,session,snapshot,session.revision).execute(name,args,uid())
    return session,snapshot,guest,call


def test_contact_review_does_not_end_dialogue_or_copy_identifier(store):
    sid,jid=setup(store)
    with store() as db:
        session,snap,guest,call=start(db,sid)
        msg=guest('use my test contact SAMPLE-001')
        args=dict(field='contact_status',value='provided',**msg)
        first=call('update_communication',**args)
        assert first['desk_request']==call('update_communication',**args)['desk_request']
        assert invitation_block_reason(session.payload,snap['config'])=='contact_already_provided'
        receipt=call('present',kind='contact_receipt',display_language='en')
        assert 'SAMPLE-001' not in db.get(Record,receipt['message_id']).payload['content']
        assert call('present',kind='contact_receipt')['status']=='not_applicable'
        db.commit()
    with store() as db:
        session,_,guest,call=start(db,sid)
        view=desk(db,session)
        assert not view['human'] and not view['handoff_card']
        assert len(view['tasks'])==1 and 'SAMPLE-001' not in str(view['tasks'])
        guest('Can we still discuss hotels here?')
        assert call('present',kind='consultation',customer_message='Yes.')['turn_complete']


def test_desk_work_requires_actual_session_receipt_and_loses_progress_on_changed_trip(store):
    sid,_=setup(store)
    other=setup_other(store)
    with store() as db:
        s,snap,guest,call=start(db,sid)
        msg=guest('Please check the rate')
        args=dict(field='concerns',state='known',topic='price',request_review=True,**msg)
        work=call('update_trip',**args)['desk_request']
        key=work['task_id']
        assert work==call('update_trip',**args)['desk_request']
        assert not desk(db,s)['human']
        def render():
            r=call('present',kind='work_status',work_id=key,display_language='en')
            text=db.get(Record,r['message_id']).payload['content']
            assert ('being checked' in text)==(r['work_receipt']['stage']=='checking')
            return r['work_receipt']['stage']
        assert render()=='pending'
        assert start(db,other)[3]('present',kind='work_status',work_id=key)['status']=='not_applicable'
        for action,stage in [('claim','claimed'),('checking','checking')]:
            act(db,s,SimpleNamespace(id='agent'),Action(action=action,request_id=uid(),target=key,
                revision=s.revision,version=db.get(Record,key).revision))
            db.flush()
            assert render()==stage
        call('update_trip',field='party_size',state='known',value={'min':3},**guest('at least three'))
        assert render()=='needs_review'
        assert work_context(db,s)['unfinished_help'][0]['task_id']==key
        with pytest.raises(ValueError):
            call('present',kind='work_status',work_id=key,customer_message='It is confirmed')


def setup_other(store):
    with store() as db:
        original=db.scalar(select(Record).where(Record.kind=='session'))
        s=put(db,'session',dict(original.payload))
        db.commit()
        return s.id


def test_return_endpoint_bound_to_current_guest_clause(store):
    sid,_=setup(store)
    with store() as db:
        s,_,guest,call=start(db,sid)
        def note(clause,day,place):
            return call('update_trip',field='dates',state='known',topic='deadline',
                date_choices=dict(meaning='return',place=place,relation='not_after',
                                  alternatives=[dict(month=1,day=day)]),**clause)
        original=guest('13日回北京')
        assert note(original,13,'北京')['claim']['value']['place']=='北京'
        changed=note(guest('最晚14日回吧'),14,'北京')
        assert changed['missing'] and not changed['claim']['value']['place']
        assert not desk(db,s)['notes']['dates']['deadline']['value']['place']
        assert note(guest('back to Sydney on the 14th'),14,'Sydney')['claim']['value']['place']=='Sydney'
        with pytest.raises(ValueError,match='Older evidence'):
            note(original,13,'北京')


def test_terminal_transfer_requires_current_source_and_applicable_rule(store):
    sid,_=setup(store)
    with store() as db:
        s,snap,guest,call=start(db,sid)
        old=guest('Please transfer me')
        latest=guest('stay here')
        with pytest.raises(ValueError):
            call('handoff',reason='Review price')
        assert call('handoff',reason='Old',basis='customer_transfer',**old)['status']=='not_applicable'
        args=dict(reason='policy',basis='required_rule',rule_id='foo',**latest)
        assert call('handoff',**args)['status']=='not_applicable'
        rule=dict(id='foo',key='handoff_required',kind='method',status='approved',
            value='staff handling',scope=dict(service_modes=['platform']),
            evidence=[dict(source_id='rule',source_kind='business_document')])
        snap['rules']=[rule]
        assert call('handoff',**args)['status']=='not_applicable'
        assert not desk(db,s)['human']
        rule['scope']['service_modes']=['sales']
        assert call('handoff',**args)['status']=='success'
        card=db.get(Record,s.payload['handoff_card'])
        assert card.payload['evidence']['source_id']==latest['source_id']
        assert card.payload['evidence']['rule_id']=='foo'


@pytest.mark.parametrize('response',[None,dict(language='en',text='Anytime 😊')])
def test_end_only_this_turn_after_previous_reply_then_reopen(store,response):
    sid,jid=setup(store)
    with store() as db:
        from beta.catalog_release import compile_catalog_release
        s,snap,guest,call=start(db,sid)
        cfg={**snap['config'],'policy':{**snap['config']['policy'],'silence_evaluation_enabled':True}}
        db.get(Record,s.payload['release_id']).payload=compile_catalog_release(cfg,snap['catalog'],trial=True)
        previous=put(db,'message',dict(role='assistant',content='You’re welcome'),owner=sid)
        msg=guest('Thanks!')
        db.get(Job,jid).payload=dict(revision=s.revision,message_id=msg['source_id'])
        assert call('wait',reason='close',close_after_reply_id='different')['status']=='not_applicable'
        db.commit()
    class Model:
        def __init__(self,_):pass
        async def stream(self,*args):
            yield dict(type='tool',id='done',name='wait',
                arguments=json.dumps(dict(reason='mutual goodbye',close_after_reply_id=previous.id,acknowledgement=response)))
    asyncio.run(reception(store,jid,Model))
    with store() as db:
        result=db.get(Job,jid).result
        assert result['action']==('acknowledgement' if response else 'wait')
        assert db.scalar(select(Job).where(Job.kind=='followup',Job.owner==sid)) is None
        if response:
            message=db.get(Record,result['message_id']).payload
            assert message['content']==response['text']
            assert message['reaction_language']==response['language']
        s,_,guest,call=start(db,sid)
        assert not desk(db,s)['human']
        guest('Can I still ask a question?')
        assert call('present',kind='consultation',customer_message='Of course.')['turn_complete']


def test_handoff_uses_guest_revision_for_same_clock_tick(store):
    from beta.consultation import handoff_evidence
    from datetime import datetime,timezone
    sid,_=setup(store)
    with store() as db:
        session,snap,guest,_=start(db,sid)
        earlier=guest('I need a person')
        latest=guest('Keep talking here')
        for arg,new_id in [(earlier,'zzz'),(latest,'aaa')]:
            event=db.get(Record,arg['source_id'])
            event.created_at=datetime(2030,1,1,tzinfo=timezone.utc)
            event.id=arg['source_id']=new_id
        db.flush()
        def current(arg):
            return handoff_evidence(db,session,snap,dict(**arg,basis='customer_transfer',rule_id=''))
        assert not current(earlier)
        assert current(latest)['source_id']=='aaa'
        same=db.get(Record,'zzz')
        same.payload={k:v for k,v in same.payload.items() if k!='revision'}
        db.flush()
        assert not current(latest)


def test_deadline_cannot_inherit_a_place_from_an_earlier_event(store):
    sid,_=setup(store)
    with store() as db:
        session,snap,guest,call=start(db,sid)
        def save(phrase,place):
            return call('update_trip',field='dates',state='known',topic='transport',
                date_choices=dict(meaning='departure',place=place,relation='not_after',
                                  alternatives=[dict(year=2027,month=1,day=14)]),**guest(phrase))
        assert save('14日以前離開拉薩','拉薩')['claim']['value']['place']=='拉薩'
        result=save('改一下，最晚14號回吧','拉薩')
        assert result['missing']==['deadline_endpoint_in_latest_source']
        saved=db.get(Record,session.payload['trip_id']).payload['dates']['transport']
        assert saved['value']['place']=='' and saved['value']['meaning']=='unspecified'
        assert saved['value']['relation']=='not_after' and saved['value']['alternatives'][0]['day']==14
        assert saved['evidence'][0]['quote']=='改一下，最晚14號回吧'
        assert save('We must leave Sydney by Jan 14','Sydney')['claim']['value']['meaning']=='departure'
