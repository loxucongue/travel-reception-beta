"""Recover once within the same outreach decision. No unreviewed drafts."""
import asyncio
import json

from beta.catalog_runtime import reception
from beta.db import Job, Record
from test_advisor_execution_receipts import env
from test_advisor_delivery import messages
from test_service_decisions import candidate


def test_outreach_after_lookup_recovers_with_explicit_wait(env):
    sessions, _ = env
    with sessions.begin() as db:
        db.get(Record, 'r').payload = candidate()
        job = db.get(Job, 'j')
        job.kind = 'followup'
        job.payload = {**job.payload, 'purpose': 'value_followup'}
    requests = []

    class Provider:
        def __init__(self, profile):
            pass

        async def stream(self, system, history, tools, *args, **kwargs):
            requests.append(len(history))
            if len(requests) == 1:
                yield dict(type='tool', name='read_catalog', id='d',
                           arguments=json.dumps(dict(ids=['route'])))
            elif len(requests) == 2:
                yield dict(type='text', text='An unreviewed sentence.')
            else:
                assert 'No action was taken' in str(history)
                assert 'An unreviewed sentence.' not in str(history)
                yield dict(type='tool', name='wait', id='rest',
                           arguments=json.dumps(dict(reason='No new value.')))

    asyncio.run(reception(sessions, 'j', Provider))
    with sessions() as db:
        assert db.get(Job, 'j').result['action'] == 'wait'
        assert not list(messages(db))
    assert len(requests) == 3
