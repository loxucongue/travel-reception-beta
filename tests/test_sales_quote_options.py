"""Same-product sales comparisons. No live catalogue, model or network access."""
from datetime import date
import json

import pytest

from beta.business_clock import frozen_business_time
from beta.catalog import Catalog, CatalogPrice, Entity
from beta.catalog_actions import Quote, read_call, schemas
from beta.db import Record
from beta.source_reply import fare_text
from test_catalog_execution import context, execute


E = {'source_id': 'sheet', 'source_kind': 'business_document', 'pointer': 'S1'}
DAY = date(2027, 2, 16)
QUERY = dict(product_id='route', departure='2027-04-02', group_type='shared',
             compare_party_sizes=[2, 4, 6])


def price(key, amount, lo, hi, *, group='shared', product='route', notice=45, **changes):
    fields = dict(id=key, product_id=product, supplier_id='vendor', audience='customer',
                  kind='retail', currency='CNY', unit='person', amount=amount,
                  valid_from='2027-03-20', valid_until='2027-04-10', party_min=lo, party_max=hi,
                  group_type=group, status='approved', evidence=[{**E, 'quote': 'private raw text'}],
                  eligibility={'weekdays': [4], 'minimum_notice_days': notice,
                               'evidence': [E], 'status': 'approved'})
    return CatalogPrice(**{**fields, **changes})


def catalogue(*, changes=None, extra=()):
    fares = [price('base', 10780, 1, 3),
             price('friends', 10580, 4, 5, calculation={
                 'base_amount': 10780, 'status': 'approved', 'evidence': [E],
                 'adjustments': [{'label': 'already included', 'amount': -200}]}, **(changes or {})),
             price('private4', 10980, 4, 4, group='private'),
             price('private6', 10380, 6, 6, group='private'),
             price('elsewhere', 5555, 6, 6, product='other'),
             price('internal', 1111, 6, 6, audience='internal'),
             price('unreviewed', 2222, 6, 6, status='imported'), *extra]
    routes = [Entity(id=key, kind='route', names={'en': key}, supplier_id='vendor',
                     source_version='sheet-v2', status='approved', evidence=[E],
                     offer_ids=[p.id for p in fares if p.product_id == key],
                     facts=[dict(id=key+'-guide', key='fare_guide_language', value='Mandarin',
                                 status='approved', audience='customer', evidence=[E])])
              for key in ('route', 'other')]
    return Catalog(entities=routes, prices=fares).model_dump(mode='json')


def quote(graph=None, today=DAY, **changes):
    snapshot = {'catalog': graph or catalogue(), 'config': {'tools': ['quote'], 'party_comparison': True}}
    return read_call(snapshot, 'quote', {**QUERY, **changes}, today=today, mode='sales')


def test_compare_adult_unit_fares_without_changing_unknown_inputs_or_discounting_twice():
    result = quote()
    assert result['customer_total_computed'] is False
    assert set(result['unresolved_customer_inputs']) == {'party_size', 'children'}
    comparison = result['party_comparison']
    assert comparison['status'] == 'partial' and comparison['unpriced_sizes'] == [6]
    assert comparison['baseline_adults'] == 2
    assert [(r['adults'], r['amount'], r['difference_per_adult']) for r in comparison['rows']] == [
        (2, '10780', '0'), (4, '10580', '-200')]
    assert comparison['rows'][1]['calculation']['adjustments'][0]['amount'] == '-200'
    assert comparison['rows'][1]['evidence'][0]['pointer'] == 'S1'
    assert comparison['notice_calculation']['cutoff_by_departure'] == {'2027-04-02': '2027-02-16'}
    assert not comparison['availability_confirmed']
    for token in ('private raw text', '10380', '10980', '1111', '5555', '2222', "'total':"):
        assert token not in str(result)
    assert '比 2 位每人少 200' in fare_text(result, False)
    assert '中文导游拼团' in fare_text(result, False, True)
    english = fare_text(result, True)
    assert 'Mandarin' in english and '200 less' in english and 'For 6 people' in english


