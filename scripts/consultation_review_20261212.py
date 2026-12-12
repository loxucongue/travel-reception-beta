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
        invitations=set()
        for owner,raw in db.execute("select owner,payload from records where kind='contact_invitation'"):
            receipt=json.loads(raw)
            message=owned(receipt['message_id'],'message',owner)
            if (receipt['message_id'] in invitations or message['action']!='contact_invitation'
                    or message['job_id']!=receipt['job_id'] or message['release_id']!=receipt['release_id']
                    or receipt['delivery_confirmed'] or not message['content'].strip()):
                raise ValueError('Invitation receipt mismatch')
            invitations.add(receipt['message_id'])
            counts['invitations']+=1
            if message.get('source_receipt'):
                if message['source_receipt']['source_revision']!=receipt['source_revision']:
                    raise ValueError('Invitation and answer belong to different revisions')
                counts['invitation_with_source']+=1
        rows=db.execute("""select owner, payload from records where kind='message'
                           and (json_extract(payload,'$.action')='sourced_reply'
                           or json_extract(payload,'$.source_receipt') is not null)""")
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
                    if card.get('repeat_source_id'):
                        guest=owned(card['repeat_source_id'],'message',owner)
                        prior=owned(card['previous_presentation_id'],'presentation',owner)
                        if (guest['role']!='user' or prior['product_id']!=card['product_id']
                                or prior['source_revision']>=card['source_revision']):
                            raise ValueError('Invalid redisplay source')
                        counts['redisplay_with_guest_event']+=1
            counts.update(ref.get('fields',{}).keys())
    return dict(counts)


def trace(row):
    notes=[]
    for event in row.get('tool_evidence',[]):
        result=event['result']
        if event.get('name')!='present' or result.get('status')!='success':
            continue
        if result.get('already_presented'):
            notes.append('已有展示记录，本次未追加图文。')
        elif result.get('kind')=='reply' and result.get('turn_complete'):
            rendered=list(result.get('fields',{}))
            if result.get('quote_source_id'):
                rendered.append('报价明细')
            if result.get('calendar_source_id'):
                rendered.append('试算天数')
            notes.append('程序引用了 '+ '、'.join(rendered))
            if event['arguments'].get('repeat_source_id'):
                notes.append('本轮提供了客户要求重看的消息依据。')
            follow=event['arguments'].get('follow_up') or event['arguments'].get('invitation') or event['arguments'].get('customer_message')
            if follow:
                notes.append('模型另写的部分为「'+follow+'」')
    return '\n\n'.join([row_text(row),*notes])


def tape(run):
    return [(r['source_turn'],r['business_time'],r['input'])
            for r in run['dialogue'] if r.get('source_turn')]


def delivery(run):
    rows=run['dialogue']
    displays=Counter()
    for r in rows:
        for e in r['tool_evidence']:
            result=e['result']
            if e['name']!='present' or result.get('status')!='success':
                continue
            if result.get('already_presented'):
                displays['suppressed']+=1
            elif result.get('kind')=='introduction' and result.get('complete'):
                displays['introductions']+=1
            elif result.get('quote_source_id'):
                displays['quotes']+=1
    return dict(guest_turns=len(tape(run)),timers=len(rows)-len(tape(run)),
                quotes=displays['quotes'],introductions=displays['introductions'],
                suppressed=displays['suppressed'],
                invitations=sum(r.get('terminal_action')=='contact_invitation' for r in rows))


def comparison(before, after, notes):
    """Line up guest turns only. Timer decisions belong to their own branch."""
    cid=after['case']['id']
    out=[f'<h2>#{escape(cid)} · 同一句客户原话，改造前后怎么接</h2>']
    if notes.get(cid):
        out.append(box('整段复核',notes[cid]))
    def branch(run):
        groups={}
        for row in run['dialogue']:
            if row.get('source_turn'):
                turn=row['source_turn']
                groups[turn]=[]
            if groups:
                groups[turn].append(row)
        return groups
    def response(rows):
        parts=[]
        for r in rows:
            displays=delivery({'dialogue':[r]})
            if not r.get('source_turn'):
                parts.append('后续定时评估')
            if displays['introductions']:
                parts.append('已完成图文介绍')
            if displays['quotes']:
                parts.append('已展示报价明细')
            if displays['invitations']:
                parts.append('已记录联系方式邀请')
            parts.append(r.get('output') or ('选择等待' if r.get('terminal_action')=='wait' else '无对客文字'))
        return '\n\n'.join(parts)
    groups=branch(before),branch(after)
    for turn,_,text in tape(after):
        out.append(box(f'客户第 {turn} 轮',text))
        out.append('<section>'+box('改造前',response(groups[0][turn]))+
                   box('本轮最后候选',response(groups[1][turn]))+'</section>')
    return ''.join(out)


