"""A displayed tariff is not a timetable or a deadline to book."""
from copy import deepcopy
import json

from beta.presentation_context import adult_fare_comparison, model_tool_result
from test_sales_quote_options import QUERY, quote


def views(raw):
    original = deepcopy(raw)
    view = model_tool_result('quote', QUERY, raw)
    receipt = model_tool_result('present', dict(kind='quote', ids=['route']),
                                dict(kind='quote', status='success', quotation=raw))
    assert raw == original
    return view, receipt['displayed_fare_scope']


def test_budget_examples_use_same_basis_in_lookup_and_receipt():
    raw = quote(compare_party_sizes=[2, 3])
    view, receipt = views(raw)
    data = view['adult_fare_comparison']
    assert receipt['shown_adult_comparison'] == data
    assert data['same_unit_fare_for_priced_examples'] is True
    assert [r['difference_per_adult'] for r in data['rows']] == ['0', '0']
    assert data['departure'] == QUERY['departure']
    assert data['minimum_notice_days_for_this_rate_only'] == 45
    assert data['date_scope'] and data['cost_decision']
    assert 'private raw text' not in json.dumps(data)
    assert not {'customer_total', 'booking_deadline', 'confirmed_departures'} & data.keys()


def test_reference_rate_dates_stay_scoped_to_fare_and_known_adult_examples():
    raw = quote(departure='', departure_window=dict(start='2027-03-21', end='2027-04-09'))
    view, receipt = views(raw)
    data = receipt['shown_adult_comparison']
    assert data == view['adult_fare_comparison']
    assert data['dates_matching_rate_only'] == ['2027-04-02', '2027-04-09']
    assert data['rows'][1]['difference_per_adult'] == '-200'
    assert not data['same_unit_fare_for_priced_examples']
    assert data['unpriced_sizes'] == [6]
    assert not {'notice_calculation','cutoff_by_departure','eligible_departure_dates'} & data.keys()
    assert all('minimum_notice_days_for_this_rate_only' in b for b in receipt['separate_bands'])
    assert all('dates_matching_rate_only' in b for b in view['fare_options'])


def test_no_price_comparison_from_reference_no_rate_or_redisplay():
    raw = quote()
    assert not adult_fare_comparison(dict(raw, party_context={'query_scope':'reference'}))
    assert not adult_fare_comparison({'party_comparison':{'status':'insufficient_data'}})
    receipt = model_tool_result('present', dict(kind='quote', ids=['route']),
                                dict(kind='quote', status='success', quotation=raw, already_presented=True))
    assert 'displayed_fare_scope' not in receipt



def test_noncomparison_rate_still_attaches_the_notice_only_to_its_own_band():
    raw = quote(compare_party_sizes=[])
    view, receipt = views(raw)
    assert view['fare_scope']['date_scope'] == receipt['date_scope']
    assert 'shown_adult_comparison' not in receipt
    assert all(b['minimum_notice_days_for_this_rate_only']==45 for b in receipt['separate_bands'])
