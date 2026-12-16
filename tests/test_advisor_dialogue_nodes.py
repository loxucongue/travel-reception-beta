"""No private data, network, active database or model budget required."""
import asyncio
from hashlib import sha256
import json

import pytest

from beta.catalog_release import compile_catalog_release, default_configuration
from beta.config import digest
from scripts import advisor_dialogue_nodes as nodes


def write(path, value):
    path.write_text(json.dumps(value), encoding='utf8')


@pytest.fixture
def trial(monkeypatch, tmp_path):
    snapshot = compile_catalog_release(default_configuration('mock'), {}, trial=True)
    snapshot['model_spec'] = {'model':'deepseek-flash'}
    snapshot.pop('digest')
    snapshot['digest'] = digest(snapshot)
    path = tmp_path / '870-B-3.json'
    turns = ['Question '+str(i) for i in range(1, 7)]
    times = [f'2026-12-10T02:{i*5:02}:00Z' for i in range(1, 7)]
    case = dict(source_conversation_id=870, privacy_review='reviewed', held_out=False,
                turns=turns, turn_times=times, mode='sales')
    rows = [dict(source_turn=i, job_id=f'old{i}', job_status='completed', input=q,
                 business_time=at, output=f'Archive reply {i}', tool_evidence=[], metrics={})
            for i,(q,at) in enumerate(zip(turns,times), 1)]
    rows.insert(1, {'job_status':'cancelled'})
    write(path, dict(case=case, customer_tape_complete=True, digest=nodes.PIN,
                     model_spec=snapshot['model_spec'], dialogue=rows))
    folder = tmp_path / 'requests' / path.stem
    folder.mkdir(parents=True)
    messages = [{'role':'user', 'content':f'[event_id=m{i}] {q}'} for i,q in enumerate(turns)]
    write(folder / 'request.json', {'body':{'messages':messages}})
    monkeypatch.setattr(nodes, 'REVIEWED', {path.stem:sha256(path.read_bytes()).hexdigest()})
    monkeypatch.setattr(nodes, 'paths', lambda:[path])
    return path, snapshot


@pytest.mark.parametrize('variant', ['original', 'invited', 'declined'])
def test_live_provider_only_sees_reviewed_prefix_and_one_selected_turn(trial, variant):
    path, snapshot = trial
    frames = []

    class Offline:
        def __init__(self, profile):
            pass

        async def stream(self, system, messages, *args, **kwargs):
            frames.append((system, json.dumps(messages,ensure_ascii=False)))
            yield {'type':'text', 'text':'Mock answer'}

    row = asyncio.run(nodes.run_node(path, 5, snapshot, Offline, variant=variant))
    assert row['source_turn']==5 and row['input']=='Question 5'
    assert row['job_status']=='completed' and row['output']=='Mock answer'
    assert not row['new_invitations']
    assert row['source_sha256'] == sha256(path.read_bytes()).hexdigest()
    assert row['source_conversation_id']==870
    (system, messages), = frames
    assert 'Archive reply 4' in messages and 'Question 5' in messages
    assert 'Archive reply 5' not in system+messages and 'Question 6' not in system+messages
    assert ('invitation_on_record' in system)==(variant=='invited')
    assert ('customer_declined_external_contact' in system)==(variant=='declined')
    assert len(row['invitation_history']['recorded_contact_invitations'])==int(variant=='invited')
    if variant=='original':
        assert row['synthetic_branch'] is None
    else:
        assert row['synthetic_branch']['synthetic']
        assert row['synthetic_branch']['content'] in messages
    if variant=='declined':
        claim = row['communication']['external_consent']
        assert claim['value']=='declined' and claim['evidence'][0]['quote']==nodes.BRANCHES[variant][1]


def test_target_receipt_counts_a_new_invitation_only(trial):
    path, snapshot = trial

    class Offline:
        def __init__(self, profile):
            pass

        async def stream(self, *args, **kwargs):
            yield {'type':'tool','id':'offer','name':'present','arguments':json.dumps(
                {'kind':'contact_invitation','customer_message':'Would sharing the route on LINE help?'})}

    row = asyncio.run(nodes.run_node(path, 3, snapshot, Offline))
    assert row['new_invitations']==1 and row['output'].endswith('help?')
    action, = row['tool_evidence']
    assert action['result']['status']=='success' and action['result']['delivery_confirmed'] is False
    assert row['metrics']['sent'] is False
    json.dumps(row)


def test_failed_call_never_retries_or_promotes_partial_text(trial):
    path, snapshot = trial
    attempts = []

    class Offline:
        def __init__(self, profile):
            pass

        async def stream(self, *args, **kwargs):
            attempts.append(True)
            yield {'type':'text','text':'DRAFT'}
            raise TimeoutError('DO NOT STORE RAW ERRORS')

    row = asyncio.run(nodes.run_node(path, 3, snapshot, Offline))
    assert attempts == [True]
    assert row['job_status']=='failed' and row['error']=='TimeoutError' and not row['output']
    assert 'DRAFT' not in json.dumps(row) and 'RAW ERRORS' not in json.dumps(row)


@pytest.mark.parametrize('change', ['tape','trial','model','turn','variant','prefix','branch_scope'])
def test_reject_bad_inputs_before_target_provider(trial, change):
    path, snapshot = trial
    turn = 5
    variant = 'original'
    if change == 'trial':
        snapshot['trial_only'] = False
    elif change == 'tape':
        write(path, {})
    elif change == 'model':
        snapshot['model_spec']['model'] = 'another-model'
    elif change == 'turn':
        turn = 0
    elif change == 'variant':
        variant = 'unknown'
    elif change == 'branch_scope':
        turn,variant = 3,'invited'
    elif change == 'prefix':
        write(path.parent/'requests'/path.stem/'request.json',{'body':{'messages':[]}})
    with pytest.raises(ValueError):
        asyncio.run(nodes.run_node(path, turn, snapshot, lambda _:pytest.fail('No provider allowed'), variant=variant))
