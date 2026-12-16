"""Local-only comparison with the previous paid 2.0 replay. No model calls.

Run python -m scripts.advisor_focus_view. Optional 点评.json follows advisor_dialogue_view.
"""
from hashlib import sha256
import json

from scripts import advisor_dialogue_view as view
from scripts.replay_chat import resolved_rows
from scripts.advisor_coaching_coverage import by_turn, checked_input, rows
from scripts.advisor_dialogue_nodes import PAIRS, PAIRS_DIGEST, REVIEWED_PAIRS

WORK = view.ROOT / 'private/advisor-focus-20261216'


def stopped_observation(tape, trial, snapshot, wires):
    """Account for a failed final timer without counting polls as multiple contacts."""
    dialogue = resolved_rows(tape['dialogue'])
    if not (tape.get('customer_tape_complete') and tape.get('failure') and dialogue
            and (tape.get('pending') or {}).get('stage') == 'silence_observation'):
        return
    last = dialogue[-1]
    if not (last.get('job_id') and last.get('job_status') == 'failed'
            and str(last.get('error')).startswith('BudgetExhausted:') and 'input' not in last
            and not last.get('output') and not trial['turns'][-1]['items']):
        return
    cut = next(i for i, row in enumerate(dialogue) if row.get('job_id') == last['job_id'])
    for row in dialogue[cut:-1]:
        if (row.get('job_id') != last['job_id'] or row['job_status'] != 'evaluation_pending'
                or 'input' in row or any(row.get(k) for k in
                    ('output', 'metrics', 'error', 'terminal_action', 'tool_evidence'))):
            raise ValueError('Unexpected activity during final observation')
    if len(dialogue) != len(trial['turns']) or not trial['turns'][-1].get('scheduled'):
        raise ValueError('Mismatch between observed and displayed turns')
    # Verify only the completed prefix. A captured request in the failed timer
    # can precede a denied reservation and is not evidence of a billed call.
    prefix = dialogue[:cut]
    n = sum(len((row.get('metrics') or {}).get('model_calls', [])) for row in prefix)
    if any(w['case'] != tape['label'] or w['turn'] != 'silence' for w in wires[n:]):
        raise ValueError('Unexpected requests after the guest conversation')
    evidence = by_turn(dict(tape, dialogue=prefix, failure=None, pending=None), snapshot, wires[:n])
    if list(evidence) != [t['key'] for t in trial['turns'][:cut]]:
        raise ValueError('Observation prefix mismatch')
    for turn in trial['turns'][:cut]:
        turn['requests'] = view.read_requests(evidence[turn['key']], snapshot, tape['case']['mode'])
    trial['scheduled'] = 1 + sum(bool(t.get('scheduled')) for t in trial['turns'][:cut])
    tail = trial['turns'][-1]
    tail.update(key='s' + str(trial['scheduled']), events=['末次跟进预算预留不足，任务中止，未发消息。'], requests=[])
    trial['turns'] = trial['turns'][:cut] + [tail]
    trial['tailStopped'] = True


def continuous(path, case, cache, images, snapshot, note):
    trial = view.make_branch(path, case, cache, images, 1)
    if trial['digest'] != snapshot['digest']:
        raise ValueError('Wrong continuous candidate')
    folder = view.private(path.parent / 'requests' / path.stem)
    if folder.is_dir() and trial['kind'] == 'full' and not trial.get('failed'):
        evidence = by_turn(view.load(path), snapshot, rows(folder))
        if set(evidence) != {t['key'] for t in trial['turns']}:
            raise ValueError('Unexpected request turn')
        for turn in trial['turns']:
            turn['requests'] = view.read_requests(evidence[turn['key']], snapshot, case['mode'])
    elif folder.is_dir() and trial.get('failed'):
        stopped_observation(view.load(path), trial, snapshot, rows(folder))
    if note:
        view.add_review(trial, note)
    return trial


