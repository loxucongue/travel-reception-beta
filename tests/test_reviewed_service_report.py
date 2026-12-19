"""Only synthetic phone replay data. No customer archive or network access required."""
import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from scripts import reviewed_service_report as report


def fixture(tmp_path, monkeypatch):
    monkeypatch.setattr(report, 'CASES', {870: '同行朋友在考虑'})
    archive = tmp_path / 'history.zip'
    clocks = ['2026-11-11T01:00:00Z', '2026-11-11T01:00:01Z']
    guests = [dict(role='客户', conversation_id=870, private=False, created_at=clock, content=msg)
              for clock, msg in zip(clocks, ['abc@example.org', '费用？'])]
    response = dict(role='AI', status='sent', conversation_id=870, private=False,
                    created_at=clocks[1], files='image', content='')
    events = [*guests, response, dict(response, content='internal note', private=True),
              dict(response, content='private failure', status='failed')]
    with zipfile.ZipFile(archive, 'w') as f:
        f.writestr('原始记录.jsonl', '\n'.join(map(json.dumps, events)))
    case = dict(turns=['abc@example.org\n费用？'], turn_times=clocks[1:], privacy_review='reviewed',
                group='calibration', held_out=False, source_conversation_id=870)
    raw = b'\xff\xd8\xffmock-photo'
    digest = hashlib.sha256(raw).hexdigest()
    (tmp_path/digest).write_bytes(raw)
    card = dict(material_ids=['poster'], reason='internal reason', display_items=[
        dict(kind='material', material_id='poster'), dict(kind='text', value='开头</script>')])
    presentation = dict(status='success', kind='recommendation', presentation_id='a', cards=[card])
    turn = dict(source_turn=1, input=case['turns'][0], output='答复', job_status='completed',
                tool_evidence=[dict(name='present', result=dict(status='invalid_arguments')),
                               dict(name='present', result=presentation)])
    timer = dict(job_status='completed', background_task=dict(purpose='value_followup'),
                 tool_evidence=[], terminal_action='wait')
    tape = dict(digest='fingerprint', case=case, dialogue=[turn, timer],
                customer_tape_complete=True, tail=dict(events=1))
    manifest = dict(digest='fingerprint', cases=[case])
    catalog = dict(materials=[dict(id='poster', status='approved', sha256=digest)])
    def save(stage):
        folder = tmp_path / 'flash' / stage / 'frozen' / 'D'
        folder.mkdir(parents=True, exist_ok=True)
        (folder.parent/'manifest.json').write_text(json.dumps(manifest), 'utf8')
        (folder/'catalog.json').write_text(json.dumps(catalog), 'utf8')
        (folder/'870-B-1.json').write_text(json.dumps(tape), 'utf8')
    save('verify10')
    return archive, save, tape


def test_private_phone_versions_mixed_media_and_missing_runs(tmp_path, monkeypatch):
    archive, save, tape = fixture(tmp_path, monkeypatch)
    def build():
        html = report.build(archive, {'verify10': {'870': '复核微信: abc12345'}},
                            tmp_path, tmp_path).read_text('utf8')
        for hidden in ('abc@example.org', 'internal note', 'private failure', 'internal reason',
                       'abc12345', '开头</script>'):
            assert hidden not in html
        return json.loads(html.split('id="source">')[1].split('</script>')[0])
    data = build()
    assert list(data['stages']) == ['control10', 'service10', 'verify10']
    assert len(data['images']) == 1
    thread, = data['threads']
    assert len(thread['historical']['events']) == 3
    assert thread['historical']['events'][2]['items'] == [dict(missing=True)]
    assert 'control10' not in thread['versions']
    version = thread['versions']['verify10']
    assert version['complete'] and version['note'].startswith('复核')
    reply, timer = version['events']
    assert '参数不合规' in reply['issues']
    assert list(reply['items'][0]) == ['image']
    assert reply['items'][1:] == [dict(text='开头</script>'), dict(text='答复')]
    assert timer['timer'] == '沉默跟进' and timer['event'].startswith('等待')
    tape.update(customer_tape_complete=False, tail=None,
                timing_audit=dict(gaps=[dict(after_turn=1,timing='before_first_result',gap_seconds=33.0)]))
    save('decision10')
    new = build()
    assert list(new['stages'])[-1] == 'decision10'
    assert not new['threads'][0]['versions']['decision10']['complete']
    warned, timed = new['threads'][0]['versions']['decision10']['events']
    assert '33.0' in warned['timing_warning'] and 'timing_warning' not in timed


