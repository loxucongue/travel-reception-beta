"""Check the coaching text on the provider boundary without invoking a provider."""
from copy import deepcopy
from hashlib import sha256
import json

import pytest

from beta.catalog_runtime import system_text
from beta.config import digest
from scripts.advisor_coaching_trial import FOLDER
from scripts.advisor_coaching_coverage import checked_input as audit_request
from test_advisor_dialogue import requested, sample, situation


def request(snapshot, context, mode='sales'):
    return {'model': 'deepseek-flash',
            'messages': [{'role': 'system', 'content': system_text(snapshot, mode, context)}]}


def method_line(body):
    system = body['messages'][0]['content']
    return system.split('\nRuntime context (data,', 1)[0].splitlines()[-1]


def teaching(snapshot, context, example):
    mode = example['mode']
    skill = ('contact' if example['includes_invitation'] else
             {'pricing': 'pricing', 'scheduled': 'reengagement'}.get(example['occasion'], 'consultation'))
    auto = request(snapshot, context, mode)
    check = audit_request(auto, snapshot, mode)
    assert check['automatic'] == [skill] and not check['explicit']
    assert check['occasion'] == example['occasion'] and check['illustration'] == example['situation']
    wire = auto['messages'][0]['content']
    assert check['system_sha256'] == sha256(wire.encode()).hexdigest()
    if snapshot['config'].get('delivery_choices') and skill in ('contact','consultation'):
        active, = [m for m in json.loads(method_line(auto)) if m.get('conditional_practice')]
        assert check['conditional_only'] and active['name'] == skill
        assert active['conditional_practice'] == {
            'only_if': example['situation'], 'opportunity': example['help'], 'otherwise': example['contrast']}
        assert not any(k in active for k in ('optional_judgment','coaching_example'))
    else:
        active, = [m for m in json.loads(method_line(auto)) if m.get('coaching_example')]
        assert active['name'] == skill and active['optional_judgment'] == example['help']
        assert active['coaching_example'] == {
            'if_relevant': example['situation'],
            'possible_tone': example.get('service_line') or example['sample'],
            'contrast': example['contrast'],
        }
    if example['includes_invitation']:
        assert example['service_line'] and example['sample'] not in wire

    loaded = requested(snapshot, context, skill)
    loaded['current_turn_actions'] = context.get('current_turn_actions', []) + loaded['current_turn_actions']
    explicit = request(snapshot, loaded, mode)
    check = audit_request(explicit, snapshot, mode)
    assert check['explicit'] and not check['automatic']
    assert check['occasion'] == example['occasion'] and check['illustration'] == example['situation']
    full = explicit['messages'][0]['content'].split('\nActive configured methods', 1)[0]
    assert json.loads(full.splitlines()[-1]) == {
        k: example[k] for k in ('situation', 'help', 'sample', 'contrast')
    }


def test_contact_example_visible_at_both_depths_without_guest_phrase_matching():
    snap = sample()
    example, = [e for e in snap['config']['advisor_examples'] if e['occasion'] == 'quoted']
    for text in ('朋友', '我再跟朋友討論一下', 'Can we ask about flights?'):
        teaching(snap, situation(text), example)


@pytest.mark.parametrize('state', ['declined', 'invited', 'platform'])
def test_channel_neutral_help_after_decline_previous_offer_or_platform_only(state):
    snap, ctx = sample(), situation()
    mode = 'platform' if state == 'platform' else 'sales'
    if state == 'declined':
        refusal = 'Please do not add me.'
        ctx = situation(refusal)
        ctx['communication'] = {'external_consent': dict(
            state='known', value='declined',
            evidence=[dict(source_id='guest', source_kind='customer_event', quote=refusal)])}
    if state == 'invited':
        ctx['recorded_contact_invitations'] = [{'source_revision': 2}]
    for data in (ctx, requested(snap, ctx, 'contact')):
        body = request(snap, data, mode)
        check = audit_request(body, snap, mode)
        assert check['occasion'] == 'local' and check['automatic'] == ['consultation']
        assert not check['explicit']
        wire = body['messages'][0]['content']
        for ex in snap['config']['advisor_examples']:
            if ex['includes_invitation'] or ex['mode'] != mode:
                assert ex['sample'] not in wire
                assert not ex.get('service_line') or ex['service_line'] not in wire


