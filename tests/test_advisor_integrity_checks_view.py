"""Offline fixture with a failed attempt, a retry, an independently reviewed batch and an unrun case."""
import hashlib
import shutil
import json

import pytest

from beta.config import digest
from scripts.advisor_integrity_checks_view import build, redact, visible_item
from scripts import advisor_integrity_metrics as metrics, advisor_integrity_view as history


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), 'utf8')


def case_fixture(root):
    image = b'\xff\xd8\xffmock'
    photo = hashlib.sha256(image).hexdigest()
    (root/photo).write_bytes(image)
    snap = dict(
        trial_only=True, model_spec={'model': 'deepseek-flash'},
        catalog=dict(materials=[dict(id='photo', sha256=photo, status='approved',
                                     usage_permission=dict(state='known', value=True))]))
    snap['digest'] = digest(snap)
    inputs = ['Show me the route', 'Can we discuss here?']
    fixtures = root/'questions.json'
    write(fixtures, [['sales', 'No channel change', *inputs], ['platform', 'Other question', 'Unread']])
    case = dict(id='synthetic-90001', turns=inputs, group='synthetic', origin='designed', mode='sales',
                privacy_review='synthetic', held_out=False, source_conversation_id=90001,
                review_focus='No channel change')
    manifest = dict(cases=[case], digest=snap['digest'], model_spec=snap['model_spec'])
    for batch in ('a', 'b'):
        folder = root/batch
        (folder/'D').mkdir(parents=True)
        write(folder/'manifest.json', manifest)
        write(folder/'D/manifest.json', manifest)
        write(folder/'candidate.json', snap)
    tape = dict(arm='B', repeat=1, label='90001-B-1', digest=snap['digest'], model_spec=snap['model_spec'],
                case=case, dialogue=[], failure='PRIVATE', pending={'stage':'turn', 'turn':1})
    write(root/'a/D/90001-B-1.json', tape)
    presentation = dict(name='present', result=dict(
        kind='introduction', status='success', presentation_id='one',
        items=[dict(kind='text', value='intro'), dict(kind='material', material_id='photo')]))
    turn = dict(input=inputs[0], output='Hi\n</script><script>alert(0)</script>', source_turn=1,
                job_status='completed', tool_evidence=[presentation, presentation], trip=dict(internal='PRIVATE'))
    timer = dict(job_status='completed', tool_evidence=[], terminal_action='wait')
    turn2 = dict(input=inputs[1], source_turn=2, output='Ok', job_status='completed', tool_evidence=[])
    del tape['failure'], tape['pending']
    tape.update(dialogue=[turn, turn2, timer], customer_tape_complete=True, tail=dict(events=1))
    write(root/'b/D/90001-B-1.json', tape)
    tape.update(dialogue=[turn, turn2], repeat=2, label='90001-B-2')
    del tape['tail']
    write(root/'a/D/90001-B-2.json', tape)
    write(root/'reviews.json', {'b/90001-B-1': dict(summary='OK', grade='可用',
          sha256=hashlib.sha256((root/'b/D/90001-B-1.json').read_bytes()).hexdigest(),
          turns={'1': 'Good', 's1': 'Leaves room for decision'})})
    return fixtures


def test_view_keeps_order_retries_notes_and_tail_status(tmp_path):
    html = build(tmp_path, case_fixture(tmp_path), tmp_path).read_text('utf8')
    assert 'PRIVATE' not in html and '</script><script>alert' not in html
    data = json.loads(html.split('id="data" type="application/json">')[1].split('</script>')[0])
    first, blank = data['cases']
    assert not blank['runs'] and len(data['images']) == 1
    failed, again, final = first['runs']
    assert failed['status'] == '执行失败' and failed['interrupted'] == 1 and not failed['turns']
    assert again['tail'] == '未运行沉默尾段' and again['grade'] == '待复核'
    assert final['key'] == 'b/90001-B-1' and final['grade'] == '可用' and final['observed']
    first, second, silent = final['turns']
    assert first['note'] == 'Good' and [list(i) for i in first['items']] == [['text'], ['image'], ['text']]
    assert second['number'] == '2' and silent['number'] == 's1'
    assert silent['note'] == 'Leaves room for decision' and '等待' in silent['event']


@pytest.mark.parametrize('tamper', ['digest', 'input', 'sent', 'usage', 'origin'])
def test_does_not_render_unverified_input_or_external_receipts(tmp_path, tamper):
    fixtures = case_fixture(tmp_path)
    path = tmp_path/'b/D/90001-B-1.json'
    tape = json.loads(path.read_text('utf8'))
    if tamper == 'digest':
        tape['digest'] = 'wrong'
    elif tamper == 'input':
        tape['dialogue'][0]['input'] = 'mismatch'
    elif tamper == 'sent':
        tape['dialogue'][0]['tool_evidence'][0]['result']['sent'] = True
    elif tamper == 'usage':
        path = tmp_path/'b/candidate.json'
        tape = json.loads(path.read_text('utf8'))
        tape['catalog']['materials'][0]['usage_permission']['value'] = False
    else:
        tape['case']['origin'] = 'historical'
    write(path, tape)
    with pytest.raises(ValueError):
        build(tmp_path, fixtures, tmp_path)


def test_redacts_details_and_keeps_dates_readable():
    text = redact('2027-12-01 test@example.org +1 202 555 0133 LINE ID: traveler_1 sk-mockkey '
                  'wxid_customer https://example.com/private LINE_ID accountsecret 123.456.7890')
    assert '2027-12-01' in text
    assert all(word not in text for word in ('example', '0133', 'traveler', 'mockkey', 'customer', 'private', 'accountsecret', '7890'))



