"""Local-only field-method comparison, generated with python -m scripts.advisor_transfer_view.

Uses the actual pinned prefix for each node. Full comparisons use the prior
continuous Flash pass, including #1979's subsequent incomplete timer. Optional
点评.json follows advisor_dialogue_view. No caller-selected input paths.
"""
from hashlib import sha256
import json

from scripts import advisor_dialogue_view as view, advisor_focus_view as focus
from scripts.advisor_coaching_coverage import checked_input, rows
from scripts.advisor_dialogue_nodes import PAIRS, PAIRS_DIGEST, REVIEWED, REVIEWED_PAIRS
from scripts.advisor_transfer_trial import DIGEST, FOLDER, NODES, TAPES, WORK
from scripts.advisor_transfer_recover import INTERRUPTED, recovered

# Last full development run per guest. Never auto-pick a previous run by mtime.
PRIOR = {
    870: '0e19aaf60c92dcb58fb5aeada8e71f85afa6a3ff1b9589afb1298e44e0ac00fa',
    1468: '5a792e4530e688c40ac2bb779eaf5e7a20bde17f66ad7747ada780adf53f825e',
    1594: '27b8043d2584f5eaae8b9f600630b7338f87f46cc49e4232581d43cbe5535ecd',
    1658: '6aa1dae2b107598538b90d6604cdad034622c85a751379d93ecede54c1fc556f',
    1979: '1283087b6c1a5062ead522f697e7aca9bef0510e23d3e32b86bca0fd4a2192d4',
}


def candidate(path, expected):
    snapshot = view.load(view.private(path))
    if (snapshot['digest'] != expected or snapshot['trial_only'] is not True
            or snapshot['model_spec']['model'] != 'deepseek-flash'
            or view.digest({k: v for k, v in snapshot.items() if k != 'digest'}) != expected):
        raise ValueError('Unverified Flash candidate')
    return snapshot


def prefix(cid, cache, images):
    source = view.private(TAPES[cid])
    expected = REVIEWED_PAIRS.get(source, REVIEWED.get(source.stem))
    if not expected or sha256(source.read_bytes()).hexdigest() != expected:
        raise ValueError('Unverified node prefix')
    case = view.load(source)['case']
    if (case.get('held_out') is not False or case.get('privacy_review') != 'reviewed'
            or case['source_conversation_id'] != cid):
        raise ValueError('Only reviewed development histories')
    branch = view.make_branch(source, case, cache, images)
    if (branch['sha256'] != expected or branch['kind'] != 'full' or branch.get('failed')
            or branch['digest'] != (PAIRS_DIGEST if source in REVIEWED_PAIRS else view.PIN)):
        raise ValueError('Node prefix is incomplete or has changed')
    branch['batch'] = '固定节点前文 · ' + ('顾问示范对照' if source in REVIEWED_PAIRS else '早期顾问演练')
    return case, branch


def prior(cid, case, cache, images):
    if cid == 1979:
        folder = focus.WORK / 'flash/verified'
        snapshot = candidate(folder / 'candidate.json', PAIRS_DIGEST)
        replay = focus.continuous(view.private(folder / 'D/1979-B-1.json'), case, cache, images, snapshot, None)
        if not replay.get('tailStopped'):
            raise ValueError('Review the prior observation stop')
        replay['batch'] = '顾问聚焦复测 · 客户轮次完成，末次跟进中止'
    else:
        replay = view.make_branch(view.private(PAIRS / f'{cid}-B-1.json'), case, cache, images, 1)
        if replay['kind'] != 'full' or replay.get('failed'):
            raise ValueError('Prior full replay is incomplete')
        replay['batch'] = '顾问示范对照 · 连续演练'
    if replay['digest'] != PAIRS_DIGEST or replay['sha256'] != PRIOR[cid]:
        raise ValueError('Prior development history changed')
    return replay


def trace_examples(replay, snapshot, mode):
    """Only label examples present in the audited request, never imply uptake."""
    catalog = {e['id']: e['names'].get('zh', e['id']) for e in snapshot['catalog']['entities']}
    examples = {e['situation']: e for e in snapshot['config']['advisor_examples'] if e['mode'] == mode}
    for turn in replay['turns']:
        for request in turn.get('requests') or []:
            if not request['illustration']:
                continue
            example = examples[request['illustration']]
            scope = ['台湾市场'] if example.get('market') == 'tw' else []
            scope.extend(catalog[pid] for pid in example.get('product_ids', []))
            request['scope'] = ' · '.join(scope) or '销售咨询通用'
            evidence = example['evidence'][0]
            if evidence['source_id'] == 'advisor-field-practice-20261216.json':
                request['origin'] = view.redact(evidence['pointer'])


def node_result(path, case, before, snapshot, images, notes, keys):
    raw = view.private(path).read_bytes()
    run = json.loads(raw)
    cid, turn, variant = run['case'], run['turn'], run['variant']
    key = f'{cid}:{turn}:{variant}'
    if ((cid, turn, variant) not in NODES or key in keys
            or path.stem != f'{cid}-{turn}-{variant}'):
        raise ValueError('Unknown or duplicate fixed node')
    keys.add(key)
    folder = view.private(path.parent.parent / 'requests' / path.stem)
    if folder.is_dir():
        observed = [checked_input(item['body'], snapshot, case['mode']) for item in rows(folder)]
        if observed != run.get('requests'):
            raise ValueError('Node evidence drift')
    else:
        # Never infer model exposure from a configured skill or an absent wire.
        run.pop('requests', None)
    node = view.single(run, case, before, snapshot, images, notes.get(key))
    node['sha256'] = sha256(raw).hexdigest()
    trace_examples(node, snapshot, case['mode'])
    return node