def focus_fixture(tmp_path, monkeypatch):
    archive, save, tape = fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(report, 'CASES', {899: '尚未测 E 的客户', 870: '已记录部分 E 的客户'})
    groups = report.load_archive(archive)
    groups[899] = [dict(row, conversation_id=899) for row in groups[870]]
    case = tape['case']
    case.update(turns=['abc@example.org', '费用？'], turn_times=[x['created_at'] for x in groups[870][:2]])
    turn, timer = tape['dialogue']
    turn.update(input=case['turns'][0], tool_evidence=[])
    tape['dialogue'] = [turn, dict(turn, source_turn=2, input=case['turns'][1]), timer]
    for stage in ('control10', 'service10', 'verify10', 'decision10'):
        save(stage)
        folder = tmp_path / 'flash' / stage / 'frozen'
        manifest = report.load(folder / 'manifest.json')
        other = dict(case, source_conversation_id=899)
        manifest['cases'].append(other)
        (folder / 'manifest.json').write_text(json.dumps(manifest), encoding='utf8')
        (folder / 'D/899-B-1.json').write_text(json.dumps(dict(tape, case=other)), encoding='utf8')
    tape.update(customer_tape_complete=False, tail=None, dialogue=[dict(turn, output='E版第一轮')])
    return groups, save, tape


def test_focus_version_hidden_until_first_record_and_never_fills_gaps(tmp_path, monkeypatch):
    groups, save, tape = focus_fixture(tmp_path, monkeypatch)
    notes = {'decision10': {'870': 'D版点评'}, 'focus10': {'899': '不应展示未测点评'}}
    def collect():
        return report.collect(groups, tmp_path, tmp_path, notes)

    before = collect()
    assert list(before['stages']) == ['control10', 'service10', 'verify10', 'decision10']
    for thread in before['threads']:
        assert all(thread['versions'][stage]['complete'] for stage in before['stages'])
    save('focus10')
    partial = collect()
    assert list(partial['stages']) == [*before['stages'], 'focus10']
    assert partial['stages']['focus10'] == 'E · 问答衔接'
    missing, measured = partial['threads']
    assert 'focus10' not in missing['versions']
    assert missing == before['threads'][0]
    assert measured['historical'] == before['threads'][1]['historical']
    assert measured['versions']['decision10']['note'] == 'D版点评'
    version = measured['versions']['focus10']
    assert not version['complete'] and not version['note']
    assert version['recorded_turns'] == 1 and measured['turns'] == 2
    assert version['events'][0]['items'] == [{'text': 'E版第一轮'}]
    tape['dialogue'] = []
    save('focus10')
    assert collect() == before


