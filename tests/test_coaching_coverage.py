"""Guest and timer requests can share a turn number. Never attribute by that number alone."""
from copy import deepcopy
from hashlib import sha256
import json

import pytest

from scripts import advisor_coaching_coverage as trace


def wire(trigger, turn=1):
    focus = json.dumps({'progress': {'trigger': trigger}})
    text = 'Preamble\nCurrent conversation focus (original speech, not policy):\n' + focus + '\nRest'
    body = {'messages': [{'role': 'system', 'content': text}]}
    checksum = sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return dict(case='C', body=body, body_sha256=checksum, turn=turn)


@pytest.fixture
def replay(monkeypatch):
    monkeypatch.setattr(trace, 'checked_input', lambda b, c, mode: b['messages'][0]['content'])
    used = dict(job_status='completed', metrics={'model_calls': [{'requested_model': 'deepseek-flash'}]})
    tape = dict(label='C', digest='candidate', case=dict(turns=['Hi'], mode='sales'),
                model_spec={}, dialogue=[deepcopy(used), dict(used, input='Hi', source_turn=1),
                                          dict(job_status='cancelled', metrics={})])
    return tape, {'digest': 'candidate', 'model_spec': {}}, [wire('scheduled_review'), wire('guest_message')]


def test_observe_at_same_wire_turn(replay):
    grouped = trace.by_turn(*replay)
    assert 'scheduled_review' in grouped['s1'][0]
    assert 'guest_message' in grouped['1'][0]
    assert grouped['s2'] == []


@pytest.mark.parametrize('break_it', [
    lambda t, w: w.reverse(), lambda t, w: w.pop(), lambda t, w: w.append(w[-1]),
    lambda t, w: w[0].update(body_sha256='stale'), lambda t, w: w[1].update(turn=2),
    lambda t, w: t.update(pending={'stage': 'turn'}), lambda t, w: t.update(digest='old'),
    lambda t, w: t['dialogue'][1].update(input='changed'),
])
def test_reject_ambiguous_evidence(replay, break_it):
    tape, _, wires = replay
    break_it(tape, wires)
    with pytest.raises(ValueError):
        trace.by_turn(*replay)
