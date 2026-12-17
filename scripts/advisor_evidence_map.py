"""Build the local audit view from actual release inputs, outcomes and source notes.

Never score a reply just because an applicable skill was loaded. A method hit is
a link to a trace where the method was visible, not a feature test result.
"""
from collections import Counter, defaultdict
from html import escape
import json
import re

from scripts.advisor_coaching_coverage import by_turn, rows as wires
from scripts.advisor_feedback_audit import audit, STATES
from scripts.advisor_quality_cycle import ROOT, read, require
from scripts.advisor_validation import HISTORY
from scripts.advisor_validation_brief import metrics, trial_row
from scripts.advisor_validation_ledger import WORK
from scripts.advisor_validation_review import reviews_for
from scripts.advisor_validation_phone import mask, ROOT_OUT


def dispositions():
    doc = ROOT/'docs/advisor-feedback-disposition-20261217.md'
    links = {}
    for line in doc.read_text('utf8').splitlines():
        if re.match(r'^\| F\d{3}\b', line):
            _, title, current, proposed, _ = [v.strip() for v in line.split('|')]
            key = title[:4]
            require(key not in links, 'Repeated disposition')
            links[key] = proposed
    return links


def exposure(rows, snapshot):
    methods = Counter()
    events = defaultdict(set)
    requests = duplicates = scheduled = 0
    for row in rows:
        if not row['observed']:
            continue
        path = row['path']
        tape = read(path)
        observed = wires(path.parent/'requests'/path.stem)
        calls = by_turn(tape, snapshot, observed)
        steps = [turn for turn, group in calls.items() for _ in group]
        for turn, record in zip(steps, observed, strict=True):
            requests += 1
            key = (row['cid'], turn)
            scheduled += turn.startswith('s')
            text = record['body']['messages'][0]['content']
            active = json.loads(text.split('\nRuntime context (data,', 1)[0].splitlines()[-1])
            seen = set()
            for item in active:
                mid = item['method_id']
                scope = snapshot['config']['scoped_methods'].get(mid, {})
                domain = tuple(sorted(item.get('entity_ids', []))) if scope.get('entity_ids') else ()
                if (mid, domain) in seen:
                    duplicates += 1
                seen.add((mid,domain))
                methods[mid] += 1
                if mid in snapshot['config']['scoped_methods']:
                    events['r.' + mid].add(key)
                elif mid in snapshot['config']['skills']:
                    events['s.' + mid].add(key)
        guest = timer = 0
        for action in tape['dialogue']:
            if 'input' in action:
                guest += 1
                turn = str(guest)
            else:
                timer += 1
                turn = f's{timer}'
            for call in action.get('tool_evidence', []):
                if call['result'].get('status') == 'success':
                    events['t.' + call['name']].add((row['cid'],turn))
    return events, dict(requests=requests, scheduled=scheduled, duplicate_methods=duplicates, methods=methods)


def checked(batch):
    directory = WORK/'integrated'/batch
    snapshot = read(directory/'candidate.json')
    evidence = read(directory/'bindings.json')
    rows = audit(snapshot)
    require(snapshot['digest']==evidence['snapshot'] and not any(r['missing'] for r in rows)
            and len(rows)==evidence['feedback']==142, 'Configuration mismatch')
    attempts = [r for r in reviews_for('integrated') if r['path'].parent==directory/'D']
    require(attempts and all(r['version']==snapshot['digest'] for r in attempts), 'Wrong version')
    events, stats = exposure(attempts, snapshot)
    real = [r for r in attempts if r['historical']]
    observed = {r['cid'] for r in real if r['observed']}
    stat = dict(candidate=snapshot['digest'],runtime=attempts[0]['runtime'],**stats,
                historical=metrics(real), fixtures=metrics([r for r in attempts if not r['historical']]),
                missing_history=[cid for cid in HISTORY if cid not in observed],
                results=[trial_row(r) for r in attempts])
    return rows, events, stat