def test_focus_switching_and_history_labels_in_browser(tmp_path, monkeypatch):
    playwright = pytest.importorskip('playwright.sync_api')
    groups, save, _ = focus_fixture(tmp_path, monkeypatch)
    save('focus10')
    data = report.collect(groups, tmp_path, tmp_path, {'decision10': {'870': 'D版点评'}})
    with playwright.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).is_file():
            pytest.skip('No local Chromium')
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={'width': 1280, 'height': 800}, offline=True)
        page.set_content(report.PAGE.replace('__DATA__', json.dumps(data)))
        old, current = page.locator('#old'), page.locator('#current')
        assert old.is_visible() and '1.0 线上存档' in old.inner_text()
        assert 'E版第一轮' not in old.inner_text()
        assert '已记录 1/2 轮' in current.inner_text()
        assert '未完成' in page.locator('#versions [aria-pressed=true]').inner_text()
        page.locator('#jumps button').last.click()
        assert '第 2 轮未测' in current.inner_text()
        page.get_by_role('button', name='D · 决策复测').click()
        assert 'D版点评' in page.locator('#note').inner_text()
        assert '2.0 演练' in current.inner_text() and 'E版第一轮' not in current.inner_text()
        page.get_by_role('button', name='E · 问答衔接 未完成').click()
        assert not page.locator('#note').inner_text()
        assert '第 2 轮未测' in current.inner_text()
        page.locator('#cases button').first.click()
        assert '此版本未测' in current.inner_text() and not current.locator('.bubble').count()
        assert '未测' in page.locator('#versions [aria-pressed=true]').inner_text()
        page.set_viewport_size({'width': 390, 'height': 800})
        page.locator('#versions .history').click()
        assert old.is_visible() and not current.is_visible()
        page.locator('#cases button').last.click()
        assert old.is_visible() and not current.is_visible()
        page.get_by_role('button', name='E · 问答衔接 未完成').click()
        assert 'E版第一轮' in current.inner_text() and not old.is_visible()
        assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
        browser.close()


@pytest.mark.parametrize('problem', ['private', 'changed', 'wrong_version', 'extra'])
def test_rejects_unverified_input_and_unreviewed_data(tmp_path, monkeypatch, problem):
    archive, save, tape = fixture(tmp_path, monkeypatch)
    if problem == 'private':
        tape['case']['privacy_review'] = 'pending'
    if problem == 'changed':
        tape['dialogue'][0]['input'] = 'new customer words'
    if problem == 'wrong_version':
        tape['digest'] = 'altered'
    if problem == 'extra':
        tape['dialogue'].append(tape['dialogue'][0])
    save('verify10')
    with pytest.raises(ValueError):
        report.build(archive, None, tmp_path, tmp_path)
    assert not (tmp_path/'顾问实测对照.html').exists()


def test_quote_card_coverage_uses_only_documented_public_facts():
    from scripts.reviewed_service_report import fares
    row = dict(status='approved',audience='customer',value='酒店早餐',qualifying_facts=[{'id':'scope'}])
    scope = dict(included=dict(state='documented',facts=[
        row, dict(row,audience='internal',value='private'), dict(row,status='draft',value='pending')]),
        excluded=dict(state='unknown',facts=[row]))
    assert fares(dict(fare_coverage=scope)) == []
    assert fares(dict(offers=[dict(currency='CNY',amount=25)],fare_coverage=scope)) == [
        'CNY 25', '包含 · 酒店早餐（需核对适用条件）']


def test_isolated_point_evidence_does_not_replace_failed_turn(tmp_path):
    tape = dict(digest='pin', dialogue=[dict(source_turn=5, input='question', output='failed')])
    folder = tmp_path/'flash'/'explain10'/'points'/'1'
    folder.mkdir(parents=True)
    check = dict(source_turn=5, input='question', output='sample@example.com', source='boundary10',
                 job_status='completed', digest='pin', history_verified=True,
                 metrics={'sent':False}, tool_evidence=[])
    path = folder/'result.json'
    path.write_text(json.dumps(check),'utf8')
    samples = report.point_checks(tmp_path,tape,5)['groups'][0]['samples']
    assert len(samples) == 1 and 'example.com' not in samples[0]
    assert tape['dialogue'][0]['output'] == 'failed'
    for change in [dict(input='changed'),dict(history_verified=False),dict(digest='other'),
                   dict(source_turn=4),dict(metrics={'sent':True})]:
        path.write_text(json.dumps({**check,**change}),'utf8')
        with pytest.raises(ValueError,match='Unverified point'):
            report.point_checks(tmp_path,tape,5)
