"""Only synthetic records in pytest's temporary directory. No provider calls."""
from hashlib import sha256
import json

import pytest

from scripts import advisor_focus_view as report
from scripts import advisor_decisions_view_20261216 as baseline
from scripts.replay_chat import load
from test_advisor_dialogue_view import fixture_files, write


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    previous, _ = fixture_files(tmp_path)
    archive = previous / 'flash/trial/D/870-B-1.json'
    checksum = sha256(archive.read_bytes()).hexdigest()
    root = tmp_path / 'private/new'
    flash = root / 'flash'
    candidate = load(previous / 'flash/trial/candidate.json')
    write(flash / 'verified/candidate.json', candidate)
    node = load(previous / 'flash/nodes/original.json')
    node.update(source_sha256=checksum)
    write(flash / 'nodes/node.json', node)
    write(root / '点评.json', dict(nodes={'870:2:original': '已经回应'}))
    monkeypatch.setattr(report.view, 'ROOT', tmp_path)
    monkeypatch.setattr(baseline, 'ROOT', tmp_path)
    monkeypatch.setattr(report, 'WORK', root)
    monkeypatch.setattr(report, 'PAIRS', archive.parent)
    monkeypatch.setattr(report, 'REVIEWED_PAIRS', {archive: checksum})
    monkeypatch.setattr(report, 'PAIRS_DIGEST', candidate['digest'])
    return flash


def test_fixed_keeps_actual_prefix_and_review_separate(workspace):
    chat, = report.collect()['chats']
    assert chat['before']['kind'] == 'full' and not chat['trial']
    turn, = chat['nodes'][0]['turns']
    assert turn['review'] == '已经回应' and turn['key'] == '2'
    page = report.build().read_text('utf8')
    for text in ['看前情', '1.0 原回复', '2.0 上轮', '改造后开场', '节点输出 original']:
        assert text in page
    assert '12345678901' not in page and 'PRIVATE_' not in page and '</script>A' not in page


def test_continuous_without_nodes(workspace):
    (workspace / 'nodes/node.json').unlink()
    prior = report.PAIRS / '870-B-1.json'
    data = load(prior)
    data['dialogue'][1]['output'] = '重新接待'
    write(workspace / 'verified/D/870-B-1.json', data)
    catalog = workspace / 'verified/D/catalog.json'
    checksum = write(catalog, load(prior.parent / 'catalog.json'))
    manifest = load(prior.parent.parent / 'manifest.json')
    manifest['files'] = {catalog.relative_to(report.view.ROOT).as_posix(): checksum}
    write(workspace / 'verified/manifest.json', manifest)
    write(workspace.parent / '点评.json', dict(trial={'870': dict(turns={'2': '本轮结果'})}))
    chat, = report.collect()['chats']
    assert not chat['nodes'] and chat['trial']['turns'][1]['review'] == '本轮结果'
    assert '重新接待' in json.dumps(chat['trial'], ensure_ascii=False)


@pytest.mark.parametrize('change', ['source', 'duplicate', 'node_digest', 'orphan', 'trace'])
def test_no_ambiguous_replay_or_unmatched_notes(workspace, change):
    path = workspace / 'nodes/node.json'
    if change == 'source':
        write(report.PAIRS / '870-B-1.json', {**load(report.PAIRS / '870-B-1.json'), 'changed': True})
    elif change == 'duplicate':
        write(path.with_name('copy.json'), load(path))
    elif change == 'node_digest':
        write(path, {**load(path), 'digest': 'not-the-trial'})
    elif change == 'orphan':
        write(workspace.parent / '点评.json', dict(trial={'870': dict(summary='missing')}))
    else:
        (workspace / 'requests/node').mkdir(parents=True)
    with pytest.raises(ValueError):
        report.collect()



def test_guest_complete_keeps_one_failed_timer_and_rejects_hidden_activity():
    stopped = dict(job_id='last', job_status='failed', error='BudgetExhausted: limit')
    poll = dict(job_id='last', job_status='evaluation_pending')
    tape = dict(customer_tape_complete=True, failure='error', pending=dict(stage='silence_observation'),
                dialogue=[dict(input='Hello', source_turn=1, job_status='completed'),poll,stopped],
                digest='release', model_spec={}, case=dict(turns=['Hello'], mode='sales'))
    snap = dict(digest='release', model_spec={})
    trial = dict(failed=True, turns=[dict(key='1'),dict(scheduled=True),dict(scheduled=True,items=[])])
    report.stopped_observation(tape, trial, snap, [])
    assert trial['failed'] and trial['tailStopped'] and trial['scheduled']==1
    assert len(trial['turns']) == 2 and trial['turns'][-1]['key']=='s1'
    assert '未发消息' in trial['turns'][-1]['events'][0] and len(tape['dialogue'])==3
    poll['output']='visible reply'
    with pytest.raises(ValueError,match='Unexpected activity'):
        report.stopped_observation(tape, trial, snap, [])