def test_d_batch_sorted_by_run_number_and_unrelated_folder_ignored(tmp_path):
    fixtures = case_fixture(tmp_path)
    shutil.copytree(tmp_path/'b', tmp_path/'d')
    shutil.copytree(tmp_path/'b', tmp_path/'external')
    folder = tmp_path/'d/D'
    tape = json.loads((folder/'90001-B-1.json').read_text('utf8'))
    for n in (10, 2):
        tape.update(repeat=n, label=f'90001-B-{n}')
        write(folder/(tape['label']+'.json'), tape)
    html = build(tmp_path, fixtures, tmp_path).read_text('utf8')
    data = json.loads(html.split('id="data" type="application/json">')[1].split('</script>')[0])
    runs = data['cases'][0]['runs']
    assert len(runs)==6
    assert [r['key'] for r in runs[-3:]]==['d/90001-B-1', 'd/90001-B-2', 'd/90001-B-10']


@pytest.mark.parametrize('tamper', ['review_digest', 'review_turn', 'invitation', 'clock', 'duplicate', 'pending'])
def test_fails_closed_for_inconsistent_review_or_turn(tmp_path, tamper):
    fixtures = case_fixture(tmp_path)
    notes = json.loads((tmp_path/'reviews.json').read_text('utf8'))
    review = notes['b/90001-B-1']
    p = tmp_path/'b/D/90001-B-1.json'
    tape = json.loads(p.read_text('utf8'))
    if tamper == 'review_digest':
        review['sha256'] = 'wrong'
    elif tamper == 'review_turn':
        review['turns']['s2'] = 'nonexistent timer'
    else:
        row=tape['dialogue'][0]
        if tamper == 'invitation':
            row['invitation_history']={'recorded_contact_invitations': [dict(delivery_confirmed=True)]}
        elif tamper == 'clock':
            tape['case']['turn_times']=['then','now']
            for f in (tmp_path/'b/manifest.json',tmp_path/'b/D/manifest.json'):
                write(f,{**json.loads(f.read_text('utf8')), 'cases':[tape['case']]})
        elif tamper == 'duplicate':
            tape['dialogue'].insert(1, row)
        else:
            tape['pending']={'stage':'silence_observation'}
        write(p,tape)
        review['sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
    write(tmp_path/'reviews.json', notes)
    with pytest.raises(ValueError):
        build(tmp_path, fixtures, tmp_path)


def test_masks_reviews_and_raw_text_but_preserves_identifiers():
    raw='微信號 tester_79 客人wxid_guest 我用@travelzz LINE ID testuser 密钥sk-example'
    data=history.display_text(dict(guest=raw, inputs=[raw],review=raw,origin=raw, digest='12345678'))
    assert data['digest']=='12345678'
    for v in ('tester','guest','travelzz','testuser','example'):
        assert v not in data['guest']+data['inputs'][0]+data['review']+data['origin']
        assert v not in metrics.render([],[],raw)
    assert '批次字母越靠后' in history.render({})


def test_missing_comparator_is_explicit_and_earlier_run_has_own_identity():
    case={'source_conversation_id':1674}
    prior=history.previous(case,{}, {})
    assert prior['kind']=='missing' and '第 14 轮' in prior['batch']
    earlier=dict(batch='B1 · 可用',turns=[dict(guest='hello',review='test',requests=[])])
    prior=history.previous(case,{}, {},earlier)
    assert 'B1' in prior['batch'] and prior['turns']==[dict(guest='hello')]
    assert 'review' in earlier['turns'][0]


def test_distinct_price_terms_display_separately():
    q=dict(amount=1250, currency='CNY', type='团', unit='group', dates=[], valid_from='2027-12-01')
    text=visible_item({'prices':[dict(q,party_min=2),dict(q,party_min=6)]})['card']
    assert text.count('1250')==2 and '至少 6 人' in text and '2027-12-01' in text



def test_metrics_count_only_current_job_receipts_and_unique_presentations(tmp_path,monkeypatch):
    case_fixture(tmp_path)
    p=tmp_path/'b/D/90001-B-1.json'
    run=json.loads(p.read_text('utf8'))
    snap=json.loads((tmp_path/'b/candidate.json').read_text('utf8'))
    turn,reply,timer=run['dialogue']
    turn.update(job_id=4,invitation_history={'recorded_contact_invitations':[
        dict(job_id=4,message_id=6),dict(job_id=4,message_id=6),dict(job_id=2,message_id=5)]})
    turn['tool_evidence'][0]['result']['complete']=True
    turn['tool_evidence'][1]['result']['complete']=True
    # The second turn requested an invitation, but there is no receipt for it.
    reply['tool_evidence']=[dict(name='present',arguments=dict(kind='contact_invitation'),
                                 result=dict(status='success'))]
    timer['tool_evidence']=[dict(name='present',arguments=dict(kind='recommendation'),
                                result=dict(status='error', presentation_id='nothing'))]
    write(p,run)
    monkeypatch.setattr(metrics,'rows',lambda path: [])
    monkeypatch.setattr(metrics,'by_turn',lambda *args:{})
    note=dict(summary='LINE ID: testuser',sha256=hashlib.sha256(p.read_bytes()).hexdigest(),grade='可用')
    a=metrics.verify_attempt(p,run['case'],snap,note)
    assert 'testuser' not in a['summary']
    assert a['metrics']['invites']==1 and a['metrics']['introductions']==1
    assert a['metrics']['evaluated']==1 and a['metrics']['proactive']==0
    assert metrics.aggregate([a])[0]['observed']==1