def build(*, continuity=False, guest=False):
    root=PRIVATE/'continuity-20261212' if continuity else ROOT
    if guest:
        root=PRIVATE/'guest-focus-20261212'
    cases = {c['source_conversation_id']:c for c in read(PRIVATE/'chat-quality-20261212/cases.json')}
    control = PRIVATE/'consultation-20261212/2/v1/D'
    if continuity:
        control=ROOT/'3/sales/D'
    if guest:
        control=PRIVATE/'continuity-20261212/3/guided/D'
    control_rows = {(r['case'],r['turn'],r['repeat']):r for r in map(read,control.glob('node-*.json'))}
    groups = {'改造前':control_rows}
    metrics = {}
    live_control=control if (guest or continuity) else PRIVATE/'consultation-20261212/2/continuous/D'
    lives = [('改造前',read(f)) for f in sorted(live_control.glob('*-B-*.json'))]
    paired={}
    def order(path):
        return ['sales','scope','guided'].index(path.parent.name) if continuity else str(path)
    for manifest_path in sorted(root.glob('*/*/manifest.json'),key=order):
        folder = manifest_path.parent
        if guest:
            label='本轮 · 客户原话与可选邀联'
        elif continuity:
            label={'sales':'改动一 · 展示记录与重复报价','scope':'改动二 · 历史资料范围与追问','guided':'改动三 · 适用条件及重新询价'}[folder.name]
        else:
            label = f'阶段 {folder.parent.name} · {folder.name}'
        manifest = read(manifest_path)
        if (guest or continuity) and (read(control/'catalog.json')!=read(folder/'D/catalog.json')
                           or read(control/'manifest.json')['model_spec']!=manifest['model_spec']):
            raise ValueError('Control catalogue or model changed')
        by_key = {}
        for path in (folder/'D').glob('node-*.json'):
            x=read(path)
            if (not x.get('source_order_verified') or x['release_digest']!=manifest['digest']
                    or x['status'] not in ('recorded','failed')):
                raise ValueError('Unverified or unfinished run '+path.name)
            key=x['case'],x['turn'],x['repeat']
            prior=control_rows.get(key) or next(obj for k,obj in control_rows.items() if k[:2]==key[:2])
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
            if continuity or guest:
                before=read(control/path.name)
                if (before['model_spec']!=run['model_spec'] or before['case']!=run['case']
                        or tape(before)!=tape(run) or not all(x['customer_tape_complete'] for x in (before,run))):
                    raise ValueError('Changed or incomplete customer tape')
                paired[label+' · #'+run['case']['id']]={'before':delivery(before),'after':delivery(run)}
            lives.append((label,run))
    out=['''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <title>顾问答复复核 · 12 月 12 日</title>
    <style>body{font:16px/1.65 system-ui;color:#162c3d;max-width:1260px;margin:32px auto;padding:0 18px;background:#f4f7fa}
    section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(310px,100%),1fr));gap:12px}
    article{background:white;padding:16px;border:1px solid #dbe4eb;border-radius:8px}
    h2{margin:36px 0 8px;border-top:2px solid #16716a;padding-top:12px}
    summary,b{color:#00675f}summary{cursor:pointer;padding:12px 0}p{white-space:pre-wrap;overflow-wrap:anywhere}</style>
    <h1>顾问答复复核</h1><p>内部脱敏资料 · 仅供开发复核。历史回答用于对照，事实以当前适用资料为准。固定节点使用相同客户输入和之前的原始对话。连续演练仅输入客户原话，后续指代可能与新答复不一致。未向真实客户发送。</p>''']
    assessment=root/'assessment.json'
    notes=read(assessment) if assessment.exists() else {}
    if notes:
        out.append('<h2>开发复核</h2><p>'+escape(notes['summary'])+'</p>')
    if continuity or guest:
        latest='guest' if guest else 'guided'
        for file in sorted((root/'3'/latest/'D').glob('*-B-*.json')):
            out.append(comparison(read(control/file.name),read(file),notes))
    if paired:
        if continuity:
            out.append('<p>改动一测试五个节点和两段连续会话。改动二、三单列复测结果，未在该版本重跑的节点不沿用先前结论。以下附同一历史输入的各次答复，展开可查看重复测试。</p>')
        metrics['paired_lifecycles']=paired
        out.append('<h2>同一客户消息序列的展示对照</h2>')
        for file,pair in paired.items():
            a,b=pair['before'],pair['after']
            out.append(box(file,
                f"客户发言 {b['guest_turns']} 轮。完整介绍 {a['introductions']} → {b['introductions']} 次，"
                f"报价展示 {a['quotes']} → {b['quotes']} 次，定时评估 {a['timers']} → {b['timers']} 次，邀联记录 {a['invitations']} → {b['invitations']} 次。"
                "次数只反映工具记录，是否合适需对照下方完整对话。"))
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
    (root/'dialogue.html').write_text(''.join(out)+'</html>','utf8')
    receipts={p.parent.name:audit_receipts(p) for p in root.glob('*/replays.db')}
    (root/'receipts.json').write_text(json.dumps(receipts,indent=2),'utf8')
    (root/'metrics.json').write_text(json.dumps(metrics,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(metrics,ensure_ascii=False))


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--continuity',action='store_true')
    group.add_argument('--guest',action='store_true')
    build(**vars(parser.parse_args()))
