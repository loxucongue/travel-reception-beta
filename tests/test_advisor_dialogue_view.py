"""Only temporary synthetic fixtures. No model, existing conversation or browser required."""
from hashlib import sha256
import json

import pytest

from scripts import advisor_dialogue_view as view
from scripts import advisor_decisions_view_20261216 as baseline
from scripts.replay_chat import load


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf8')
    return sha256(path.read_bytes()).hexdigest()


def fixture_files(root):
    case = dict(
        source_conversation_id=870, mode='sales', privacy_review='reviewed', held_out=False,
        turns=['我想了解行程', '我和朋友先商量看看'], turn_times=['2026-12-01T01:15:00Z', '2026-12-02T07:02:00Z'])
    case['timeline'] = [
        dict(private=False, attribution='customer', direction='incoming', timestamp=case['turn_times'][0],
             text=case['turns'][0]),
        dict(private=True, attribution='ai', direction='outgoing', timestamp=case['turn_times'][0],
             text='PRIVATE_OPERATOR_NOTE'),
        dict(private=False, attribution='ai', direction='outgoing', timestamp=case['turn_times'][0],
             text='1.0 原回复'),
        dict(private=False, attribution='customer', direction='incoming', timestamp=case['turn_times'][1],
             text=case['turns'][1]),
        dict(private=False, attribution='ai', direction='outgoing', timestamp=case['turn_times'][1],
             text='1.0 收尾'),
    ]
    profile = {'model':'deepseek-flash'}
    after = dict(trial_only=True, model_spec=profile, catalog={'materials':[]})
    after['config'] = dict(advisor_examples=[
        dict(mode='sales',occasion='introduced',situation='已有图文，方便分享',contrast='仅有需要时',
             service_line='为您整理图片',sample='完整示范，不应出现'),
        dict(mode='sales',occasion='quoted',situation='按需读取比较案例',contrast='已有邀请时不再询问',sample='完整比较案例')])
    after['digest'] = view.digest(after)
    archive = root / 'private/before'
    work = root / 'private/check'
    flash = work / 'flash'
    write(flash / 'trial/candidate.json', after)
    rows = [dict(input=q, output='改造前回复', source_turn=i, business_time=at,
                 job_status='completed', tool_evidence=[], error=None)
            for i, (q,at) in enumerate(zip(case['turns'], case['turn_times'], strict=True), 1)]
    for folder, digest in [(archive,view.PIN), (flash/'trial',after['digest'])]:
        catalog = folder / 'D/catalog.json'
        checksum = write(catalog, after['catalog'])
        write(folder/'manifest.json', dict(cases=[case], digest=digest, model_spec=profile,
              files={catalog.relative_to(root).as_posix():checksum}))
        if folder != archive:
            rows[0]['output'] = '改造后开场'
            rows[1]['output'] = '改造后真实模型输出（测试数据）'
            rows.append(dict(job_id='s', terminal_action='wait', job_status='completed', tool_evidence=[]))
        fingerprint = write(folder / 'D/870-B-1.json', dict(
            digest=digest, case=case, repeat=1, arm='B', model_spec=profile, dialogue=rows,
            customer_tape_complete=True, tail=True))
        if folder == archive:
            original = fingerprint
    requests = [dict(automatic=['contact'], illustration='已有图文，方便分享', explicit=False,
                     ignored='PRIVATE_INPUT'), dict(automatic=[], illustration='按需读取比较案例', explicit=True)]
    for variant in view.VARIANTS:
        synthetic = None if variant == 'original' else dict(
            synthetic=True, role='assistant' if variant=='invited' else 'user',
            content='方便加 LINE 吗？' if variant=='invited' else '就在这聊吧')
        row = dict(rows[1], synthetic_branch=synthetic, new_invitations=0,
                   output='节点输出 '+variant+' 12345678901 </script>A')
        write(flash / f'nodes/{variant}.json', dict(case=870, turn=2, variant=variant, row=row,
            requests=requests, model=profile['model'], digest=after['digest'], source_sha256=original,
            seconds=8.5, cost_cny=.03))
    write(work/'点评.json', dict(summary='本轮摘要', highlight='优先看第5轮', nodes={'870:2:original':'节点复核'},
          trial={'870':{'summary':'整段复核','turns':{'2':'第二轮点评','s1':'定时点评'}}}))
    write(flash/'coverage.json', {'870':{'1':requests, '2':[], 's1':[requests[1]]}})
    return work, archive / 'D/870-B-1.json'


@pytest.fixture
def folder(tmp_path,monkeypatch):
    work, source = fixture_files(tmp_path)
    monkeypatch.setattr(view,'ROOT',tmp_path)
    monkeypatch.setattr(view,'WORK',work)
    monkeypatch.setattr(baseline,'ROOT',tmp_path)
    monkeypatch.setattr(view,'paths',lambda:[source])
    return work