def collect():
    flash = view.private(FOLDER)
    snapshot = candidate(flash / 'trial/candidate.json', DIGEST)
    note_file = view.private(WORK / '点评.json')
    notes = view.load(note_file) if note_file.is_file() else {}
    if set(notes) - {'summary', 'highlight', 'nodes', 'trial'}:
        raise ValueError('Unexpected review category')
    nodes, trials = {}, {}
    for path in sorted((flash / 'nodes').glob('*.json')):
        cid = int(path.stem.split('-')[0])
        nodes.setdefault(cid, []).append(path)
    for path in sorted((flash / 'trial/D').glob('*-B-*.json')):
        cid = int(path.stem.split('-')[0])
        if path.name != f'{cid}-B-1.json' or cid in trials:
            raise ValueError('Unknown or duplicate continuous replay')
        trials[cid] = view.private(recovered() if cid==INTERRUPTED else path)
    ids = nodes.keys() | trials.keys()
    if not ids or not ids <= TAPES.keys() or not ids <= PRIOR.keys():
        raise ValueError('Missing or unreviewed development runs')
    cache, images, keys, chats = {}, {}, set(), []
    for cid in sorted(ids, key=lambda n: (n != 870, n)):
        case, before = prefix(cid, cache, images)
        fixed = [node_result(path, case, before, snapshot, images, notes.get('nodes', {}), keys)
                 for path in nodes.get(cid, [])]
        title, anchor = view.TITLES[cid]
        if cid == 1979:
            anchor = 4
        fixed.sort(key=lambda n: (n['focus'] != anchor, n['focus'], view.VARIANTS.index(n['variant'])))
        chat = dict(id=cid, title=title, focus=anchor, inputs=list(map(view.redact, case['turns'])),
                    history=view.history(case), before=before, nodes=fixed, trial=None)
        if cid in trials:
            older = prior(cid, case, cache, images)
            trial = focus.continuous(trials[cid], case, cache, images, snapshot, notes.get('trial', {}).get(str(cid)))
            if cid==INTERRUPTED:
                trial['batch']='首次演练第 5 轮连接中断，当前展示同一版本独立重跑的完整对话。两段未拼接。'
            trace_examples(trial, snapshot, case['mode'])
            chat['trial'] = trial
            if not fixed:
                chat['before'] = older
            elif before['sha256'] != older['sha256']:
                chat['fullBefore'] = older
            else:
                before['batch'] = '顾问示范对照 · 固定节点前文与连续演练'
        chats.append(chat)
    if set(notes.get('nodes', {})) - keys or set(notes.get('trial', {})) - set(map(str, trials)):
        raise ValueError('No measured reply for a supplied review')
    return dict(release=snapshot['digest'], chats=chats, images=images,
                summary=view.redact(notes.get('summary', '')), highlight=view.redact(notes.get('highlight', '')))

def render(report):
    # Apply template changes only to authored HTML, never to a guest's text.
    page = focus.render({}).replace('id="data">{}</script>', 'id="data">/*DATA*/</script>')
    for old, new in [
        ('顾问对照 · China2Go', '销售顾问复测 · China2Go'),
        ('<h1>顾问对照</h1>', '<h1>销售顾问复测</h1>'),
        ("'1.0 原对话','2.0 上轮'", "'1.0 原对话','2.0 前次演练'"),
        ("'2.0 本轮'", "'2.0 本轮复测'"),
        ('i===1?\'历史演练\'', "i===1?(v.tailStopped?'末次跟进中止':fixed?'沿用此前前文':'历史演练')"),
        ('[chat.history,chat.before,current]', '[chat.history,baseline(),current]'),
        ("['上轮',chat.before]", "['前次演练',baseline()]"),
        ("add(d,'h3',label+' · #'+chat.id);", """add(d,'h3',label+' · #'+chat.id);
  if(v.batch)add(d,'p',v.batch,'muted');"""),
        ("function previous(){", """function baseline(){return fixed?chat.before:(chat.fullBefore||chat.before)}
function previous(){"""),
        ("add(box,'p','示范情境　'+r.illustration);", """if(r.scope)add(box,'p','使用范围　'+r.scope);
   if(r.origin)add(box,'p','历史取材　'+r.origin+' · 已改写','muted');
   add(box,'p','示范情境　'+r.illustration);"""),
        ("add(d,'p','黄底为开发点评。", """add(d,'p','固定节点中间列是该轮实际沿用的前文，连续演练中间列是上一批同一客户的独立演练，两者可能不同。开发样本也用于提炼部分顾问示范，不能当作独立盲验。');
 add(d,'p','黄底为开发点评。"""),
        ("c.id===1979", "c.id===870"),
    ]:
        if page.count(old) != 1:
            raise ValueError(f'Check the shared phone template for {old}')
        page = page.replace(old, new)
    if page.count('/*DATA*/') != 1:
        raise ValueError('Unexpected report slot')
    data = json.dumps(report, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    return page.replace('/*DATA*/', data)


def build():
    target = view.private(WORK / '顾问对照.html')
    if target.parent != WORK.resolve() or target.name != '顾问对照.html':
        raise ValueError('Unexpected output path')
    target.write_text(render(collect()), 'utf8')
    return target


if __name__ == '__main__':
    print(build())
