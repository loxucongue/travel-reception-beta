"""Offline tests for experimental controls. Do not enable a provider."""
from copy import deepcopy
import json

import pytest

from scripts.advisor_policy_probe import FOCUS, METHODS, variant, freeze_node, PROPOSED
from scripts.audit_policy_probe import comparable_input, check_requests
from beta.config import digest


def packet(arm):
    methods = [dict(name='contact', instructions='current\nRecord actual channel choice carefully.'),
               dict(name='consultation', instructions='unchanged')]
    focus = dict(service_practice={'stage':'after_quote', 'method':'usual'},
                 turn_task={'contact':{'check':'usual', 'available_if_useful':{'line':'LINE'}}})
    s = '\n'.join(['fixed', METHODS, json.dumps(methods), FOCUS, json.dumps(focus)])
    return dict(model='deepseek-flash', reasoning_effort='low', thinking={'type':'enabled'},
                messages=[dict(role='system',content=variant(s,arm,'reference')),
                          dict(role='user',content='[event_id='+'a'*32+'] question')],
                tools=[dict(name='quote')])


def test_same_tools_under_three_policies_and_same_operational_limits():
    a, b, c = (packet(arm) for arm in 'ABC')
    assert len(set(map(comparable_input, (a,b,c)))) == 1
    assert 'reference' in a['messages'][0]['content']
    assert 'current' in b['messages'][0]['content']
    assert PROPOSED in c['messages'][0]['content']
    assert 'current' not in c['messages'][0]['content']
    for x in (a, b, c):
        assert 'unchanged' in str(x) and 'Record actual channel choice' in str(x)
        assert 'available_if_useful' in str(x)


@pytest.mark.parametrize('change', ['tools', 'text', 'permission','role'])
def test_unequal_first_input_is_detectable(change):
    a = packet('A')
    b = packet('B')
    if change=='tools':
        b['tools'].append(dict(name='wait'))
    elif change=='permission':
        b['messages'][0]['content'] = b['messages'][0]['content'].replace('LINE','Wechat')
    else:
        b['messages'][1]['role' if change=='role' else 'content'] = 'other'
    assert comparable_input(a) != comparable_input(b)


def test_old_guidance_can_reappear_in_late_tool_result(tmp_path):
    first = packet('C')
    final = deepcopy(first)
    final['messages'].append(dict(role='tool', content='current guidance'))
    for i, body in enumerate([first,final],1):
        (tmp_path/f'{i:03}.json').write_text(json.dumps(body),'utf8')
    fail = dict(error='BudgetExhausted', requests=[digest(first),digest(final)])
    (tmp_path/'failure.json').write_text(json.dumps(fail),'utf8')
    node = dict(prior=[], parts=[dict(input='question')])
    result = check_requests(tmp_path, 'C', node, 'current guidance')
    assert result['crossover'] and not result['completed']
    with pytest.raises(ValueError):
        check_requests(tmp_path, 'C', dict(prior=[],parts=[dict(input='other')]), 'current guidance')


def test_only_public_prefix_and_all_parts_before_the_decision():
    def ts(i):return f'2026-10-05T00:00:0{i}+00:00'
    case = dict(held_out=False,group='calibration',privacy_review='reviewed',
                source_conversation_id=11,mode='sales',turns=['a\nb'],turn_times=[ts(3)])
    timeline = [dict(timestamp=ts(i), source_event=i, text=t, private=i==1,
                     attribution='customer' if i in (2,3) else 'ai',
                     direction='incoming' if i in (2,3) else 'outgoing')
                for i,t in enumerate(['previous','note','a','b','later answer'])]
    parts = [dict(input=t, timestamp=ts(i+1),source_turn=1,index=i)
             for i,t in enumerate(['a','b'],1)]
    original=dict(case,timeline=timeline)
    node=freeze_node(case,original,parts,1,'')
    assert [v['content'] for v in node['prior']]==['previous']
    assert [v['input'] for v in node['parts']]==['a','b']
    with pytest.raises(ValueError):
        freeze_node(case, dict(original,held_out=True), parts, 1, '')


def test_recover_only_the_unbilled_interruption_under_same_input():
    from scripts.audit_policy_probe import complete_interrupted
    good = dict(completed=True, crossover=False, first='input', failure='')
    bad = dict(good, completed=False, failure='BudgetExhausted')
    prior = dict(case='n', arms=dict(A=good, B=good, C=bad))
    new = dict(case='n', arms=dict(C=good))
    assert complete_interrupted(prior,new)['arms']['A'] is good
    assert prior['arms']['C'] is bad
    with pytest.raises(ValueError):
        complete_interrupted(prior,dict(new,arms=dict(C=dict(good,first='changed'))))
    with pytest.raises(ValueError):
        complete_interrupted(dict(prior,arms=dict(A=good,B=good,C=good)),new)
    with pytest.raises(ValueError):
        complete_interrupted(prior,dict(new,arms=dict(C=dict(good,crossover=True))))


def test_comparison_does_not_erase_changed_source_hashes():
    a,b = packet('A'),packet('B')
    for row in (a,b):
        row['messages'][0]['content'] += '\n' + json.dumps(dict(sha256='b'*64))
    assert comparable_input(a) == comparable_input(b)
    b['messages'][0]['content'] = b['messages'][0]['content'].replace('b'*64, 'c'*64)
    assert comparable_input(a) != comparable_input(b)
