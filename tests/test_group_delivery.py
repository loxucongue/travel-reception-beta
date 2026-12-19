"""Reviewed joining conditions remain distinct from live departure status."""
from copy import deepcopy

import pytest

from beta.advisor_context import prepare_advisor_context, service_evidence
from beta.advisor_delivery import answer_field, public_basis
from beta.advisor_service import desk_projection, _outreach_fields
from beta.catalog_service import CatalogService
from beta.config import digest
from beta.turn_brief import compose_brief
from scripts import group_delivery as groups
from test_advisor_context import snapshot


def trial():
    snap = snapshot()
    route = snap['catalog']['entities'][0]
    route['supplier_id'] = 'china2go'
    route['facts'].append(dict(route['facts'][0], id='shared-terms', key='group_terms',
        value='Mandarin shared group. One may sign up, minimum two and maximum six. '
              'Dates and spaces unconfirmed. Private enquiry from four.'))
    snap['config']['delivery_choices'] = dict(
        single_delivery=True, self_service=True, advisor_decision=True, answers={})
    return snap


def test_group_references_survive_the_actual_desk_projection():
    snap = trial()
    context = {'method_entity_ids': ['route'], 'trip': {}}
    previous = deepcopy(snap)
    previous['config']['delivery_choices'].pop('advisor_decision')
    before = prepare_advisor_context(previous, 'sales', context)
    after = prepare_advisor_context(snap, 'sales', context)
    assert not desk_projection(before)['current_product_evidence']['products'][0].get('group_evidence')
    product = desk_projection(after)['current_product_evidence']['products'][0]
    assert product['group_evidence']['condition_ids'] == ['shared-terms']
    assert product['group_evidence']['live_departure'] == {
        'confirmed': None, 'places_remaining': None, 'likelihood': None}
    focus = {'desk_now': {'state': 'active'}}
    old, _ = compose_brief('', None, [], before, focus)
    new, _ = compose_brief('', None, [], after, focus)
    assert '"group_conditions_by_route":{"route":[]}' in old
    assert '"group_conditions_by_route":{"route":["shared-terms"]}' in new
    assert 'minimum two and maximum six' in new
    # Neither rendering changes the stored evidence.
    assert after['current_product_evidence']['products'][0]['facts'] == (
        before['current_product_evidence']['products'][0]['facts'])


def test_do_not_publish_another_product_or_unauthorized_terms():
    snap = trial()
    first = snap['catalog']['entities'][0]
    other = deepcopy(first)
    other.update(id='elsewhere', facts=[])
    snap['catalog']['entities'].append(other)
    context = {'method_entity_ids': ['route', 'elsewhere'], 'trip': {}}
    output = prepare_advisor_context(snap, 'sales', context)
    rows = {p['id']: p for p in output['current_product_evidence']['products']}
    assert 'group_evidence' not in rows['elsewhere']
    snap['config']['tools'].remove('read_catalog')
    assert 'shared-terms' not in str(prepare_advisor_context(snap, 'sales', context))


def test_headcount_receipt_cannot_establish_departure_or_probability():
    args = {'field': 'party_size', 'source_id': 'guest'}
    trip = {'party_size': {'state': 'known', 'value': 3, 'source_id': 'guest'}}
    relation = service_evidence('update_trip', args, {'status': 'success'}, trip, {})
    receipt = relation['confirmed_by_this_write']
    assert receipt['message'] == 'guest' and receipt['recorded_field'] == 'party_size'
    assert 'likelihood' in receipt['scope']
    assert service_evidence('update_trip', args, {'status': 'failed'}, trip, {}) == {}


def approved(monkeypatch):
    snap = trial()
    catalog = snap['catalog']
    terms = catalog['entities'][0]['facts'][-1]
    monkeypatch.setattr(groups, 'REVIEWED', {'route': digest(terms)})
    answers = snap['config']['delivery_choices']['answers']
    old = dict.fromkeys(groups.PRIVATE, 'Reviewed short summary.')
    monkeypatch.setattr(groups, 'OLD_OPTIONS', digest(old))
    for i, mode in enumerate(('platform', 'sales')):
        product = CatalogService(catalog, mode=mode).entities['route']
        answers['group_options_route_' + str(i)] = dict(product_id='route',
            modes=[mode], public_digest=public_basis(product), fact_ids=['shared-terms'],
            dimensions=['group_terms'], text=dict(old))
    return snap


def test_reviewed_explanation_has_source_mode_script_and_no_extra_facts(monkeypatch):
    snap = approved(monkeypatch)
    cfg, catalog = snap['config'], snap['catalog']
    groups.apply_group_delivery(cfg, catalog)
    frozen = deepcopy(snap)
    groups.apply_group_delivery(cfg, catalog)
    assert snap == frozen
    product = CatalogService(catalog, mode='sales').entities['route']
    field = 'answer.group_formation_route_1'
    # No eligibility or prediction is triggered by the guest count.
    for args, locale in [({'display_language':'zh', 'chinese_script':'Hant'},'zh_hant'),
                         ({'display_language':'zh', 'chinese_script':'Hans'},'zh_hans'),
                         ({'display_language':'en'},'en')]:
        text, proof = answer_field(cfg, 'sales', args, field, product, {})
        assert text == groups.FORMATION[locale] and proof['fact_ids'] == ['shared-terms']
        assert answer_field(cfg, 'platform', args, field, product, {}) is None
        assert answer_field(cfg, 'sales', args, field, dict(product, id='other'), {}) is None
    assert cfg['delivery_choices']['answers'][field[7:]]['fields_only']
    eligible = _outreach_fields(cfg, 'route', 'sales')
    assert 'answer.group_options_route_1' in eligible and field not in eligible


@pytest.mark.parametrize('change', ['terms', 'source', 'scope', 'summary', 'linked_fact'])
def test_refuse_partial_refresh_of_changed_conditions(monkeypatch, change):
    snap = approved(monkeypatch)
    answers = snap['config']['delivery_choices']['answers']
    route = snap['catalog']['entities'][0]
    if change == 'terms':
        route['facts'][-1]['value'] = 'Changed minimum'
    elif change == 'source':
        route['facts'][-1]['evidence'] = []
    elif change == 'scope':
        answers['group_options_route_1']['product_id'] = 'other'
    elif change == 'summary':
        answers['group_options_route_1']['text']['en'] = 'Reviewed elsewhere'
    else:
        route['facts'][0]['value'] = 'New linked conditions'
    prior = deepcopy(answers)
    with pytest.raises(ValueError):
        groups.apply_group_delivery(snap['config'], snap['catalog'])
    assert answers == prior
