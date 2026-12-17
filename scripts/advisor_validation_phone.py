"""Build a local-only, reviewed messenger comparison. No model or network requests."""
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import re
from scripts.advisor_quality_cycle import ROOT, read, require, hashed
from scripts.advisor_validation import HISTORY
from scripts.advisor_validation_ledger import WORK, CAPS
from scripts.advisor_validation_review import reviews_for
from scripts.advisor_integrity_checks_view import (
    WORK as EARLIER, MODES, attempt, attempt_paths, batch_folders, checked_note,
    redact, validate_dialogue, verified_batch,
)
from scripts.advisor_replay_matrix import code_fingerprint
from scripts.advisor_coaching_coverage import rows as requests, by_turn
from scripts.replay_chat import resolved_rows, stamp
from scripts.tibet_compare_20261216 import history

NAMES = {1674:'火车进藏 · 日期更正',1813:'西藏全览 · 包团费用',870:'桃花珠峰 · 朋友考虑',
         1908:'误点与停止联系',1535:'桃花九日 · 不上珠峰',1276:'北京 · 指定酒店',
         1468:'冬游 · 暂不加好友',1658:'江南独旅 · 想放松',1979:'顾虑价格 · 想多找朋友',
         1594:'走路不便 · 行程强度'}
PHASE = dict(integrated='顾问实答',baseline='改造前',facts='事实复测',repair='原问题复核',sales='服务复测',full='完整回归')
ROOT_OUT=WORK/'report'
REPORT=ROOT_OUT/'顾问实答对照-20261217.html'


def mask(value):
    return re.sub(r'(?i)testguest\d+', '〔已隐藏〕', redact(str(value)))


def public_text(item):
    if 'text' in item:
        return {'text':mask(item['text'])}
    if 'card' in item:
        # Formatting only on report-generated price excerpts. Never touch the reply.
        card=re.sub(r'(?<![0-9])(\d+)–\1 人',r'\1 人',mask(item['card']))
        return {'card':re.sub(r' · (?=\d{4}-\d{2}-\d{2} 至 )','\n',card)}
    return {k:item[k] for k in ('image','missing') if k in item}


@lru_cache(maxsize=24)
def source(folder):
    manifest, _, materials = verified_batch(folder)
    return read(folder/'candidate.json'), materials, code_fingerprint(folder, manifest)


def previously(case):
    """Use precisely the latest earlier trial for this input, even if incomplete."""
    cid = case['source_conversation_id']
    notes = read(EARLIER/'reviews.json')
    for folder in reversed(batch_folders(EARLIER)):
        for path in reversed(attempt_paths(folder)):
            if int(path.name.split('-')[0])!=cid:
                continue
            tape=read(path)
            key=folder.name+'/'+path.stem
            if tape['case']!=case:
                continue
            validate_dialogue(tape,case,key)
            review=checked_note(notes.get(key),hashed(path),key,tape)
            require(review, 'Earlier run missing signed review')
            return dict(path=path, evidence=review, key=key, sha256=hashed(path))


def milestones(row):
    events = []
    if any(r.get('message_id') and r.get('job_id') and r['job_id']==row.get('job_id')
           for r in (row.get('invitation_history') or {}).get('recorded_contact_invitations', [])):
        events.append('系统记为邀联')
    for op in row.get('tool_evidence', []):
        r = op.get('result') or {}
        if r.get('status')!='success':
            continue
        if op['name']=='present' and not r.get('already_presented'):
            if r.get('kind')=='introduction' and r.get('items'):
                count = sum(i['kind']=='material' for i in r['items'])
                events.append(f'介绍{"完成" if r.get("complete") else "部分完成"} · {count} 张图')
            if r.get('kind')=='contact_receipt':
                events.append('已接收资料')
            if r.get('presentation_id') and r.get('quote_source_id'):
                events.append('报价工具回执')
        if (op['name']=='update_communication' and op['arguments'].get('field')=='proactive_permission'
                and op['arguments'].get('value')=='declined'):
            events.append('已停联')
        if op['name']=='update_trip' and op['arguments'].get('request_review'):
            events.append('登记待核')
    return list(dict.fromkeys(events))