def evidence_page(batch, rows, events, stats):
    notes = dispositions()
    direct = {r['id'] for r in rows if all(k.split('.')[0] in {'m','p','s','r','t','w','identity'}
                                           for k in r['bindings'])}
    require(direct==notes.keys(), 'Review earlier general assignments')
    group = Counter(r['state'] for r in rows)
    buttons = ''.join(f'<option value="{s}">{label} · {group[s]}</option>' for s,label in STATES.items())
    cards = []
    for row in rows:
        key = row['id']
        mark = key in notes
        evidence = []
        for ref in row['bindings']:
            matches = sorted(events.get(ref, ()))
            desc = ('读取到方法' if ref.startswith(('r.','s.')) else '操作成功') if matches else '配置可定位'
            examples = '　'.join(f'<a href="顾问自主实答-{batch.upper()}.html#{cid}/{turn if turn.isdigit() else 1}/{batch.upper()}">#{cid} · {turn}</a>'
                                  for cid,turn in matches[:3])
            evidence.append(f'<li><code>{escape(ref)}</code> · {desc}　{examples}</li>')
        note = f'<p><b>原专项复核建议</b>　{escape(notes[key])}</p>' if mark else ''
        cards.append(f'''<article id="{key}" data-state="{row['state']}" data-general="{int(mark)}">
        <small>{key}　{escape(row['category'])}　{STATES[row['state']]}　{'共用配置专项' if mark else ''}</small>
        <h3>{escape(mask(row['title']))}</h3>
        <p>{escape(mask(row['desired']))}</p><p><b>2.0 做法</b>　{escape(row['method'])}</p>
        <details><summary>验证方法与依据</summary><p>{escape(row['check'])}</p>{note}
        <ul>{''.join(evidence)}</ul><small>消息序号 {escape(str(row['source_indices']))} · {row['sha'][:12]}</small>
        </details></article>''')
    return f'''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>接待经验复核 · {batch.upper()}</title><style>
    *{{box-sizing:border-box}}body{{font:16px/1.65 "Microsoft YaHei",sans-serif;color:#143333;background:#f4f7f6;margin:0}}
    main{{max-width:940px;margin:auto;padding:16px}}article{{padding:20px;background:white;margin:12px auto;border-radius:14px}}
    h1{{font-size:25px;margin:0}}small,summary,a,b{{color:#066a61}}h3,p{{margin:6px 0}}code{{overflow-wrap:anywhere}}
    summary,label,select{{cursor:pointer}}nav{{display:flex;flex-wrap:wrap;gap:10px;position:sticky;top:0;background:#f4f7f6;padding:10px 0;align-items:center}}
    input,select{{max-width:100%;font:inherit;border:1px solid #acbfbb;padding:6px;border-radius:6px}}
    @media(max-width:580px){{nav{{position:static}}ul{{padding-left:12px}}article{{padding:14px}}}}
    </style><main><small>CHINA2GO　/　候选 {batch.upper()} · {stats['candidate'][:12]}</small>
    <h1>1.0 业务经验在 2.0 的去向</h1>
    <p>本版已完整核对 {stats['requests']} 次模型输入，其中定时评估 {stats['scheduled']} 次。
    链接只说明该方法确实出现或工具成功执行，不代表这条反馈已经解决。数字为客户轮次，s 表示定时评估，点击定时记录从该段开头查看。</p>
    <nav><input id="q" type="search" placeholder="搜索原反馈、做法或编号">
    <select id="scope"><option value="">全部处置</option>{buttons}</select>
    <label><input type="checkbox" id="only"> 仅看 50 项共用配置</label><b id="total"></b></nav>
    {''.join(cards)}</main><script>
    const by=id=>document.getElementById(id);
    function filter(){{
      let count=0;
      for(const a of document.querySelectorAll('article')){{
        a.hidden=!a.textContent.toLowerCase().includes(by('q').value.trim().toLowerCase())
        ||(by('scope').value && a.dataset.state!==by('scope').value)
        ||(by('only').checked && a.dataset.general!=='1');
        if(!a.hidden)count++;
      }}
      by('total').textContent=count+' 项';
    }}
    document.addEventListener('input',filter);filter()
    </script></html>'''


if __name__=='__main__':
    import sys
    batch = sys.argv[1]
    rows, events, stats = checked(batch)
    page = evidence_page(batch, rows, events, stats)
    ROOT_OUT.mkdir(exist_ok=True)
    (ROOT_OUT/f'接待经验复核-{batch.upper()}.html').write_text(page,encoding='utf8')
    (WORK/'integrated'/batch/'observed.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf8')
    print(stats['historical'], stats['fixtures'],stats['duplicate_methods'])
