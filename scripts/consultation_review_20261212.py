"""Private transcript comparison. No calls to a model or any customer channel."""
from collections import Counter
from html import escape
import json
import sqlite3
from statistics import median

from scripts.chat_quality_report import (PRIVATE, REVIEWS, box, count, historical,
                                        read, row_text, same_input)

ROOT = PRIVATE/'source-reply-20261212'


def audit_receipts(path):
    """Reconcile committed objects. This cannot validate conversational judgement."""
    counts=Counter()
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
        def owned(key,kind,owner):
            row=db.execute('select payload from records where id=? and kind=? and owner=?',
                           (key,kind,owner)).fetchone()
            if row is None:
                raise ValueError('Receipt outside session or missing')
            return json.loads(row[0])
        rows=db.execute("""select owner, payload from records where kind='message'
                           and json_extract(payload,'$.action')='sourced_reply'""")
        for owner,raw in rows:
            msg=json.loads(raw)
            ref=msg['source_receipt']
            counts['messages']+=1
            if not msg['content'].strip():
                raise ValueError('Empty committed message')
            for key,tool,binding in [('quote_source_id','quote','quote_binding'),
                                     ('calendar_source_id','calculate_dates','calendar_binding')]:
                if key not in ref:
                    continue
                source=owned(ref[key],'tool',owner)
                if (source['name']!=tool or ref['release_digest']!=source['release_digest']
                        or ref['source_revision']!=source[binding]['source_revision']):
                    raise ValueError('Mismatched source version')
                counts[tool]+=1
                if tool=='quote':
                    card=owned(ref['presentation_id'],'presentation',owner)
                    if (card['quotation']!=source['result'] or card['quote_source_id']!=ref[key]
                            or card['product_id']!=ref['product_id'] or card['release_id']!=msg['release_id']
                            or card['display_language']!=ref['display_language'] or card['delivery_confirmed']):
                        raise ValueError('Mismatched quotation')
            counts.update(ref.get('fields',{}).keys())
    return dict(counts)


def trace(row):
    notes=[]
    for event in row.get('tool_evidence',[]):
        result=event['result']
        if event.get('name')!='present' or result.get('status')!='success':
            continue
        if result.get('kind')=='reply' and result.get('turn_complete'):
            rendered=list(result.get('fields',{}))
            if result.get('quote_source_id'):
                rendered.append('报价明细')
            if result.get('calendar_source_id'):
                rendered.append('试算天数')
            notes.append('程序引用了 '+ '、'.join(rendered))
            follow=event['arguments'].get('follow_up') or event['arguments'].get('customer_message')
            if follow:
                notes.append('模型另写的部分为「'+follow+'」')
    return '\n\n'.join([row_text(row),*notes])


