"""Checks for the optional advisor fare. No external models or customer data."""
import asyncio
import json
from copy import deepcopy

import pytest

from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.db import Job, Record, put
from beta.prepared_fares import fare_choice
from beta.quote_presentation import owned_calculation
from test_advisor_delivery import agent
from test_advisor_execution_receipts import env
from test_guided_delivery import records
from test_single_delivery import trial, wire
from test_sales_quote_options import catalogue, price, quote


@pytest.fixture
def session(env):
    with frozen_business_time('2026-12-19T10:00:00+08:00'), env[0].begin() as db:
        snap = trial()
        db.get(Record, 'r').payload = snap
        db.get(Job, 'j').kind = 'evaluation_turn'
        e = agent(db, snap)
        put(db, 'message', {'role': 'user', 'content': '3月可以 兩位或三位 我想包團 其中一位小孩'}, owner='s', id='c')
        yield e


def run(e, name, args, step, routes=('route',)):
    call_id = 'j:0:' + str(step)
    result = e.execute(name, args, call_id)
    assert result['status'] == 'success', result
    old = deepcopy(result)
    offer = fare_choice(e.db, e.session, e.snapshot, name, args, result,
                        {'method_entity_ids': list(routes)}, job_id='j', call_id=call_id)
    assert result == old
    return offer.get('fare_choice', {})


def update(e, field, quote, step, **changes):
    return run(e, 'update_trip', {'field': field, 'quote': quote, 'state': 'known',
                                  'source_id': 'c', **changes}, step)


def month(e, step=0, meaning='unspecified'):
    return update(e, 'dates', '3月可以', step, topic='month',
                  date_choices={'meaning': meaning, 'relation': 'approximate', 'alternatives': [{'month': 3}]})


def test_month_preparation_is_an_option_not_a_model_call_or_customer_display(session):
    e = session
    update(e, 'party_size', '兩位或三位', 0, value={'min': 2, 'max': 3})
    preview = month(e, 1)
    assert preview['status'] == 'priced'
    assert preview['query']['departure_window'] == {'start': '2027-03-01', 'end': '2027-03-31'}
    assert '10780' in preview['preview'] and '2027-03-26' in preview['preview']
    for unrelated in ('2027-04', '10580', '10980', '1111', '2222', 'private raw text'):
        assert unrelated not in str(preview)
    assert [r.payload['name'] for r in records(e.db, 'tool')] == ['update_trip', 'update_trip']
    assert len(records(e.db, 'prepared_quote')) == 1
    assert not records(e.db, 'presentation') and 'latest_priced_display' not in e.session.payload
    card = preview['use_if_relevant']
    source = owned_calculation(e.db, e.session, e.snapshot, card['quote_source_id'])
    assert source.payload['prepared_from'] == {'call_id': 'j:0:1', 'job_id': 'j'}
    assert source.payload['result']['customer_total_computed'] is False
    args = wire(e.snapshot, {**card, 'display_language': 'zh', 'chinese_script': 'Hant',
                             'verification': None,
                             'customer_message': '兩位和三位可以先看相同條件下的費用。'})
    assert e.execute('present', args, 'j:1:0')['status'] == 'success'
    assert len(records(e.db, 'presentation')) == 1
    assert records(e.db, 'presentation')[0].payload['quote_source_id'] == source.id
    assert e.execute('present', args, 'j:1:0')['status'] == 'success'
    assert len(records(e.db, 'presentation')) == 1


def test_old_release_unscoped_reads_ambiguous_routes_and_timer_do_not_prepare(session):
    e = session
    assert not run(e, 'read_catalog', {'ids': ['route']}, 0)
    march = {'start': '2027-03-01', 'end': '2027-03-31'}
    assert not run(e, 'read_catalog', {'ids': ['route', 'other'], 'departure_window': march}, 1)
    assert not run(e, 'update_trip', {'field': 'dates', 'state': 'known', 'source_id': 'c',
        'topic': 'month', 'quote': '3月可以', 'date_choices': {'meaning': 'departure',
        'relation': 'approximate', 'alternatives': [{'month': 3}]}}, 2, ('route', 'other'))
    assert not run(e, 'read_catalog', {'ids': ['route'], 'departure_window':
        {'start': '2027-04-01', 'end': '2027-04-30'}}, 3)
    e.snapshot = trial(False)
    assert not run(e, 'read_catalog', {'ids': ['route'], 'departure_window': march}, 4)
    e.snapshot = trial()
    e.db.get(Job, 'j').kind = 'followup'
    assert not run(e, 'read_catalog', {'ids': ['route'], 'departure_window': march}, 5)
    assert not records(e.db, 'prepared_quote')


@pytest.mark.parametrize('meaning', ['arrival', 'return', 'holiday'])
def test_transit_or_holiday_is_not_a_tour_start(session, meaning):
    assert not month(session, meaning=meaning)
    assert not records(session.db, 'prepared_quote')


def test_read_with_valid_period_preserves_the_context_and_retries_are_idempotent(session):
    e = session
    e.db.get(Job, 'j').kind = 'reception'
    month(e, meaning='departure')
    args = {'ids': ['route'], 'departure_window': {'start': '2027-03-01', 'end': '2027-03-31'}}
    prepared = run(e, 'read_catalog', args, 1)
    assert prepared['status'] == 'priced'
    before = len(records(e.db, 'prepared_quote'))
    assert run(e, 'read_catalog', args, 1) == prepared
    assert len(records(e.db, 'prepared_quote')) == before
    assert not records(e.db, 'presentation')


