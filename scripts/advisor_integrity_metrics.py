"""Offline decision record. Development grades are bound to complete, immutable attempts."""
from collections import Counter
from hashlib import sha256
from html import escape
from math import ceil
from urllib.parse import quote
import json

from scripts.advisor_integrity_checks_view import (
    GRADES, WORK, attempt_paths, batch_folders, checked_note, customer_done,
    load, redact, validate_dialogue, verified_batch,
)
from scripts.advisor_coaching_coverage import by_turn, rows
from scripts.advisor_quality_cycle import cases
from scripts.advisor_replay_matrix import STYLE as MATRIX_STYLE, matrix, code_fingerprint, evidence_status
from scripts.replay_chat import resolved_rows


def percentile(samples,p):
    return round(sorted(samples)[max(ceil(p*len(samples))-1,0)],2) if samples else None


def verify_attempt(path,case,snap,note):
    raw=path.read_bytes()
    key=path.parent.parent.name+'/'+path.stem
    run=json.loads(raw)
    cid=case['source_conversation_id']
    if (run['case']!=case or case['held_out'] is not False or run['arm']!='B' or
            run['label']!=path.stem or type(run['repeat']) is not int or run['repeat'] < 1 or
            path.stem!=f'{cid}-B-{run["repeat"]}' or run['digest']!=snap['digest']
            or run['model_spec']!=snap['model_spec']):
        raise ValueError('Unexpected development attempt '+key)
    historical = case['group']=='calibration'
    failed=bool(run.get('failure'))
    validate_dialogue(run, case, key)
    note=checked_note(note,sha256(raw).hexdigest(),key,run)
    if not note:
        raise ValueError('Unreviewed '+key)
    dialogue=resolved_rows(run['dialogue'])
    metrics=Counter()
    metrics['interrupted']=int(failed)
    effective,finish=[],[]
    examples=Counter()
    if not failed:
        if not customer_done(run) or (historical and not run.get('tail')):
            raise ValueError('Incomplete '+key)
        wires=rows(path.parent/'requests'/path.stem)
        evidence=by_turn(run,snap,wires)
        metrics['requests']=len(wires)
        for events in evidence.values():
            for ev in events:
                if ev['illustration']:
                    examples[redact(ev['illustration'])]+=1
                metrics['explicit']+=int(ev['explicit'])
        metrics['illustrations']=sum(examples.values())
    invitations, presented=set(),set()
    for r in dialogue:
        data=r.get('metrics') or {}
        actions=r.get('tool_evidence') or []
        guest='input' in r
        if not guest:
            metrics['scheduled']+=1
        if r.get('job_status')!='completed':
            if r.get('job_status')=='cancelled':
                metrics['cancelled']+=1
            continue
        if guest:
            metrics['guest']+=1
            if data.get('total_seconds') is not None:
                finish.append(data['total_seconds'])
            if data.get('first_effective_seconds') is not None:
                effective.append(data['first_effective_seconds'])
        else:
            metrics['evaluated']+=1
        visible=bool(r.get('output'))
        # Invitations are receipts from this job, not inferred from a tool request
        # or borrowed from a prior turn. Keep the historical branch viewer in sync.
        for receipt in (r.get('invitation_history') or {}).get('recorded_contact_invitations') or []:
            if (receipt.get('message_id') and receipt.get('job_id')
                    and receipt['job_id']==r.get('job_id')):
                invitations.add(receipt['message_id'])
        for op in actions:
            res=op['result']
            metrics['tools']+=1
            metrics['invalid']+=int(res['status']=='invalid_arguments')
            if op['name']!='present' or res['status']!='success' or res.get('already_presented'):
                continue
            pid=res.get('presentation_id')
            if pid and pid in presented:
                continue
            if pid:
                presented.add(pid)
            visible |= bool(res.get('items') or res.get('cards') or pid and res.get('quote_source_id'))
            kind=res.get('kind') or op['arguments']['kind']
            if kind=='introduction' and res.get('complete') and res.get('items'):
                metrics['introductions']+=1
            if kind=='contact_receipt':
                metrics['receipt']+=1
        if not guest:
            metrics['proactive']+=int(visible)
    metrics['invites']=len(invitations)
    if historical and not failed:
        gaps=run.get('timing_audit',{}).get('gaps',[])
        metrics['gaps']=len(gaps)
        metrics['overlap']=sum(g['timing']=='before_first_result' for g in gaps)
    return dict(key=key,cohort=path.parent.parent.name,cid=cid,mode=case['mode'],version=run['digest'],
                title=str(cid) if historical else redact(case['review_focus']),historical=historical,
                observed=not failed and bool(run.get('tail')),grade=note['grade'],summary=note['summary'],
                metrics=dict(metrics),examples=dict(examples),first=effective,finish=finish)


