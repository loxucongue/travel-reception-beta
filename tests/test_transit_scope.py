"""Only eligible facts may accompany an outward journey estimate."""
import pytest

from beta.catalog_release import compile_catalog_release
from beta.db import Record
from test_advisor_delivery import agent, messages
from test_advisor_execution_receipts import env
from test_guided_delivery import records
from test_service_decisions import candidate, menu


def calculate(executor, *, transit=True):
    parameters = {'transit_hours':40} if transit else {'end':'2027-01-14'}
    result = executor.execute('calculate_dates', dict(start='2027-01-05', **parameters), 'calc')
    return dict(kind='reply', calendar_source_id=result['calendar_record_id'], display_language='en')


@pytest.mark.parametrize('question', [False,True])
def test_unverified_touring_dates_not_permitted_as_calendar_preface(env, question):
    snap=candidate()
    snap=compile_catalog_release(dict(snap['config'],connection_review=True),snap['catalog'],trial=True)
    props=next(x['function']['parameters']['properties'] for x in menu(snap,{})
               if x['function']['name']=='present')
    assert 'calendar_source_id' in props['related_advice']['description']
    with env[0]() as db:
        e=agent(db,snap)
        p=calculate(e)
        if question:
            p['asked_for']=['return_endpoint']
        refused=e.execute('present',dict(p,related_advice='This definitely fits.'),'bad')
        assert refused['reason']=='calendar_fields_only' and refused['retryable']
        assert not refused['displayed'] and not refused['state_changed']
        assert not messages(db) and not records(db,'presentation') and not records(db,'deliverable')
        ok=e.execute('present',p,'good')
        assert ok['estimate_only'] and ok['turn_complete']
        assert e.execute('present',p,'good')==ok
        row,=messages(db)
        assert row.payload['source_receipt'].get('calendar_question')==('return_endpoint' if question else None)
        assert '2027-01-06' in row.payload['content'] and '2027-01-07' in row.payload['content']
        assert '2027-01-14' not in row.payload['content'] and 'This definitely fits.' not in row.payload['content']


def test_an_independent_product_answer_can_accompany_transit(env):
    with env[0]() as db:
        e=agent(db,candidate())
        p=dict(calculate(e),ids=['route'],reply_fields=['room_supplement'])
        ok=e.execute('present',p,'combined')
        assert ok['status']=='success',ok
        row,=messages(db)
        receipt=row.payload['source_receipt']
        assert receipt['estimate_only'] and receipt['calendar_source_id']=='calc'
        assert receipt['fields']['room_supplement']['amount_due'] is None
        assert receipt['product_id']=='route'
        assert '2027-01-07' in row.payload['content'] and 'single supplement' in row.payload['content']


@pytest.mark.parametrize('defect', ['foreign','stale','missing','day_count','question','preface'])
def test_mixed_answers_validate_both_sides_before_any_delivery(env,defect):
    with env[0]() as db:
        e=agent(db,candidate())
        p=dict(calculate(e,transit=defect!='day_count'),ids=['route'],reply_fields=['room_supplement'])
        if defect=='foreign':
            db.get(Record,'calc').owner='another'
        if defect=='stale':
            db.get(Record,'calc').payload={**db.get(Record,'calc').payload,'release_digest':'other'}
        if defect=='missing':
            p['ids']=['no-route']
        if defect=='question':
            p['asked_for']=['return_endpoint']
        if defect=='preface':
            p['related_advice']='A guess'
        result=e.execute('present',p,'bad')
        assert result['status']!='success',result
        assert not messages(db) and not records(db,'presentation') and not records(db,'deliverable')


def test_non_calendar_advice_for_separate_topic_remains_available(env):
    with env[0]() as db:
        e=agent(db,candidate())
        calculate(e)
        p=dict(kind='reply',ids=['route'],reply_fields=['room_supplement'],display_language='en',
               related_advice='Take your time.')
        ok=e.execute('present',p,'other-topic')
        assert ok['status']=='success' and ok['has_advisor_preface']
        assert messages(db)[0].payload['content'].startswith('Take your time.')