def supporting_facts(row):
    """A separate evidence panel, never rendered as if it were guest-visible chat."""
    facts=[]
    for op in row.get('tool_evidence', []):
        if op.get('name')!='quote':
            continue
        result=op.get('result') or {}
        if not result.get('quote_record_id'):
            continue
        for k in ('included','excluded'):
            part=(result.get('fare_coverage') or {}).get(k) or {}
            for f in part.get('facts',[]) if part.get('state')=='documented' else []:
                if (f.get('audience')=='customer' and f.get('status')=='approved'
                        and isinstance(f.get('value'),str) and not f.get('qualifying_fact_ids')
                        and not f.get('qualifying_facts') and not f.get('qualifier_fact_ids')):
                    facts.append(mask(f['value']))
    return list(dict.fromkeys(facts))


def checked_basis(row, known):
    """Display the actual material available by each turn. A query never proves delivery."""
    items=[]
    for op in row.get('tool_evidence', []):
        result=op.get('result') or {}
        if result.get('status')!='success':
            continue
        if op.get('name')=='calculate_dates' and result.get('calendar_record_id'):
            if result.get('operation')=='transit_estimate':
                items.append('去程试算　{assumed_departure} 出发，按 {assumed_hours} 小时估算，'
                             '可能在 {earliest_local_date} 至 {latest_local_date} 抵达。'
                             '未验证实际班次、首日安排或回程。'.format(**result))
            elif result.get('operation')=='local_itinerary':
                items.append('日历试算　{start} 至 {end}，含首尾共 {inclusive_calendar_days} 天。'
                             '起点为工具入参，仍须比对客户原话。'.format(**result))
        if op.get('name')=='read_catalog':
            for obj in result.get('items', []):
                for f in obj.get('facts', []):
                    if (f.get('audience')!='customer' or f.get('status')!='approved'
                            or f.get('key')!='service_scope' or not f.get('evidence')
                            or f.get('qualifying_facts') or f.get('qualifier_fact_ids')
                            or not isinstance(f.get('value'),str)):
                        continue
                    name=obj.get('names',{}).get('zh') or obj.get('names',{}).get('en')
                    if name:
                        known[obj['id']]=mask('曾查阅　'+name+'\n'+f['value'])
    return list(dict.fromkeys([*map(mask,items),*known.values()]))


def branch(record, phase, images):
    path, review = record['path'], record['evidence']
    folder = path.parent.parent
    snap, materials, runtime = source(folder)
    require(hashed(path)==record['sha256'], 'Changed attempt')
    tape = read(path)
    require(tape['digest']==snap['digest'] and snap['model_spec']==tape['model_spec'], 'Version drift')
    detail = attempt(record['key'], tape, review, images, materials, ROOT/'data/blobs')
    calls = by_turn(tape,snap,requests(path.parent/'requests'/path.stem)) if detail['complete'] else {}
    known={}
    for turn, raw in zip(detail['turns'],resolved_rows(tape['dialogue']),strict=True):
        proofs = calls.get(turn['number'], [])
        perf = raw.get('metrics') or {}
        turn.update(items=[public_text(i) for i in turn['items']],guest=mask(turn['guest']),
                    note=mask(turn['note']),tags=milestones(raw),
                    tools=list(dict.fromkeys(op['name'] for op in raw['tool_evidence'])),
                    facts=supporting_facts(raw),basis=checked_basis(raw,known),
                    methods=list(dict.fromkeys(m for proof in proofs for m in proof['methods'])),
                    cases=list(dict.fromkeys(mask(p['illustration']) for p in proofs if p['illustration'])),
                    offers=list(dict.fromkeys(mask(p['service_offer']) for p in proofs if p.get('service_offer'))),
                    elapsed=perf.get('total_seconds'),effective=perf.get('first_effective_seconds'),
                    calls=len(proofs))
    missed = detail['interrupted']
    if isinstance(missed,int) and 1 <= missed <= len(tape['case']['turns']) and missed>detail['answered']:
        detail['turns'].append(dict(guest=mask(tape['case']['turns'][missed-1]),
                                    number=str(missed),at=stamp(tape['case']['turn_times'][missed-1]),
                                    items=[],event='本轮中断 · 未生成可核验的完整回复',status='中断'))
    label = folder.name.upper()
    if tape['repeat']>1:
        label += ' · 第'+str(tape['repeat'])+'次'
    detail.update(label=label, phase=phase, runtime=runtime[:10], summary=mask(review['summary']),
                  trace=record['sha256'][:12], critical=record.get('critical',review['grade']=='不可接受'))
    return detail


