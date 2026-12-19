"""The same approved experience should be visible with public history or real receipts."""
from copy import deepcopy
import json

import pytest
from pydantic import ValidationError

from beta.advisor_service import practice_for_turn
from beta.catalog_release import ScopedMethod
from beta.turn_brief import contact_on_request, place_contact_method
from scripts.sales_decision_trial import SOURCE, apply_sales_method, method_text, read


def source_config():
    return {'scoped_methods':{'sales_contact':{
        'status':'candidate', 'summary':'sales', 'service_modes':['sales'],
        'replaces_skill':'contact', 'evidence':[],
        'instructions':read(SOURCE.with_name('decision-support-20261219.json'))['contact']+
                       '\nRecord actual channel choice separately.'}}}


def method():
    cfg = source_config()
    apply_sales_method(cfg)
    row = ScopedMethod(**cfg['scoped_methods']['sales_contact'])
    return dict(name='contact', method_id='sales_contact', instructions=row.instructions,
                at_contact_decision=row.at_contact_decision)


def test_decision_owner_is_scoped_and_preserves_other_contracts():
    cfg = source_config()
    apply_sales_method(cfg)
    src = cfg['scoped_methods']['sales_contact']
    assert src['instructions'].startswith(method_text())
    assert src['instructions'].endswith('Record actual channel choice separately.')
    assert src['evidence'][-1]['pointer']=='/rules'
    with pytest.raises(ValueError):
        apply_sales_method(cfg)
    with pytest.raises(ValidationError):
        ScopedMethod(**dict(src, replaces_skill='planning'))
    with pytest.raises(ValueError):
        place_contact_method([method(),method()], {'turn_task':{'guest_event':'x'}})


@pytest.mark.parametrize('stage', ['after_intro','after_question','after_quote','after_return'])
def test_receipt_stage_is_preserved_without_conflicting_instruction(stage):
    rule = dict(products=['r'],modes=['sales'],after_intro='old',after_question='old',
                after_quote='old',after_return='old')
    focus={'progress':{'trigger':'guest_message'},'turn_task':{'guest_event':'x',
        'contact':{'available_if_useful':{'channel':'options'},'check':'old'}}}
    intro = dict(product_id='r',release_id='v1',complete=True)
    data = dict(active_release_id='v1',recorded_introductions=[intro])
    if stage=='after_quote':
        data['recent_quote_displays']=[dict(product_id='r',release_id='v1',has_price=True)]
    if stage=='after_question':
        focus['progress']['advisor_side']={'recent_replies':[{'questions':['composition']}]}
    if stage=='after_return':
        focus['progress']['guest_interval_hours']=25
    focus['service_practice']=practice_for_turn([rule],'sales',data,focus,[{'id':'r'}])
    rest = place_contact_method([method(), {'name':'other'}],focus)
    assert rest==[{'name':'other'}]
    assert focus['service_practice']['stage']==stage
    assert 'old' not in str(focus)
    assert focus['turn_task']['advisor_method'].startswith(method_text())
    assert focus['turn_task']['contact']['available_if_useful']=={'channel':'options'}
    assert not practice_for_turn([rule],'sales',dict(data,active_release_id='v2'),focus,[{'id':'r'}])


def test_public_words_are_history_only_and_cannot_become_receipts_or_consent():
    history=[dict(position=4,partial=True,last_words='What did you want to see?',asked_for=[])]
    contact={'recent_endings_as_history':history}
    original=dict(turn_task={'contact':{'available_if_useful':{'load_skill':'contact'},'check':'read'}},
                  current_guest={'contact':contact},progress={'advisor_side':{'last_reply_position':4}})
    focus=deepcopy(original)
    assert place_contact_method([method()],focus)==[]
    assert focus['turn_task']['previous_words_as_history_only']['partial']
    assert focus['turn_task']['contact']==original['turn_task']['contact']
    assert focus['current_guest']==original['current_guest']
    focus=deepcopy(original)
    focus['progress']['advisor_side']['last_reply_position']=5
    place_contact_method([method()],focus)
    assert 'previous_words_as_history_only' not in focus['turn_task']
    for existing in [{'name':'contact'},{'name':'platform_contact'}]:
        focus=deepcopy(original)
        assert place_contact_method([existing],focus)==[existing]
        assert focus==original


def test_knew_method_does_not_grant_contact_or_roll_over_old_release():
    cfg={'tools':['load_skill'],'skills':{'contact':{}},'delivery_choices':{'guided_delivery':True}}
    data={'_resolved_methods':['contact'],'active_release_id':'v2'}
    assert contact_on_request(cfg,data)
    data['recorded_introductions']=[{'release_id':'v1','complete':True}]
    assert contact_on_request(cfg,data)
    data['recorded_introductions'][0]['release_id']='v2'
    assert not contact_on_request(cfg,data)
    focus={'turn_task':{'contact':{'blocked':'declined'}}}
    place_contact_method([method()],focus)
    assert focus['turn_task']['contact']=={'blocked':'declined'}


def test_request_audit_still_detects_changed_execution_after_relocation():
    from scripts.audit_policy_probe import FOCUS, METHODS, comparable_input

    def body(*, tail="Record actual channel choice separately."):
        contact = dict(name="contact", instructions="Method A\n" + tail)
        before = []
        prompt = [METHODS, json.dumps(before), FOCUS, json.dumps(
            dict(turn_task=dict(advisor_method=contact["instructions"])))]
        return {"messages":[dict(role="system", content="\n".join(prompt))]}

    assert comparable_input(body()) != comparable_input(body(tail="Record actual channel choice twice."))
    with pytest.raises(ValueError, match="Operational instructions missing"):
        comparable_input(body(tail=""))
