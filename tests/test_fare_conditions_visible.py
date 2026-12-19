"""Price lead time must accompany amounts in the actual conversation."""
from copy import deepcopy

import pytest

from beta.business_clock import frozen_business_time
from beta.db import Record
from beta.source_reply import fare_text
from test_catalog_execution import context, execute
from test_sales_quote_options import catalogue, quote


def band(size, notice):
    return dict(unit='person', amount='12780', currency='CNY', group_type='shared',
                party_min=size, party_max=size, applies_when={'children': 0},
                eligible_departure_dates=[f'2027-03-{day:02d}' for day in range(1, 14)],
                eligibility={'minimum_notice_days':notice} if notice is not None else None,
                notice_calculation={'minimum_notice_days':notice} if notice is not None else None)


@pytest.mark.parametrize('en,hans,condition', [
    (False, False, '提前至少 45 天，臨近出發另核價'),
    (False, True, '提前至少 45 天，临近出发另核价'),
    (True, False, 'at least 45 days before departure'),
])
def test_common_notice_once_with_two_conditional_adult_rates(en, hans, condition):
    data = dict(conditional_offers=[band(2, 45),band(3, 45)],
                operating_conditions=[{'minimum_notice_days':30}])
    original = deepcopy(data)
    body = fare_text(data, en, hans)
    assert body.count(condition) == 1 and body.count('CNY 12780') == 2
    assert '30' not in body and data == original


@pytest.mark.parametrize('en,hans', [(False,False),(False,True),(True,False)])
def test_different_or_absent_notice_stays_on_the_corresponding_rate(en,hans):
    data = dict(conditional_offers=[band(2, 45),band(3, 21),band(4, None)])
    lines = [s for s in fare_text(data,en,hans).splitlines() if 'CNY' in s]
    assert len(lines) == 3
    assert '45 ' in lines[0] and '21 ' not in lines[0]
    assert '21 ' in lines[1] and '45 ' not in lines[1]
    assert '21 ' not in lines[2] and '45 ' not in lines[2]


def test_no_inference_from_departure_or_a_different_party():
    data = dict(conditional_offers=[band(2,0)],departure_check={'minimum_notice_days':30})
    assert '提前' not in fare_text(data,False)
    data.update(conditional_offers=[band(3,45)],party_context={'query_scope':'reference'})
    assert '45' not in fare_text(data,True) and '12780' not in fare_text(data,True)
    data.pop('party_context')
    data['conditional_offers'][0]['notice_calculation']['minimum_notice_days'] = 30
    assert '12780' not in fare_text(data,False)


def test_price_comparison_does_not_repeat_existing_notice():
    assert fare_text(quote(),True).count('45 days') == 1


def test_quote_and_committed_chat_share_lead_time(context):
    sessions,snapshot = context
    snapshot['catalog'] = catalogue()
    snapshot['config']['tools'].append('quote')
    with frozen_business_time('2027-02-16T12:00:00+08:00'):
        calc = execute(context,'quote',dict(product_id='route',group_type='shared',
                                           departure='2027-04-02'),'price')
        reply = execute(context,'present',dict(kind='reply',ids=['route'],display_language='en',
                                               quote_source_id='price'),'reply')
        with sessions() as db:
            card = db.get(Record,reply['presentation_id']).payload['quotation']
            msg = db.get(Record,reply['message_id']).payload
            assert card['conditional_offers']==calc['conditional_offers']
            assert card['conditional_offers'][0]['eligibility']['minimum_notice_days']==45
            assert msg['content'].count('45 days')==1 and '10780' in msg['content']
