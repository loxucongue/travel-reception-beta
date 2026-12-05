from datetime import timedelta
import pytest
from sqlalchemy import select
from beta.db import Job, Record, put, now
from beta.communication import followup_block_reason
from beta.catalog_execution import CatalogExecutor
from beta.execution_guard import current, Superseded
from test_catalog_execution import context, execute


def prepare(context, content):
    sessions, snapshot = context
    snapshot['config']['tools'].append('update_communication')
    snapshot['config']['modes']['platform']['proactive_contact'] = True
    with sessions() as db:
        put(db, 'message', {'role':'user', 'content':content}, owner='session', id='communication-source')
        db.commit()
    return {'source_id':'communication-source','quote':content}


def test_channel_refusal_cancels_only_invitation(context):
    source = prepare(context, 'Please stay here. I still want itinerary suggestions.')
    sessions, _ = context
    with sessions() as db:
        for purpose in ['contact_invitation','value_followup']:
            db.add(Job(id=purpose,kind='followup',owner='session',status='scheduled',dedup_key=purpose,
                       payload={'revision':1,'purpose':purpose}))
        db.commit()
    args = {**source, 'field':'channel_preference','value':'current_platform'}
    assert execute(context, 'update_communication', args)['status'] == 'success'
    with sessions() as db:
        assert db.get(Job,'contact_invitation').status == 'cancelled'
        assert db.get(Job,'value_followup').status == 'scheduled'
        assert followup_block_reason(db.get(Record,'session').payload,'value_followup') is None
    assert execute(context, 'schedule_followup', {'purpose':'contact_invitation','due_at':'2030-01-01T12:00:00+08:00'},'invite')['reason'] == 'customer_prefers_current_platform'
    # Replaying the exact call does not create a second state-change record.
    execute(context, 'update_communication', args)
    with sessions() as db:
        assert len(list(db.scalars(select(Record).where(Record.kind=='communication_change')))) == 1


@pytest.mark.parametrize('value, blocked', [('provided', True), ('customer_reports_added', True), ('unusable', False)])
def test_contact_status_does_not_invent_verified_connection(context, value, blocked):
    source=prepare(context, 'Here is my test contact information.')
    execute(context,'update_communication',{**source,'field':'contact_status','value':value})
    with context[0]() as db:
        payload=db.get(Record,'session').payload
        assert bool(followup_block_reason(payload,'contact_invitation')) == blocked
        assert payload['communication']['contact_status']['value'] == value


def test_provenance_and_newer_correction(context):
    source=prepare(context, 'Stay here.')
    args={**source,'field':'channel_preference','value':'current_platform'}
    with pytest.raises(ValueError,match='excerpt'):
        execute(context,'update_communication',{**args,'quote':'not in message'})
    with context[0]() as db:
        put(db,'message',{'role':'user','content':'old'},owner='other',id='other-source')
        put(db,'message',{'role':'assistant','content':'Stay here.'},owner='session',id='assistant-source')
        db.commit()
    for id in ['other-source','assistant-source']:
        with pytest.raises(ValueError,match='customer message'):
            execute(context,'update_communication',{**args,'source_id':id},'call-'+id)
    execute(context,'update_communication',args)
    with context[0]() as db:
        msg=put(db,'message',{'role':'user','content':'You can contact me elsewhere now.'},owner='session',id='newer')
        msg.created_at=now()+timedelta(seconds=1);db.commit()
    execute(context,'update_communication',{'field':'channel_preference','value':'alternate_channel','source_id':'newer','quote':'contact me elsewhere'},'call-newer')
    with pytest.raises(ValueError,match='Older evidence'):
        execute(context,'update_communication',args,'old-overwrite')


def test_inflight_followup_cannot_commit_after_declined_permission(context):
    source=prepare(context,'Do not follow up.')
    execute(context,'update_communication',{**source,'field':'proactive_permission','value':'declined'})
    with context[0]() as db:
        put(db,'release',context[1],id='release')
        session=db.get(Record,'session')
        db.add(Job(id='running',kind='followup',owner=session.id,status='running',dedup_key='running',
                   payload={'revision':session.revision,'purpose':'value_followup'}));db.commit()
        with pytest.raises(Superseded,match='customer_declined_proactive_contact'):current(db,'running')