def aggregate(attempts):
    results=[]
    for cohort in sorted({a['cohort'] for a in attempts}):
        for historical in (True,False):
            subset=[a for a in attempts if a['cohort']==cohort and a['historical']==historical]
            if not subset:
                continue
            totals=Counter()
            for a in subset:
                if a['grade']!='中断':
                    totals.update(a['metrics'])
            grades=Counter(a['grade'] for a in subset)
            stats=dict(cohort=cohort, historical=historical, attempts=len(subset),
                       cases=len({a['cid'] for a in subset}),grades=dict(grades),
                       interrupted=grades['中断'],observed=sum(a['observed'] for a in subset),
                       totals=dict(totals),example_count=len({e for a in subset for e in a['examples']}))
            for field in ('first','finish'):
                samples=[t for a in subset if a['grade']!='中断' for t in a[field]]
                stats[field]=dict(n=len(samples),p50=percentile(samples,.5),p95=percentile(samples,.95))
            results.append(stats)
    return results


STYLE = """body{background:#f6f6f1;color:#183139;font:16px/1.65 system-ui;margin:auto;padding:4vw;max-width:1090px}
h1{font-size:clamp(24px,5vw,40px);line-height:1.2;margin:10px 0}section{margin-top:28px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(290px,100%),1fr));gap:12px}
a{text-decoration:none;color:#0d675d}small,summary{color:#53686b}b{font-weight:650}
.card{padding:16px;background:white;border:1px solid #e2e7e1;border-radius:14px;display:block;overflow-wrap:anywhere}
.card:hover{border-color:#168070}article{border-left:3px solid #d56746;background:#fff0e6;padding:12px 18px}
.card p{margin:.5rem 0;color:#19353c;font-size:15px}nav a{margin:0 14px 0 0;white-space:nowrap;line-height:2.2}
strong{float:right;color:#346b62}.warn{color:#ad442c}h2{margin-bottom:0}main{margin-top:28px}"""


def coverage(attempts):
    """Show who actually ran, avoiding pooled pass rates across changing versions."""
    history = [a for a in attempts if a['historical']]
    if not history:
        return ''
    complete = [a for a in history if a['observed'] and a['grade']!='中断']
    guests = len({a['cid'] for a in history})
    turns = sum(a['metrics'].get('guest',0) for a in history)
    full_turns = sum(a['metrics'].get('guest',0) for a in complete)
    examples = {e for a in complete for e in a['examples']}
    observed = sum(a['metrics'].get('requests',0) for a in complete)
    illustrations = sum(a['metrics'].get('illustrations',0) for a in complete)
    return (f'<p><b>{guests} 位历史客户</b>　/　{len(history)} 次演练　/　{len(complete)} 次含完整尾段'
            f'　/　{turns} 个已完成客户轮次</p>'
            f'<details><summary>如何读这份报告</summary><p>客户轮包括中断前的成功问答。'
            f'下方分版统计只计含完整尾段的 {full_turns} 轮。在这部分的 {observed} 次模型请求中，'
            f'{illustrations} 次附有示范，实际出现 {len(examples)} 种。点开新版对话中的「模型输入」可以查看具体示范。</p>'
            '<p>对照页保留相同客户输入，不能重现客户听到不同答复后的真实反应。'
            '先核对事实与执行，再看沟通时机。措辞可不同，条件价、时间、联系权限和核实进度必须准确。'
            '中断时只展示真实取得的记录。不同批次的成绩不能拼成一份过关结果。</p></details>')