def test_fixed_full_and_review_are_separate(folder):
    output = view.build()
    assert output.parent == folder
    html = output.read_text('utf8')
    assert 'PRIVATE_' not in html and '12345678901' not in html and '</script>A' not in html
    assert '1.0 原回复' in html and '改造前回复' in html
    assert '本轮摘要' in html and '优先看第5轮' in html
    assert '为您整理图片' in html and '完整示范，不应出现' not in html and '完整比较案例' in html
    chat, = view.collect()['chats']
    fixed, invited, declined = chat['nodes']
    assert fixed['turns'][0]['review']=='节点复核'
    assert not fixed['turns'][0].get('simulated')
    assert 'LINE' in invited['turns'][0]['simulated']
    assert declined['turns'][0]['simulated']=='就在这聊吧'
    assert fixed['turns'][0]['requests'][1]['explicit']
    assert chat['trial']['kind']=='full'
    assert chat['trial']['turns'][1]['review']=='第二轮点评'
    assert chat['trial']['turns'][-1]['review']=='定时点评'
    assert chat['trial']['turns'][-1]['requests'][0]['illustration']=='按需读取比较案例'


def test_nodes_available_before_full_replay(folder):
    for path in ['点评.json','flash/trial/D/870-B-1.json','flash/coverage.json']:
        (folder / path).unlink()
    chat, = view.collect()['chats']
    assert not chat['trial'] and chat['nodes'][0]['kind']=='node'
    assert view.build().is_file()


def test_failed_trials_and_nodes_are_never_full_success(folder):
    path = folder/'flash/trial/D/870-B-1.json'
    write(path, dict(load(path), failure='Private error log must stay out'))
    node = folder/'flash/nodes/original.json'
    run = load(node)
    run['row']['job_status']='failed'
    write(node, run)
    chat, = view.collect()['chats']
    assert chat['trial']['kind']=='partial'
    assert chat['nodes'][0]['failed']
    assert 'Private error log must stay out' not in view.build().read_text('utf8')


@pytest.mark.parametrize('mutation', [
    lambda v:v.update(digest='another'), lambda v:v.update(model='unknown'),
    lambda v:v.update(source_sha256='bad'), lambda v:v.update(turn=1),
    lambda v:v.update(variant='invented'), lambda v:v['row'].update(input='modified input'),
    lambda v:v['row'].update(synthetic_branch={'synthetic':True,'content':'changed history'}),
    lambda v:v['row'].update(new_invitations=1),lambda v:v['row'].update(metrics={'sent':True}),
    lambda v:v['requests'][0].update(explicit='false'),
    lambda v:v['requests'][0].update(illustration='wrong context'),
    lambda v:v['requests'][0].update(occasion='wrong occasion'),
])
def test_reject_wrong_node_or_evidence(folder,mutation):
    path = folder/'flash/nodes/original.json'
    node = load(path)
    mutation(node)
    write(path,node)
    with pytest.raises(ValueError):
        view.build()


def test_no_unknown_coverage_turn(folder):
    write(folder/'flash/coverage.json', {'870':{'s2':[]}})
    with pytest.raises(ValueError, match='request turn'):
        view.collect()


def test_revised_inputs_cannot_overwrite_first_run(folder):
    old = view.build()
    original = old.read_bytes()
    flash = folder/'flash'
    with pytest.raises(FileNotFoundError):
        view.build(revised=True)
    snapshot = load(flash/'trial/candidate.json')
    write(flash/'revised/candidate.json',snapshot)
    new = load(flash/'nodes/original.json')
    new['row']['output']='修订后的测试数据'
    write(flash/'revised-nodes/original.json',new)
    write(folder/'修订点评.json',dict(summary='修订点评'))
    revision = view.build(revised=True)
    html = revision.read_text('utf8')
    assert revision.name=='修订版回复对照.html' and old.read_bytes()==original
    assert '修订后的测试数据' in html and '修订点评' in html and '本轮摘要' not in html
    assert not view.collect(revised=True)['chats'][0]['trial']


def test_final_pair_is_separate_and_must_use_verified_full_coverage(folder, monkeypatch):
    from scripts import advisor_coaching_coverage as proof

    flash = folder / 'flash'
    snapshot = load(flash / 'trial/candidate.json')
    write(flash / 'pairs/candidate.json', snapshot)
    write(flash / 'pairs-nodes/original.json', load(flash / 'nodes/original.json'))
    write(folder / '对照点评.json', dict(summary='最新点评'))
    report = view.build(pairs=True)
    assert report.name == '顾问回复实测.html' and '最新点评' in report.read_text('utf8')
    with pytest.raises(ValueError):
        view.collect(pairs=True, revised=True)
    write(flash / 'pairs/D/870-B-1.json', load(flash / 'trial/D/870-B-1.json'))
    catalog = flash / 'pairs/D/catalog.json'
    checksum = write(catalog, snapshot['catalog'])
    manifest = load(flash / 'trial/manifest.json')
    manifest['files'] = {catalog.relative_to(view.ROOT).as_posix(): checksum}
    write(flash / 'pairs/manifest.json', manifest)
    coverage = load(flash / 'coverage.json')
    monkeypatch.setattr(proof, 'verify', lambda _: (coverage, {}))
    with pytest.raises(ValueError, match='Refresh trace'):
        view.collect(pairs=True)
    write(flash / 'pairs-coverage.json', coverage)
    assert view.collect(pairs=True)['chats'][0]['trial']