def original(case):
    log = history(case)
    users = log['actors']
    for t in log['turns']:
        t['items']=[public_text(i) for i in t['items']]
    n=users.get('agent',0)
    people=users.get('advisor',0)
    return dict(log, label='1.0 原对话', phase='历史',status='只读历史',
                summary=f'历史 AI {n} 条 · 推定人工 {people} 条。'
                        +('人工回复不计入 1.0 模型成绩。' if people else '')
                        +'历史附件只显示数量，历史价格与条款不作为现行依据。')


def collect(stages):
    trials = {}
    images = {}
    source.cache_clear()
    combined = tuple(stages)==('baseline','facts','repair','integrated')
    require(combined or tuple(stages) in [tuple(CAPS)[:i] for i in range(1,len(CAPS)+1)],
            'Only reviewed development phases in chronological order')
    last=None
    for stage in stages:
        for record in reviews_for(stage):
            last=(record['version'],record['runtime'])
            cid = record['cid']
            case = read(record['path'])['case']
            require(case==trials.setdefault(cid,dict(case=case,items=[]))['case'],'Input mismatch')
            trials[cid]['items'].append(branch(record,PHASE[stage],images))
    if combined and last:
        # Include the historical comparison group even if the expansion
        # gate is closed. Historical material is not a current reply.
        frozen=read(record['path'].parent/'manifest.json')
        for case in frozen['cases']:
            cid=case['source_conversation_id']
            if cid in HISTORY:
                require(trials.setdefault(cid,dict(case=case,items=[]))['case']==case,
                        'Different historical inputs')
    chats=[]
    for cid in [*HISTORY,*sorted(i for i in trials if i not in HISTORY)]:
        if cid not in trials:
            continue
        case=trials[cid]['case']
        options=trials[cid]['items'][::-1]
        real=case['group']=='calibration'
        if real:
            data=previously(case)
            if data:
                options.append(branch(data,'上批',images))
            options.append(original(case))
        chats.append(dict(id=cid,title=NAMES.get(cid,mask(case['review_focus'])), real=real,
                          mode=MODES[case['mode']], count=len(case['turns']), options=options))
    require(chats, 'No reviewed attempts')
    for c in chats:
        for o in c['options']:
            o['current']=bool(o.get('digest') and last[0].startswith(o['digest'])
                              and last[1].startswith(o['runtime']))
    if combined:
        # Never put an older success at the top when this customer has no
        # autonomous result on the current candidate.
        chats.sort(key=lambda c: not c['options'][0]['current'])
    newest = next(o['label'] for c in chats for o in c['options'] if o['current'])
    return dict(chats=chats,photos=images,newest=newest)


def render(data):
    # Reserve space before embedded images decode. Otherwise opening a late
    # turn can slide the reader back to an earlier message.
    if data.get('photos'):
        from base64 import b64decode
        from io import BytesIO
        from PIL import Image
        sizes={}
        for key, url in data['photos'].items():
            with Image.open(BytesIO(b64decode(url.split(',',1)[1],validate=True))) as im:
                sizes[key]=im.size
        data=dict(data,photo_sizes=sizes)
    payload=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    page=Path(__file__).with_suffix('.html').read_text('utf8')
    require(page.count('__LOCAL_DATA__')==1, 'Bad template marker')
    return page.replace('__LOCAL_DATA__',payload)


if __name__=='__main__':
    import sys
    data=collect(sys.argv[1:])
    output=render(data)
    ROOT_OUT.mkdir(exist_ok=True)
    if 'integrated' in sys.argv:
        REPORT=ROOT_OUT/('顾问自主实答-'+data['newest'].split(' ')[0]+'.html')
    REPORT.write_text(output,encoding='utf8')
    print(len(data['chats']),len(data['photos']),REPORT.stat().st_size,hashed(REPORT))