def build():
    cases = {c['source_conversation_id']:c for c in read(PRIVATE/'chat-quality-20261212/cases.json')}
    control = PRIVATE/'consultation-20261212/2/v1/D'
    control_rows = {(r['case'],r['turn'],r['repeat']):r for r in map(read,control.glob('node-*.json'))}
    groups = {'改造前':control_rows}
    metrics = {}
    lives = [('改造前',read(f)) for f in sorted((PRIVATE/'consultation-20261212/2/continuous/D').glob('*-B-*.json'))]
    for manifest_path in sorted(ROOT.glob('*/*/manifest.json')):
        folder = manifest_path.parent
        label = f'阶段 {folder.parent.name} · {folder.name}'
        manifest = read(manifest_path)
        by_key = {}
        for path in (folder/'D').glob('node-*.json'):
            x=read(path)
            if (not x.get('source_order_verified') or x['release_digest']!=manifest['digest']
                    or x['status'] not in ('recorded','failed')):
                raise ValueError('Unverified or unfinished run '+path.name)
            key=x['case'],x['turn'],x['repeat']
            prior=next(obj for k,obj in control_rows.items() if k[:2]==key[:2])
            if not same_input(prior,x):
                raise ValueError('Changed historical source')
            by_key[key]=x
        groups[label]=by_key
        rows=[x['response'] for x in by_key.values() if x.get('response')]
        times=[row['metrics']['total_seconds'] for row in rows if row.get('metrics',{}).get('total_seconds')]
        metrics[label]={'distinct_nodes':len({k[:2] for k in by_key}),
            'attempts':dict(Counter(x['status'] for x in by_key.values())), 'format':count(rows),
            'duration_median_s_completed':round(median(times),1) if times else None,
            'tool_counts':dict(Counter(t['name'] for r in rows for t in r['tool_evidence']))}
        for path in sorted((folder/'D').glob('*-B-*.json')):
            run=read(path)
            if run['digest']!=manifest['digest'] or run.get('pending'):
                raise ValueError('Check lifecycle state')
            lives.append((label,run))
    out=['''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <title>顾问答复复核 · 12 月 12 日</title>
    <style>body{font:16px/1.65 system-ui;color:#162c3d;max-width:1260px;margin:32px auto;padding:0 18px;background:#f4f7fa}
    section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(310px,100%),1fr));gap:12px}
    article{background:white;padding:16px;border:1px solid #dbe4eb;border-radius:8px}
    h2{margin:36px 0 8px;border-top:2px solid #16716a;padding-top:12px}
    summary,b{color:#00675f}summary{cursor:pointer;padding:12px 0}p{white-space:pre-wrap;overflow-wrap:anywhere}</style>
    <h1>顾问答复复核</h1><p>内部脱敏资料 · 仅供开发复核。历史回答用于对照，事实以当前适用资料为准。固定节点使用相同客户输入和之前的原始对话。连续演练仅输入客户原话，后续指代可能与新答复不一致。未向真实客户发送。</p>''']
    assessment=ROOT/'assessment.json'
    notes=read(assessment) if assessment.exists() else {}
    if notes:
        out.append('<h2>开发复核</h2><p>'+escape(notes['summary'])+'</p>')
    tested={key[:2] for label,rows in groups.items() if label in metrics for key in rows}
    if tested-set(REVIEWS):
        raise ValueError('Missing criteria for one or more nodes')
    out.append('<p>'+' · '.join(f'<a href="#n{cid}-{t}">#{cid} 第 {t} 轮</a>'
                               for cid,t in sorted(tested))+'</p>')
    for (cid,t), note in REVIEWS.items():
        if (cid,t) not in tested:
            continue
        case=cases[cid]
        out.append(f'<h2 id="n{cid}-{t}">#{cid} · 第 {t} 轮</h2><p>{escape(note)}</p>')
        if note_text:=notes.get(f'{cid}-{t}'):
            out.append(box('复核意见',note_text))
        out.append('<section>'+box('客户',case['turns'][t-1])+box('同期公开答复 · 5 分钟内且在下次发言前',historical(case,t))+'</section>')
        def example(label,key,x):
            return box(label+f' · R{key[2]}',x.get('error') or trace(x['response']))
        additional=[]
        out.append('<section>')
        for label,rows in groups.items():
            for index,k in enumerate(sorted(key for key in rows if key[:2]==(cid,t))):
                (additional if index else out).append(example(label,k,rows[k]))
        out.append('</section>')
        if additional:
            out.append('<details><summary>查看重复测试及专项复测</summary><section>'+''.join(additional)+'</section></details>')
    for label,run in lives:
        status='输入已回放' if run.get('customer_tape_complete') else '未完成'
        out.append(f'<h2>连续演练 · {escape(label)} · {escape(run["label"])} · {status}</h2>')
        for row in run['dialogue']:
            out.append('<section>'+box('客户' if row.get('source_turn') else '后台任务',row.get('input') or '定时事件')+
                       box('2.0 演练',trace(row))+'</section>')
    (ROOT/'dialogue.html').write_text(''.join(out)+'</html>','utf8')
    receipts={p.parent.name:audit_receipts(p) for p in ROOT.glob('*/replays.db')}
    (ROOT/'receipts.json').write_text(json.dumps(receipts,indent=2),'utf8')
    (ROOT/'metrics.json').write_text(json.dumps(metrics,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(metrics,ensure_ascii=False))


if __name__ == '__main__':
    build()
