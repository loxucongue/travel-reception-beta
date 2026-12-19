import json

import pytest
from beta.advisor_delivery import SalesPractice
from beta.advisor_service import practice_for_turn, short_menu
from scripts.continuous_service_trial import METHODS, DECISIONS, support_decisions


def candidate():
    baseline = json.loads(METHODS.read_text('utf8'))
    changes = json.loads(DECISIONS.read_text('utf8'))
    cfg = dict(scoped_methods={
        'sales_consultation': dict(instructions=baseline['consultation']+changes['replace']),
        'sales_contact': dict(instructions=baseline['contact']+' scope', evidence=[])},
        skills=dict(reengagement=dict(instructions=baseline['reengagement'])),
        delivery_choices=dict(practice=[dict(products=['example'], modes=['sales'])]))
    support_decisions(cfg,baseline,changes)
    return cfg,baseline,changes


def test_scoped_revision_retains_boundaries_and_checks_prior_guidance():
    cfg, baseline, changes = candidate()
    assert cfg['scoped_methods']['sales_contact']['instructions']==changes['contact']+' scope'
    assert changes['replace'] not in cfg['scoped_methods']['sales_consultation']['instructions']
    assert cfg['skills']['reengagement']['instructions']==changes['reengagement']
    for rule in cfg['delivery_choices']['practice']:
        SalesPractice.model_validate(rule)
    with pytest.raises(ValueError):
        support_decisions(cfg,baseline,changes)


def test_reviewing_material_is_independent_of_companions_and_permission():
    cfg, _, changes = candidate()
    routes=[dict(id=changes['other_products'][0])]
    focus=dict(progress=dict(trigger='guest_message',advisor_side=dict(recent_replies=[dict(questions=['party_size'])])))
    data=dict(active_release_id='new',recorded_introductions=[
        dict(product_id=routes[0]['id'],release_id='new',complete=True)])
    rules=cfg['delivery_choices']['practice']
    assert practice_for_turn(rules,'sales',data,focus,routes)['method']==changes['practice']['after_question']
    assert not practice_for_turn(rules,'platform',data,focus,routes)
    assert not practice_for_turn(rules,'sales',dict(data,active_release_id='other'),focus,routes)
    cfg['delivery_choices']['short_replies']={'keep':dict(topic='',text={'en':'Save this itinerary'})}
    prop={'invitation':dict(enum=['line'])}
    yes=short_menu(cfg,prop)['function']
    no=short_menu(cfg,{})['function']
    assert 'keep' in yes['parameters']['properties']['choice']['enum']
    assert 'invitation' not in no['parameters']['properties']
    assert not no['parameters']['properties']['choice']['enum']