def test_private_group_changes_invalidate_shared_source(session):
    e = session
    update(e, 'party_size', '兩位或三位', 0, value={'min': 2, 'max': 3})
    price = month(e, 1)
    gap = update(e, 'service_mode', '想包團', 2, value='private')
    assert gap['status'] == 'unpriced' and '10780' not in str(gap)
    assert 'use_if_relevant' not in gap
    attempt = e.execute('present', {'kind': 'quote', 'display_language': 'zh', **price['use_if_relevant']}, 'stale')
    assert attempt['reason'] == 'quote_context_changed'
    assert not records(e.db, 'presentation')


@pytest.mark.parametrize('kind',['known','inferred'])
def test_configured_public_caption_is_not_guest_count_evidence(session,kind):
    e=session
    label='GARDENS • 4–6 guests'
    e.snapshot['config']['entry_points']={'ad':dict(mode=e.session.payload['mode'],market='',
        products=['route'],labels=[label])}
    put(e.db,'message',dict(role='user',content=label.lower()+'\nTwo of us'),owner='s',id='question')
    request=dict(field='party_size',state=kind,source_id='question',quote='4–6 guests',value={'min':4,'max':6})
    declined=e.execute('update_trip',request,'bad-count')
    assert declined['reason']=='party_evidence_is_entry_label' and not records(e.db,'need_change')
    ok=e.execute('update_trip',dict(request,state='known',quote='Two of us',value=2),'stated')
    assert ok['claim']['value']==2


def test_current_trip_price_follows_confirmed_service_mode(session):
    e=session
    update(e,'service_mode','想包團',0,value='private')
    query={'product_id':'route','party_size':2}
    update(e,'party_size','兩位',1,value=2)
    gap=e.execute('quote',query,'automatic')
    assert gap['effective_query']['group_type']=='private'
    assert gap['quote_kind']=='unpriced'
    query['group_type']='shared'
    assert e.execute('quote',query,'mismatch')['reason']=='quote_group_not_bound_to_customer'
    query['query_scope']='reference'
    reference=e.execute('quote',query,'separate')
    assert reference['effective_query']['group_type']=='shared'
    assert not reference['party_context']['customer_pricing']


def test_incomplete_child_fares_are_not_an_adult_rate(session):
    e = session
    first = month(e)
    gap = update(e, 'composition', '其中一位小孩', 1, party_composition={'children': 1})
    assert gap['status'] == 'unpriced' and 'child_price' in gap['missing']
    assert '10780' not in str(gap)
    attempt = e.execute('present', {'kind': 'quote', 'display_language': 'en', **first['use_if_relevant']}, 'stale')
    assert attempt['reason'] == 'quote_context_changed'
    assert not records(e.db, 'presentation')


@pytest.mark.parametrize('kind', ['reception', 'evaluation_turn'])
def test_actual_loop_shows_preparation_only_to_the_agent_until_chosen(env, kind):
    factory, _ = env
    with factory.begin() as db:
        db.get(Record, 'r').payload = trial()
        put(db, 'message', {'role': 'user', 'content': '3月可以'}, owner='s', id='month')
        put(db, 'message', {'role': 'user', 'content': '可以從上海過去嗎'}, owner='s', id='connection')
        job = db.get(Job, 'j')
        job.kind = kind
        job.payload = {**job.payload, 'message_id': 'connection'}

    class ScriptedActions:
        def __init__(self, _):
            self.count = 0

        async def stream(self, system, messages, *args, **kwargs):
            self.count += 1
            if self.count == 1:
                yield {'type': 'tool', 'id': 'scope', 'name': 'read_catalog', 'arguments': json.dumps({
                    'ids': ['route'], 'departure_window': {'start': '2027-03-01', 'end': '2027-03-31'}})}
                return
            view = json.loads(messages[-1]['content'])['current_consultation']['fare_choice']
            if self.count == 2:
                assert view['status'] == 'period_not_bound' and 'use_if_relevant' not in view
                yield {'type': 'tool', 'id': 'month', 'name': 'update_trip', 'arguments': json.dumps({
                    'field': 'dates', 'topic': 'month', 'state': 'known', 'source_id': 'month',
                    'quote': '3月可以', 'date_choices': {'meaning': 'unspecified', 'relation': 'approximate',
                                                       'alternatives': [{'month': 3}]}})}
                return
            assert self.count == 3 and view['status'] == 'priced'
            with factory() as db:
                assert not records(db, 'presentation')
                first = records(db, 'prepared_quote')[0]
                assert not owned_calculation(db, db.get(Record, 's'), db.get(Record, 'r').payload, first.id)
            yield {'type': 'tool', 'id': 'choose', 'name': 'consult_guest', 'arguments': json.dumps({
                'display_language': 'zh', 'chinese_script': 'Hant', **view['use_if_relevant'],
                'verification': None,
                'customer_message': '從上海過去的交通班次還要確認喔。'})}

    with frozen_business_time('2026-12-19T10:00:00+08:00'):
        asyncio.run(reception(factory, 'j', ScriptedActions))
    with factory() as db:
        assert db.get(Job, 'j').status == 'completed'
        assert [r.payload['name'] for r in records(db, 'tool')] == ['read_catalog', 'update_trip', 'present']
        assert len(records(db, 'presentation')) == 1
        card = records(db, 'presentation')[0]
        assert card.payload['query']['departure_window']['end'] == '2027-03-31'
        assert card.payload['quote_source_id'] == 'j:1:0:fare'


def test_incomplete_tariff_type_does_not_fail_sibling_public_rates():
    graph = catalogue(extra=[price('unspecified', 1000, 1, 3, group='unknown')])
    data = quote(graph, group_type=None, compare_party_sizes=[])
    ids = {row['offer_id'] for row in data['conditional_offers']}
    assert 'base' in ids and 'unspecified' not in ids
