"""Request-level checks only. No model calls or assertion about prose quality."""
from copy import deepcopy
import json

import pytest

from beta.advisor_dialogue import focus_consultation
from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import system_context
from beta.context import consultation_state
from scripts.advisor_consult_revision import apply
from scripts.advisor_transfer import WORK
from test_advisor_dialogue import situation, requested


def claim(words, revision, kind='customer_event', state='known'):
    return dict(state=state, updated_event_revision=revision, value='interpretation',
                evidence=[dict(source_kind=kind, source_id=str(revision), quote=words)])


def test_focus_only_quotes_active_visitor_words_and_actual_work():
    priorities = dict(
        wish=claim('slow walks', 3), repeated=claim('slow walks', 3),
        guess=claim('more shopping', 4, state='inferred'),
        editor=claim('room price', 5, kind='operator_review'),
        older=claim('day trip', 2, state='superseded'))
    trip = dict(interests=priorities, concerns={'timing': claim('too late?', 6)})
    source = deepcopy(trip)
    for trigger in ('guest_message', 'scheduled_review'):
        guest = dict(delivery={'receipt': True}, review_evidence={})
        focus = dict(progress={'trigger': trigger}, current_guest=guest)
        data = dict(conversation_focus=focus, trip=trip, unfinished_help=[
            dict(task_id=state, status=state) for state in
            ('pending', 'claimed', 'needs_review', 'checking', 'closed')])
        focus_consultation(data)
        assert trip == source and guest['delivery'] == {'receipt': True}
        assert guest['guest_priorities'] == [
            dict(field='concerns', event_id='6', words='too late?'),
            dict(field='interests', event_id='3', words='slow walks')]
        assert guest['work_started_receipts'] == ['checking']
        assert bool(guest['review_evidence']) == (trigger == 'scheduled_review')


def test_party_size_alone_cannot_create_a_preference_or_review_receipt():
    guest = {}
    focus_consultation(dict(conversation_focus={'current_guest': guest},
                            trip={'party_size': claim('two', 1)}, unfinished_help=[]))
    assert 'guest_priorities' not in guest and guest['work_started_receipts'] == []


@pytest.fixture(scope='module')
def revised():
    path = WORK/'delivery/candidate.json'
    profiles = WORK/'flash/trial/profiles.json'
    if not path.is_file() or not profiles.is_file():
        pytest.skip('requires the protected rehearsal')
    base = json.loads(path.read_text('utf8'))
    assert base['digest'].startswith('0d471e6a')
    cfg = apply(deepcopy(base['config']))
    before = deepcopy(cfg)
    assert apply(cfg) == before
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv('MODEL_PROFILES', profiles.read_text('utf8'))
        snap = compile_catalog_release(cfg, base['catalog'], trial=True)
    assert snap['catalog'] == base['catalog']
    assert snap['config']['policy'] == base['config']['policy']
    assert snap['model_spec'] == base['model_spec']
    return snap


def test_silent_node_preserves_cited_guest_priority(revised):
    path = WORK/'flash/trial/D/1658-B-1.json'
    if not path.is_file():
        pytest.skip('requires the protected replay')
    trip = json.loads(path.read_text('utf8'))['dialogue'][-1]['trip']
    evidence = trip['interests']['history_relax']['evidence'][-1]
    ctx = situation(timed=True)
    ctx['trip'] = consultation_state(trip, {})['trip']
    before = deepcopy(ctx)
    methods, data = system_context(revised, 'sales', ctx)
    assert ctx == before
    assert [m['method_id'] for m in methods] == ['reengagement']
    guest = data['conversation_focus']['current_guest']
    assert guest['guest_priorities'] == [
        dict(field='interests', event_id=evidence['source_id'], words=evidence['quote'])]
    assert guest['review_evidence']['new_guest_message'] is False


def test_prior_skill_read_cannot_reactivate_guest_methods_on_timer(revised):
    for current in (True, False):
        ctx = requested(revised, situation(timed=True), current=current)
        methods, _ = system_context(revised, 'sales', ctx)
        names = {m['method_id'] for m in methods}
        assert ('sales_contact' in names) == current
        assert 'sales_consultation' not in names
        assert 'reengagement' in names


@pytest.mark.parametrize('change', [
    dict(recorded_contact_invitations=[{'source_revision': 2}]),
    dict(communication=dict(external_consent={'state': 'known', 'value': 'declined'})),
    dict(communication=dict(proactive_permission={'state': 'known', 'value': 'declined'})),
    dict(communication=dict(contact_status={'state': 'known', 'value': 'provided'})),
])
def test_invitation_guidance_after_prior_offer_refusal_or_receipt(revised, change):
    ctx = situation()
    methods, data = system_context(revised, 'sales', ctx)
    assert {'sales_consultation', 'sales_contact'} <= {m['method_id'] for m in methods}
    assert 'first_invitation' in data['conversation_focus']['current_guest']['contact']
    scoped = deepcopy(change)
    words = 'Thanks'
    for state in scoped.get('communication', {}).values():
        words = 'I shared my details' if state['value'] == 'provided' else 'Do not contact me'
        state['evidence'] = [dict(source_kind='customer_event', source_id='guest', quote=words)]
    _, data = system_context(revised, 'sales', requested(revised, dict(situation(words), **scoped)))
    assert 'first_invitation' not in data['conversation_focus']['current_guest']['contact']
    invitations = {e['sample'] for e in revised['config']['advisor_examples'] if e['includes_invitation']}
    assert data.get('example_only_not_this_guest', {}).get('sample') not in invitations


def test_english_platform_voluntary_contact_is_not_a_handoff(revised):
    ctx = situation('I shared my details. Can we still talk here?')
    ctx['communication'] = dict(contact_status=dict(state='known', value='provided', evidence=[
        dict(source_kind='customer_event', source_id='guest', quote='I shared my details')]))
    methods, data = system_context(revised, 'platform', requested(revised, ctx))
    method = next(m for m in methods if m['method_id'] == 'platform_contact')
    assert 'does not transfer ownership' in method['instructions']
    assert 'first_invitation' not in data['conversation_focus']['current_guest']['contact']
    assert 'example_only_not_this_guest' not in data