@pytest.mark.parametrize('change', ['possible_tone', 'contrast', 'optional_judgment', 'two_auto',
                                   'auto_and_explicit', 'explicit_sample', 'wrong_mode', 'wrong_model',
                                   'empty', 'wrong_skill', 'extra_field'])
def test_audit_rejects_ambiguous_tampered_or_misrouted_teaching(change):
    snap, ctx = sample(), situation()
    auto = request(snap, ctx)
    line = method_line(auto)
    methods = json.loads(line)
    active = next(m for m in methods if m.get('coaching_example'))
    mode = 'sales'
    if change == 'two_auto':
        methods.append(deepcopy(active))
    elif change == 'optional_judgment':
        active[change] = 'tampered'
    elif change in ('possible_tone', 'contrast'):
        active['coaching_example'][change] = 'tampered'
    elif change == 'empty':
        active['coaching_example']['if_relevant'] = ''
    elif change == 'wrong_skill':
        active['name'] = 'pricing'
    elif change == 'extra_field':
        active['coaching_example']['extra'] = 'unexpected'
    elif change == 'wrong_mode':
        mode = 'platform'
    elif change == 'wrong_model':
        auto['model'] = 'other'
    if change in ('auto_and_explicit', 'explicit_sample'):
        auto = request(snap, requested(snap, ctx))
        line = method_line(auto)
    message = auto['messages'][0]
    if change == 'explicit_sample':
        old = next(e['sample'] for e in snap['config']['advisor_examples'] if e['occasion'] == 'quoted')
        assert old in message['content']
        message['content'] = message['content'].replace(old, 'tampered')
    else:
        message['content'] = message['content'].replace(line, json.dumps(methods, ensure_ascii=False))
    with pytest.raises(ValueError):
        audit_request(auto, snap, mode)


PAIRS = FOLDER / 'pairs' / 'candidate.json'
SCOPES = [('sales', occasion) for occasion in
          ('exploring', 'introduced', 'quoted', 'quote_only', 'pricing', 'local', 'scheduled')]
SCOPES.extend([('en_advisor', 'introduced'), ('au_chinese', 'introduced'), ('platform', 'local')])


@pytest.mark.skipif(not PAIRS.is_file(), reason='Requires the private paired development candidate')
@pytest.mark.parametrize(('mode', 'occasion'), SCOPES)
def test_all_paired_examples_reach_provider_for_their_own_mode(mode, occasion):
    snap = json.loads(PAIRS.read_text('utf8'))
    assert snap['trial_only'] and snap['model_spec']['model'] == 'deepseek-flash'
    assert digest({k: v for k, v in snap.items() if k != 'digest'}) == snap['digest']
    examples = snap['config']['advisor_examples']
    assert sorted((e['mode'], e['occasion']) for e in examples) == sorted(SCOPES)
    example, = [e for e in examples if (e['mode'], e['occasion']) == (mode, occasion)]
    ctx = situation(timed=occasion == 'scheduled')
    route = 'en-b8' if mode == 'en_advisor' else 'au-cn-p11'
    ctx['trip']['discussing_routes'] = [route]
    if occasion in ('introduced', 'quoted'):
        pack, = [p for p in snap['catalog']['introductions'] if p['product_id'] == route
                 and p['status'] == 'approved' and (not p['service_modes'] or mode in p['service_modes'])]
        count = len(pack['items'])
        ctx['recorded_introductions'][0].update(product_id=route, package_id=pack['id'],
            package_version=pack['version'], total_items=count, next_item_index=count)
    else:
        ctx.pop('recorded_introductions')
    if occasion in ('quoted', 'quote_only'):
        ctx['recent_quote_displays'][0]['product_id'] = route
    else:
        ctx.pop('recent_quote_displays')
    if occasion == 'pricing':
        ctx['current_turn_actions'] = [dict(tool='quote', arguments={'product_id': route})]
    if occasion == 'local' and mode == 'sales':
        ctx['recorded_contact_invitations'] = [{'source_revision': 2}]
    teaching(snap, ctx, example)