def collect():
    flash = view.private(WORK / 'flash')
    snapshot = view.load(view.private(flash / 'verified/candidate.json'))
    if (snapshot['digest'] != PAIRS_DIGEST or not snapshot['trial_only'] or snapshot['model_spec']['model'] != 'deepseek-flash'
            or view.digest({k:v for k,v in snapshot.items() if k != 'digest'}) != snapshot['digest']):
        raise ValueError('Unverified trial candidate')
    path = view.private(WORK / '点评.json')
    notes = view.load(path) if path.is_file() else {}
    if set(notes) - {'summary', 'highlight', 'nodes', 'trial'}:
        raise ValueError('Unexpected note category')

    nodes, trials, keys = {}, {}, set()
    for path in sorted((flash / 'nodes').glob('*.json')):
        raw = view.private(path).read_bytes()
        run = json.loads(raw)
        key = f"{run['case']}:{run['turn']}:{run['variant']}"
        if key in keys:
            raise ValueError('Duplicate node')
        keys.add(key)
        nodes.setdefault(run['case'], []).append((path, run, key, sha256(raw).hexdigest()))
    for path in sorted((flash / 'verified/D').glob('*-B-*.json')):
        cid = int(path.stem.split('-')[0])
        if cid in trials:
            raise ValueError('Duplicate continuous replay')
        trials[cid] = view.private(path)
    if (not (nodes or trials) or set(notes.get('nodes', {})) - keys
            or set(notes.get('trial', {})) - set(map(str, trials))):
        raise ValueError('Missing run for report or review')

    cache, images, chats = {}, {}, []
    for cid in sorted(nodes.keys() | trials.keys(), key=lambda i: (i != 1979, i)):
        source = view.private(PAIRS / f'{cid}-B-1.json')
        if source not in REVIEWED_PAIRS:
            raise ValueError('Only reviewed local source conversations')
        case = view.load(source)['case']
        if (case.get('held_out') is not False or case.get('privacy_review') != 'reviewed'
                or case['source_conversation_id'] != cid):
            raise ValueError('Unexpected source case')
        before = view.make_branch(source, case, cache, images, 1)
        if (before['digest'] != PAIRS_DIGEST or before['sha256'] != REVIEWED_PAIRS[source]
                or before['kind'] != 'full' or before.get('failed')):
            raise ValueError('Previous paid replay changed or incomplete')
        fixed = []
        for path, run, key, checksum in nodes.get(cid, []):
            folder = view.private(flash / 'requests' / path.stem)
            if folder.is_dir():
                observed = [checked_input(item['body'], snapshot, case['mode']) for item in rows(folder)]
                if observed != run.get('requests'):
                    raise ValueError('Node evidence drift')
            node = view.single(run, case, before, snapshot, images, notes.get('nodes', {}).get(key))
            node['sha256'] = checksum
            fixed.append(node)
        trial = None
        if cid in trials:
            trial = continuous(trials[cid], case, cache, images, snapshot,
                               notes.get('trial', {}).get(str(cid)))
        title, focus = view.TITLES[cid]
        if cid == 1979:
            focus = 4
        fixed.sort(key=lambda n: (n['focus'] != focus, n['focus'], view.VARIANTS.index(n['variant'])))
        chats.append(dict(id=cid, title=title, focus=focus, inputs=list(map(view.redact, case['turns'])),
                          history=view.history(case), before=before, nodes=fixed, trial=trial))
    return dict(release=snapshot['digest'], chats=chats, images=images,
                summary=view.redact(notes.get('summary', '')), highlight=view.redact(notes.get('highlight', '')))


PREFIX = r"""
function previous(){
 const box=dialog('前情 · #'+chat.id+' · 上轮 2.0');
 add(box,'p','本次重放沿用以下历史接待。滚动查看更早的消息。','muted');
 let last;
 for(const t of chat.before.turns){
  if(t.anchor===at)break;
  if(t.scheduled)event(box,turnLabel(t));
  if(t.guest!=null){last=line(box,'guest',t.at,1);item(last,{text:t.guest})}
  if(t.items.length){
   const sender=line(box,t.who,t.at,1);t.items.forEach(x=>item(sender,x))
  }
  (t.events||[]).forEach(x=>event(box,x));
 }
 event(box,'前情结束 · 关闭后查看第 '+at+' 轮');
 if(last){last.style.scrollMarginTop='55px';last.scrollIntoView({block:'start'})}
}
"""


def render(report):
    # Reuse the shared, self-contained phone markup and its attribution and escaping.
    page = view.PAGE.replace('新版回复对照', '顾问对照').replace('改造前', '上轮').replace('改造后', '本轮')
    for old, new in [
        ('c.id===870', 'c.id===1979'),
        ("v.failed?'运行失败'", "v.tailStopped?'末次跟进中止':v.failed?'运行失败'"),
        ("(current.kind==='full'&&!current.failed?", "(current.tailStopped?'客户轮次已完成':current.kind==='full'&&!current.failed?"),
        ("setup(fixed&&(!trials||location.hash!=='#full'));", "setup(!trials||(nodeCount&&location.hash==='#fixed'));"),
        ('</style>', '#detail .head{position:sticky;top:0;background:white;padding:5px 0;z-index:1}</style>'),
        ('function jump(n,', PREFIX + 'function jump(n,'),
        ('  for(const o of options)', """  if(at>1)button(v,'看前情',previous,'previous');
  for(const o of options)"""),
        ('只复测这一轮，历史对话作参照。未生成后续回复。', '只重做这一轮。前情沿用上轮 2.0 的接待记录。'),
    ]:
        if page.count(old) != 1:
            raise ValueError('Review the updated phone template')
        page = page.replace(old, new)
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