def test_private_rates_do_not_use_shared_fare_for_five():
    result = quote(group_type='private', compare_party_sizes=[6, 4, 5])
    comparison = result['party_comparison']
    assert comparison['unpriced_sizes'] == [5]
    assert [r['offer_id'] for r in comparison['rows']] == ['private4', 'private6']
    assert comparison['rows'][-1]['difference_per_adult'] == '-600'
    assert '10580' not in str(result)


@pytest.mark.parametrize('changes', [
    {'group_type': None}, {'children': 1}, {'query_scope': 'reference'}, {'party_size': 3},
    {'departure': '2027-04-03'}, {'departure': '2027-04-16'}])
def test_no_comparison_outside_eligible_scope(changes):
    comparison = quote(**changes)['party_comparison']
    assert comparison['status'] == 'insufficient_data' and 'rows' not in comparison


def test_notice_limit_changes_date_results_without_changing_market_or_claiming_no_departure():
    result = quote(today=date(2027, 2, 17))
    assert result['quote_kind'] == 'unpriced'
    assert result['party_comparison']['status'] == 'insufficient_data'
    assert not result['availability']['confirmed_departures']
    result = quote(departure='', departure_window={'start': '2027-04-01', 'end': '2027-04-10'},
                   today=date(2027, 2, 17))
    assert result['party_comparison']['eligible_departure_dates'] == ['2027-04-09']
    assert '2027-04-02' not in fare_text(result, True)


@pytest.mark.parametrize('changes', [
    {'currency': 'USD'}, {'notice': 30}, {'valid_until': '2027-04-09'}, {'unit': 'group'}])
def test_no_subtraction_across_incompatible_conditions(changes):
    result = quote(catalogue(changes=changes))
    assert result['party_comparison']['status'] == 'insufficient_data'
    assert 'difference_per_adult' not in str(result)


def test_no_silent_choice_of_conflicting_fares_or_waiver_of_prerequisite():
    overlap = catalogue(extra=[price('alternative', 9900, 4, 4)])
    assert 'ambiguous' in quote(overlap)['party_comparison']['reason']
    protected = catalogue(changes={'prerequisites': [dict(id='verify', status='approved',
        description='Customer must acknowledge', evidence=[E])]})
    result = quote(protected)
    assert result['customer_prerequisites'] and '10580' not in str(result)
    assert 'rows' not in result['party_comparison']


@pytest.mark.parametrize('sizes', [[2], [2, 2], [True, 2], [2, '4'], list(range(1, 8))])
def test_invalid_comparison_rejected(sizes):
    with pytest.raises(ValueError):
        Quote.model_validate({**QUERY, 'compare_party_sizes': sizes})


def test_quote_remains_unchanged_without_comparison():
    normal = quote(compare_party_sizes=[])
    assert 'party_comparison' not in normal
    assert 'compare_party_sizes' not in Quote(product_id='route').model_dump()


def test_mode_denial_covers_every_party_example():
    snapshot = {'catalog': catalogue(), 'config': {'tools': ['quote'], 'party_comparison': True}, 'rules': [
        dict(id='permission', kind='permission', key='tool:quote', value=False,
             scope={'product_ids': ['route'], 'service_modes': ['platform']},
             status='approved', audience='internal', evidence=[E])]}
    assert read_call(snapshot, 'quote', QUERY, today=DAY, mode='platform') == {
        'status': 'not_applicable', 'reason': 'tool_permission_denied'}
    assert read_call(snapshot, 'quote', QUERY, today=DAY, mode='sales')['party_comparison']['rows']


def test_recorded_count_is_used_once_and_extra_adults_remain_hypothetical(context):
    factory, snapshot = context
    snapshot['catalog'] = catalogue()
    snapshot['config']['tools'].append('quote')
    snapshot['config']['party_comparison'] = True
    with frozen_business_time('2027-02-16T12:00:00+08:00'):
        execute(context, 'update_trip', dict(field='party_size', value=3, state='known',
            source_id='message', quote='We are 3 adults.'), 'size')
        result = execute(context, 'quote', {**QUERY, 'compare_party_sizes': [3, 4]}, 'compare')
        assert result['effective_query']['party_size'] == 3
        assert result['effective_query']['children'] is None and not result['customer_total_computed']
        assert [r['adults'] for r in result['party_comparison']['rows']] == [3, 4]
        assert len(result['conditional_offers']) == 1
        with factory() as db:
            assert db.get(Record, 'trip').payload['party_size']['value'] == 3
        assert execute(context, 'quote', QUERY, 'missing')['party_comparison']['reason'] == 'include_recorded_party_size'