def render(attempts,groups,summary):
    doc=['<!doctype html><html lang="zh"><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width,initial-scale=1">',
         '<title>China2Go · 咨询复核</title><style>'+STYLE+MATRIX_STYLE+'</style>',
         '<small>CHINA2GO　 /　接待 2.0　 /　隔离演练</small><h1>一次咨询，从开场看到最后</h1>',
         '<article>'+escape(redact(summary))+'</article><nav><a href="本轮顾问对照.html">查看三栏对话 ↗</a>',
         ('<a href="专项反例.html">查看设计场景 ↗</a>' if any(not a['historical'] for a in attempts) else '')+'</nav>',
         coverage(attempts),matrix(attempts),
         '<p>点击卡片查看脱敏原文。1.0 为历史对话。2.0 重放原客户输入，客户没有看到演练结果。旧版与新版配置可能不同，无法对照的记录另有说明。定时器使用模拟时钟。</p>',
         '<p>每次尝试单独点评。重跑沿用同一组输入，中断不拼接、不计入完成数。以下各批次样本有交叉，不能相加作为独立客户数或转化率。</p>']
    for g in sorted(groups,key=lambda x:(x['cohort'],x['historical']),reverse=True):
        values=[a for a in attempts if a['historical']==g['historical'] and a['cohort']==g['cohort']]
        name='历史客户' if g['historical'] else '设计专项'
        counts='　'.join(f'{key} {g["grades"][key]}' for key in GRADES if g['grades'].get(key))
        d=g['totals']
        extra = sum(a['metrics'].get('guest',0) for a in values if a['grade']=='中断')
        partial = f'另有 {extra} 轮来自中断前的问答，可在下方单独查看。' if extra else ''
        doc.extend([f'<section><h2>{g["cohort"].upper()} 版 · {name} {g["cases"]} 组</h2>',
                    f'<small>配置 {values[0]["version"][:10]} · 代码 {values[0].get("code","")[:10]}　/　共 {g["attempts"]} 次尝试　/　其中 {g["observed"]} 次含沉默尾段　/　{counts}</small>',
                    f'<p>仅统计客户轮及尾段都完成的演练，共 {d.get("guest",0)} 个客户轮次、{d.get("evaluated",0)} 次定时评估、{d.get("requests",0)} 次模型请求。'
                    f'其中定时评估产生 {d.get("proactive",0)} 次可见回复。共记录 {d.get("invites",0)} 次邀请、{d.get("introductions",0)} 次完整介绍。'
                    f'{d.get("illustrations",0)} 次请求含示范。{partial}</p>',
                    '<div class="grid">'])
        for a in sorted(values,key=lambda a:GRADES.index(a['grade']),reverse=True):
            key=a['key']
            label,anchor=key.split('/')
            if g['historical']:
                url='本轮顾问对照.html#'+quote(key,safe='/')
                title='#'+a['title']
            else:
                url='专项反例.html#'+quote(key,safe='/')
                title=str(a['cid']-90000)+' · '+a['title']
            grade=a['grade']
            risk='warn' if grade not in GRADES[:2] else ''
            label='含尾段' if a['observed'] else '未完成尾段' if grade=='中断' else '未测尾段'
            doc.append(f'<a class="card" href="{url}"><strong class="{risk}">{grade}</strong>'
                       f'<b>{escape(title)}</b><p>{escape(a["summary"])}</p>'
                       f'<small>第 {anchor.split("-")[-1]} 次 · {label}　查看对话 ↗</small></a>')
        doc.append('</div></section>')
    return ''.join(doc)+'</html>'


def build():
    reviews=load(WORK/'reviews.json')
    attempts=[]
    allowed={c['source_conversation_id']:c for c in cases()}
    for folder in batch_folders(WORK):
        manifest,_,_=verified_batch(folder)
        code=code_fingerprint(folder, manifest)
        population={c['source_conversation_id']:c for c in manifest['cases']}
        snap=load(folder/'candidate.json')
        for path in attempt_paths(folder):
            cid=int(path.stem.split('-')[0])
            if population[cid]!=allowed[cid]:
                raise ValueError('Only approved fixtures')
            key=folder.name+'/'+path.stem
            attempts.append(dict(verify_attempt(path,population[cid],snap,reviews[key]),code=code))
    if set(reviews)!={a['key'] for a in attempts}:
        raise ValueError('Unbound comments')
    groups=aggregate(attempts)
    (WORK/'metrics.json').write_text(json.dumps(dict(groups=groups,attempts=attempts,assessment=evidence_status(attempts)),
                                               ensure_ascii=False,indent=2),'utf8')
    summary=(WORK/'summary.txt').read_text('utf8').strip()
    (WORK/'咨询复核.html').write_text(render(attempts,groups,summary),'utf8')
    print(json.dumps(groups,ensure_ascii=False))


if __name__=='__main__':
    build()
