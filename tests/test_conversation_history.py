from datetime import datetime, timezone
import pytest
from sqlalchemy import select
from beta.db import Record, put
from beta.context import read_history, source_context
from test_catalog_execution import context, execute


def seed(context):
    factory,snapshot=context
    snapshot['config']['tools'].append('read_history')
    with factory() as db:
        # Same timestamps exercise deterministic pagination at event boundaries.
        for i in range(60):
            r=put(db,'message',{'role':'assistant' if i%2 else 'user','content':f'message {i}'},
                  owner='session',id=f'old-{i:02}')
            r.created_at=datetime(2020,1,1,tzinfo=timezone.utc)
        put(db,'message',{'role':'user','content':'other customer private'},owner='other',id='foreign')
        db.commit()
    return factory,snapshot


def test_page_back_beyond_runtime_window_without_promoting_assistant_facts(context):
    factory,_=seed(context)
    first=execute(context,'read_history',{'before_event_id':'old-40','limit':20},'page1')
    assert [m['content'] for m in first['messages']]==[f'message {i}' for i in range(20,40)]
    assert first['has_older'] and first['next_before_event_id']=='old-20'
    second=execute(context,'read_history',{'before_event_id':first['next_before_event_id'],'limit':20},'page2')
    assert [m['event_id'] for m in second['messages']]==[f'old-{i:02}' for i in range(20)]
    assert not second['has_older'] and second['next_before_event_id'] is None
    assert second['messages'][1]['role']=='assistant'
    with factory() as db:
        assert not source_context(db,'session',{'digest':'frozen'})['sources']
        assert len(list(db.scalars(select(Record).where(Record.kind=='message',Record.owner=='session'))))==61


def test_history_scope_permission_and_repeated_calls(context):
    factory,snapshot=seed(context)
    with pytest.raises(ValueError,match='this conversation'):
        execute(context,'read_history',{'before_event_id':'foreign'},'foreign-call')
    result=execute(context,'read_history',{'limit':2},'same')
    assert execute(context,'read_history',{'limit':2},'same')==result
    assert all(m['content']!='other customer private' for m in result['messages'])
    snapshot['config']['tools'].remove('read_history')
    assert execute(context,'read_history',{},'disabled')['reason']=='capability_disabled'


def test_retrieved_old_advisor_reply_retains_actor_and_original_event_time(context):
    factory,_=seed(context)
    with factory() as db:
        r=db.get(Record,'old-01')
        r.payload={**r.payload,'actor':'advisor','occurred_at':'2019-12-31T23:30:00+08:00'}
        db.commit()
    page=execute(context,'read_history',{'before_event_id':'old-04','limit':4},'advisor-history')
    message=next(m for m in page['messages'] if m['event_id']=='old-01')
    assert message['actor']=='advisor'
    assert message['occurred_at']=='2019-12-31T23:30:00+08:00'
    assert 'actor' not in next(m for m in page['messages'] if m['event_id']=='old-03')
