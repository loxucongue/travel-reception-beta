"""Visible adult examples remain intelligible after another customer message."""
import json

import pytest

from beta.business_clock import frozen_business_time
from beta.context import introduction_context, source_context
from beta.db import Record
from test_catalog_execution import context, execute
from test_sales_quote_options import E, QUERY, catalogue


@pytest.fixture
def priced_history(context):
    factory, snapshot = context
    snapshot['catalog'] = catalogue()
    snapshot['config']['tools'].append('quote')
    snapshot['config']['party_comparison'] = True
    with frozen_business_time('2027-02-16T10:00:00+08:00'):
        yield factory, snapshot


def comparison(ctx, counts=(2, 3), *, show=True):
    result = execute(ctx, 'quote', {**QUERY, 'compare_party_sizes':list(counts)}, 'price')
    assert result['party_comparison']['status'] in ('success', 'partial')
    if not show:
        return
    shown = execute(ctx, 'present', dict(kind='quote', ids=['route'], quote_source_id='price',
                                         display_language='zh'), 'display')
    assert shown['status'] == 'success'
    with ctx[0]() as db:
        db.get(Record,'session').revision += 1
        db.commit()
    return shown['presentation_id']


def history(db, ctx):
    return introduction_context(db, 'session', snapshot=ctx[1])


def test_equal_per_adult_is_explicit_and_cannot_authorize_fresh_quote(priced_history):
    factory, snapshot = priced_history
    comparison(priced_history)
    with factory() as db:
        shown = history(db, priced_history)['recent_quote_displays'][0]
        fares = shown['shown_adult_comparison']
        assert fares['same_unit_fare_for_priced_examples'] is True
        assert fares['currency'] == 'CNY' and fares['group_type'] == 'shared'
        assert fares['departure'] == QUERY['departure']
        assert fares['minimum_notice_days_for_this_rate_only'] == 45
        assert fares['rows'] == [
            {'adults':2, 'amount':'10780', 'difference_per_adult':'0'},
            {'adults':3, 'amount':'10780', 'difference_per_adult':'0'}]
        assert 'quote_source_id' not in shown
        assert not source_context(db, 'session', snapshot)['sources']
        assert db.get(Record, 'trip').payload['party_size']['state']=='unknown'
    assert execute(priced_history, 'present', dict(kind='quote', ids=['route'], quote_source_id='price',
                                                 display_language='zh'), 'repeat')['reason']=='quote_context_changed'


def test_different_fares_and_unknown_sizes_do_not_leak_supplier_or_other_prices(priced_history):
    comparison(priced_history, (2, 4, 6))
    with priced_history[0]() as db:
        row = history(db, priced_history)['recent_quote_displays'][0]
        data = row['shown_adult_comparison']
        assert data['same_unit_fare_for_priced_examples'] is False
        assert data['unpriced_sizes'] == [6]
        assert data['rows'][-1] == {'adults':4, 'amount':'10580', 'difference_per_adult':'-200'}
        encoded = json.dumps(data)
        for text in ('private raw text','source_id','evidence','acknowledged_prerequisites',
                     'supplier_id','5555','10380','2222','1111'):
            assert text not in encoded


def test_lookup_alone_is_not_a_display(priced_history):
    comparison(priced_history, show=False)
    with priced_history[0]() as db:
        assert 'recent_quote_displays' not in history(db, priced_history)


@pytest.mark.parametrize('change', ['mode', 'market', 'release', 'digest', 'permission', 'trip_dates',
                                    'party', 'product', 'source_owner', 'altered_card', 'unconfirmed',
                                    'changed_date', 'disabled', 'hidden_tool'])
def test_incompatible_history_has_no_numbers(priced_history, change):
    factory, snapshot = priced_history
    pid = comparison(priced_history)
    with factory() as db:
        session, trip, card = (db.get(Record, key) for key in ('session', 'trip', pid))
        if change in ('mode','market','release'):
            key = 'release_id' if change == 'release' else change
            session.payload = {**session.payload, key:'new'}
        elif change=='digest':
            snapshot['digest'] = 'different'
        elif change=='permission':
            snapshot['rules'] = [dict(id='denied', kind='permission', key='tool:quote', value=False,
                scope={'product_ids':['route'], 'service_modes':['platform']},
                status='approved', audience='internal', evidence=[E])]
        elif change in ('trip_dates', 'party'):
            trip.payload = {**trip.payload, 'dates' if change=='trip_dates' else 'party_size':{'value':'changed'}}
        elif change=='product':
            card.payload = {**card.payload, 'product_id':'other'}
        elif change=='source_owner':
            db.get(Record,'price').owner = 'other'
        elif change=='altered_card':
            card.payload = {**card.payload, 'quotation':{**card.payload['quotation'], 'secret':'untrusted'}}
        elif change=='unconfirmed':
            card.payload = {**card.payload, 'execution_state':'planned'}
        elif change=='disabled':
            snapshot['config']['party_comparison'] = False
        elif change=='hidden_tool':
            snapshot['config']['tools'].remove('quote')
        with frozen_business_time('2027-02-17T00:00:01+08:00' if change=='changed_date' else
                                  '2027-02-16T22:01:00+08:00'):
            assert 'shown_adult_comparison' not in history(db, priced_history)['recent_quote_displays'][0]