@pytest.mark.parametrize('changed', [None, 'market', 'mode'])
def test_only_current_owned_quote_renders_once_without_altering_trip(context, changed):
    factory, snapshot = context
    snapshot['catalog'] = catalogue()
    snapshot['config']['tools'].append('quote')
    snapshot['config']['party_comparison'] = True
    snapshot['config']['modes']['sales'] = {'proactive_contact': True}
    with frozen_business_time('2027-02-16T12:00:00+08:00'):
        result = execute(context, 'quote', QUERY, 'price')
        args = dict(kind='reply', ids=['route'], quote_source_id='price', display_language='zh')
        if changed:
            with factory() as db:
                session = db.get(Record, 'session')
                session.payload = {**session.payload, changed: 'sales' if changed == 'mode' else 'tw'}
                db.commit()
            assert execute(context, 'present', args, 'out')['reason'] == 'quote_context_changed'
            return
        displayed = execute(context, 'present', args, 'out')
        assert displayed['turn_complete'] and not displayed['delivery_confirmed']
        assert execute(context, 'present', args, 'again')['already_presented']
        with factory() as db:
            assert db.get(Record, 'trip').payload['party_size']['state'] == 'unknown'
            assert db.get(Record, displayed['message_id']).payload['content'] == fare_text(result, False)
            card = db.get(Record, displayed['presentation_id']).payload
            assert card['quotation']['party_comparison'] == result['party_comparison']
            assert card['query']['party_comparison_scope']['priced_adult_examples'] == [2, 4]
        other = execute(context, 'quote', {**QUERY, 'compare_party_sizes': [6, 4, 2]}, 'reordered')
        assert other['effective_query']['compare_party_sizes'] == [2, 4, 6]
        duplicate = execute(context, 'present', {**args, 'quote_source_id': 'reordered'}, 'repeat')
        assert duplicate['already_presented'] and duplicate['presentation_id'] == displayed['presentation_id']


def test_quote_schema_and_model_history_keep_the_distinct_scenarios(context):
    from beta.advisor_wire import TurnEvidence
    from beta.evidence_projection import compact_tool_history
    from beta.presentation_context import model_tool_result

    spec, = schemas(['quote'], connection_review=True, consultation_closing=True)
    props = spec['function']['parameters']['properties']
    assert props['compare_party_sizes']['items']['type'] == 'integer'
    _, snapshot = context
    snapshot['catalog'] = catalogue()
    snapshot['config']['tools'].append('quote')
    snapshot['config']['party_comparison'] = True
    with frozen_business_time('2027-02-16T12:00:00+08:00'):
        result = execute(context, 'quote', QUERY, 'price')
    view = model_tool_result('quote', QUERY, result, snapshot=snapshot, mode='platform')
    assert view['presentation_arguments']['quote_source_id'] == 'price'
    assert '10580' in view['automatic_text_preview']['en']
    projected = TurnEvidence().project('quote', view, QUERY)
    compressed = compact_tool_history([{'role': 'tool', 'content': json.dumps(projected)}])
    wire = compressed[0]['content']
    for item in ('party_comparison', 'difference_per_adult', '-200', 'unpriced_sizes',
                 'customer_total_computed', 'unknown_counts', '10580', 'price'):
        assert item in wire
    assert 'private raw text' not in wire and '10380' not in wire


def test_comparison_contract_is_published_only_for_opted_in_configuration():
    from beta.catalog_release import configured_contracts, execution_contract
    cfg = {'tools': ['quote']}
    def properties(config):
        return configured_contracts(config)[0]['function']['parameters']['properties']
    assert 'compare_party_sizes' not in properties(cfg)
    assert read_call({'catalog': catalogue(), 'config': cfg}, 'quote', QUERY, today=DAY,
                     mode='sales')['reason']=='party_comparison_disabled'
    enabled = {**cfg, 'party_comparison': True}
    assert 'compare_party_sizes' in properties(enabled)
    assert execution_contract(cfg) != execution_contract(enabled)
