"""Private 1.0 versus Flash review, with one independent tab per development run.

Run from the Beta root:
python -B -m scripts.ten_rehearsal_report <archive.zip> --notes private/ten19/notesG.json
Notes are indexed by run name, then decimal conversation ID. Never concatenate attempts.
"""
import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import zipfile

from scripts.production_archive_check import check_tape, guest, public_ai
from scripts.replay_chat import ROOT, load
from scripts.reviewed_service_report import HOME, PAGE, TOOL_MESSAGES, fares, redact, trial


WORK = ROOT / 'private/ten19'
TITLES = {1674: '火车进藏', 870: '朋友在考虑', 1813: '包团与留资', 1908: '误点后拒联',
          1535: '桃花与小费', 1276: '北京酒店', 1468: '冬游与拒联', 1658: '江南独旅',
          1979: '预算与同行', 1594: '长辈出行'}
BLOB_DIR = ROOT / 'data/blobs'
# E and other targeted diagnostics are not cohort versions.
COHORTS = ('ten19a', 'ten19b', 'ten19c', 'ten19d', 'ten19g')


def clock(raw):
    if not raw:
        return ''
    dt = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('Missing source timezone')
    return dt.astimezone(timezone(timedelta(hours=8))).strftime('%m月%d日 %H:%M:%S')


def inputs(archive, folder):
    """Only use reviewed development identities and the frozen, masked customer events."""
    proof = load(folder/'source-proof.json')
    for key, path in [('zip', archive), ('cases', folder/'cases.json'), ('messages', folder/'messages.json')]:
        if sha256(path.read_bytes()).hexdigest() != proof[key+'_sha256']:
            raise ValueError(f'Source hash differs: {key}')
    cases, messages = load(folder/'cases.json'), load(folder/'messages.json')
    ids = [case['source_conversation_id'] for case in cases]
    if ids != list(TITLES) or {str(i) for i in ids} != set(messages):
        raise ValueError('Wrong cohort')
    rows = {i: [] for i in ids}
    with zipfile.ZipFile(archive) as src:
        info, = [r for r in src.infolist() if r.filename == '原始记录.jsonl']
        if info.file_size > 256 * 1024**2:
            raise ValueError('Archive too large')
        with src.open(info) as f:
            for raw in f:
                if not raw.strip():
                    continue
                row = json.loads(raw.decode('utf-8-sig'))
                cid = row['conversation_id']
                if cid in rows and not row['private']:
                    rows[cid].append(row)
    for case in cases:
        cid = case['source_conversation_id']
        if (case.get('held_out') is not False or case.get('group') != 'calibration'
                or case.get('privacy_review') != 'reviewed'):
            raise ValueError('Only reviewed development tapes may be displayed')
        bubbles = messages[str(cid)]
        guests = [r for r in rows[cid] if guest(r)]
        for i, (item, part) in enumerate(zip(guests, bubbles, strict=True), 1):
            if (part['index'] != i or item['created_at'] != part['timestamp']
                    or (item['content'] != part['input']) != part['masked']
                    or part['masked'] != ([cid, i] in proof['masks'])):
                raise ValueError(f'Unverified guest event: #{cid}')
            # Do not render the source text, even briefly, when a mask was applied.
            item['content'] = part['input']
            item['turn'] = part['source_turn']
        if not check_tape(rows[cid], case):
            raise ValueError(f'Guest transcript differs: #{cid}')
    return cases, rows


def archived(rows, case):
    """Keep inferred advisor replies separate from proven AI output and skip all private notes."""
    events, by_turn, humans = [], defaultdict(list), 0
    for msg in rows:
        incoming = guest(msg)
        human = (msg['role'] == '真人（推断）' and not msg['private']
                 and msg.get('status') in ('read', 'delivered', 'sent'))
        if not (incoming or human or public_ai(msg)):
            continue
        event = dict(at=clock(msg['created_at']), items=[])
        if incoming:
            turn = msg['turn']
            if not by_turn[turn]:
                event['turn'] = turn
            by_turn[turn].append(dict(text=msg['content'], at=msg['created_at']))
            event['guest'] = redact(msg['content'])
        else:
            if msg.get('files'):
                event['items'].append({'missing': True})
            if msg.get('content'):
                event['items'].append({'text': redact(msg['content'])})
            if not event['items']:
                continue
            if human:
                humans += 1
                event['human'] = True
        events.append(event)
    if (list(by_turn) != list(range(1, len(case['turns']) + 1))
            or ['\n'.join(p['text'] for p in v) for v in by_turn.values()] != case['turns']):
        raise ValueError('Wrong turn grouping')
    return dict(events=events, complete=True, humans=humans), by_turn


# Report only the effect of an operation. Raw arguments, drafts, internal
# reasoning, resource IDs and customer details never enter the HTML payload.
TOOL_NAMES = {
    'read_catalog': '读取产品资料', 'search_catalog': '查找线路', 'compare_options': '比较方案',
    'calculate_dates': '计算日期', 'quote': '核算费用', 'load_skill': '读取顾问经验',
    'update_trip': '更新出行需求', 'update_communication': '更新沟通记录',
    'read_history': '查阅对话', 'revise_plan': '调整参考行程', 'check_plan': '核对行程',
    'present': '准备回复', 'wait': '等待', 'handoff': '交接', 'schedule': '安排跟进',
}
DISPLAY_NAMES = {
    'introduction': '图文介绍', 'reply': '答复', 'recommendation': '推荐卡', 'quote': '费用卡',
    'itinerary': '行程卡', 'comparison': '比较卡', 'contact_invitation': '邀联',
}


def tool_steps(record, seen):
    """Use positive receipts for visible results. A lookup is never itself a response."""
    steps = []
    for t in record.get('tool_evidence', []):
        name, result = t['name'], t.get('result') or {}
        status = result.get('status')
        label = TOOL_NAMES.get(name, '其他操作')
        if status != 'success':
            outcome = TOOL_MESSAGES.get(status, '无成功记录')
        elif name == 'present':
            label = DISPLAY_NAMES.get(result.get('kind'), '准备回复')
            pid, mid = result.get('presentation_id'), result.get('message_id')
            message = mid and mid == (record.get('metrics') or {}).get('message_id') and record.get('output')
            if result.get('already_presented') or (pid and pid in seen):
                outcome = '此前已展示，未重复'
            elif pid and result.get('displayed') is not False:
                seen.add(pid)
                outcome = '已展示部分内容' if result.get('complete') is False else '已展示'
            elif message:
                outcome = '文字已记录'
            else:
                outcome = '无新增展示记录'
        elif name == 'quote':
            outcome = '查得费用依据' if result.get('quote_kind') != 'unpriced' else '仍待核价'
        elif name == 'wait':
            outcome = '未追加消息'
        elif result.get('state_changed') is False and name in ('update_trip','update_communication'):
            outcome = '未修改'
        else:
            outcome = '操作成功'
        steps.append(label + ' · ' + outcome)
    return steps


def visible(record, seen):
    """Use committed messages and presentation receipts only, including partial ones."""
    metrics = record.get('metrics') or {}
    if metrics.get('sent'):
        raise ValueError('Live action in simulated tape')
    tools = []
    for tool in record.get('tool_evidence', []):
        result = tool.get('result') or {}
        if result.get('sent') or result.get('delivery_confirmed'):
            raise ValueError('Unexpected send or delivery')
        if tool['name'] == 'present' and result.get('status') == 'success':
            if not result.get('presentation_id') or result.get('displayed') is False:
                continue
            # Introduction slices already contain the shown items in display order.
            # In particular, shown_indices may start at 4 for an array of 2 items.
            if (result.get('kind') == 'introduction' and 'shown_indices' in result
                    and len(result['shown_indices']) != len(result['items'])):
                raise ValueError('Introduction receipt does not match its display slice')
        tools.append(tool)
    return dict(record, metrics=metrics, tool_evidence=tools, steps=tool_steps(record, seen),
                output=record.get('output') if metrics.get('message_id') else '')


def fold_pending(dialogue):
    """Move empty scheduling snapshots onto their actual outcome, keeping every clock."""
    pending, final = defaultdict(list), {}
    for i, row in enumerate(dialogue):
        job = row.get('job_id')
        if not job or 'input' in row:
            continue
        if row.get('job_status') != 'evaluation_pending':
            final[job] = i
        elif not any(row.get(k) for k in ('output','metrics','error','terminal_action','tool_evidence')):
            pending[job].append(i)
    skipped, details = set(), {}
    for job, indices in pending.items():
        # A still-unresolved series retains a single visible pending event.
        target = max(final.get(job, -1), indices[-1])
        details[target] = [clock(dialogue[i].get('business_time')) for i in indices]
        skipped.update(i for i in indices if i != target)
    for i, row in enumerate(dialogue):
        if i not in skipped:
            yield dict(row, deferred=details[i]) if i in details else row


def failure_count(rows, tail):
    """The same job can have both a dialogue failure and a follow-up tail receipt."""
    failed = {row.get('job_id') or ('dialogue', i)
              for i, row in enumerate(rows) if row.get('job_status') == 'failed'}
    failed.update(row.get('id') or row.get('job_id') or ('tail', i)
                  for i, row in enumerate(tail.get('jobs', [])) if row.get('status') == 'failed')
    return len(failed)


def unfold(tape, by_turn):
    """Expand interrupted, merged and completed jobs without duplicating the last guest bubble."""
    visible_rows, slots, n = [], [], 0
    partial = False
    seen = set()
    for row in fold_pending(tape['dialogue']):
        if 'input' not in row:
            visible_rows.append(visible(row, seen))
            slots.append(None)
            continue
        n += 1
        if n not in by_turn or row['source_turn'] != n or partial:
            raise ValueError('Input order differs')
        parts = by_turn[n]
        timed = row.get('arrival_mode') == 'timed'
        if timed:
            actual = [{'text': p['text'], 'at': p['at']} for p in row['parts']]
            if not actual or actual != parts[:len(actual)] or row.get('part_index',len(actual)) != len(actual):
                raise ValueError('Original bubble timing differs')
            partial = len(actual) < len(parts)
            parts = actual
        if row['input'] != '\n'.join(p['text'] for p in parts):
            raise ValueError('Customer text differs')
        previous = row.get('interrupted') or []
        keys = [e['part_index'] for e in previous]
        if keys != sorted(set(keys)) or any(not 1 <= k < len(parts) for k in keys) or (not timed and keys):
            raise ValueError('Invalid interrupt index')
        if any(p['source_turn'] != n or p['input'] != parts[p['part_index']-1]['text'] for p in previous):
            raise ValueError('Interrupted event belongs to a different turn')
        jobs = dict(zip(keys, previous))
        jobs[len(parts)] = row
        for i, part in enumerate(parts, 1):
            job = jobs.get(i)
            unit = visible(job, seen) if job else dict(job_status='completed', tool_evidence=[])
            visible_rows.append(dict(unit, input=part['text'], source_turn=n, business_time=part['at']))
            slots.append((i, len(parts), job is None, timed))
    if tape.get('customer_tape_complete') and (partial or n != len(by_turn)):
        raise ValueError('Incomplete customer input marked complete')
    return visible_rows, slots, n


def quote_excerpt(quote, language):
    """Mirror the public QuoteView status. An unpriced receipt has no amount."""
    en = language == 'en'
    flags = []
    comparison = quote.get('party_comparison') or {}
    if comparison.get('status') == 'insufficient_data':
        flags.append('A like-for-like comparison of adult fares needs further checks.' if en else
                     '相同条件下暂时无法比较各人数的单价。')
    if quote.get('quote_kind') == 'unpriced' or not any(quote.get(k) for k in
            ('offers', 'references', 'conditional_offers', 'conditional_references')):
        check = quote.get('departure_check') or {}
        if (check.get('status') == 'success' and check.get('departure') and check.get('evidence')
                and any(m.get('field') == 'unavailable_ranges' for m in check.get('matches', []))):
            flags.append(check['departure'] + (' · This tour does not operate on this date' if en else ' · 这条线路当天不开团'))
        elif quote:
            flags.append('No applicable quotation yet' if en else '尚无适用报价，仍需核实费用。')
        else:
            flags.append('本次记录缺少费用依据，无法还原费用卡。')
        return dict(gap=' '.join(flags))
    if (quote.get('party_context') or {}).get('query_scope') == 'reference':
        flags.append('独立条件示例，不能视为当前同行组合报价。')
    if comparison.get('status') in ('success', 'partial') and len(comparison.get('rows', [])) >= 2:
        flags.extend(f"{r['adults']} 位成人 · 每位 {comparison['currency']} {r['amount']}"
                     for r in comparison['rows'])
    label = ('参考费用' if quote.get('references') or quote.get('conditional_references')
             else '条件费用' if quote.get('conditional_offers') else '报价')
    return dict(prices=flags + fares(quote), price_label=label)


def receipts(rows):
    sources, published = {}, set()
    for row in rows:
        for tool in row['tool_evidence']:
            result = tool.get('result') or {}
            if tool['name'] == 'quote' and tool.get('record_id'):
                sources[tool['record_id']] = result
            pid = result.get('presentation_id')
            if (tool['name'] != 'present' or not pid or pid in published or
                    result.get('status') != 'success' or result.get('already_presented')):
                continue
            published.add(pid)
            if result.get('quote_source_id'):
                quote = result.get('quotation') or sources.get(result['quote_source_id'], {})
                yield quote_excerpt(quote, result.get('display_language'))


def recoveries(tape, path):
    """Bind reconnects to a frozen, side-effect-free failure. Do not merge attempts."""
    recovered = {}
    seen = set()
    for part in tape.get('arrival_log', []):
        old = part.get('failed_job_id')
        if not old:
            continue
        i = part['index']
        links = [link for link in tape.get('continuations', []) if link['after'] == i]
        jobs = [job for job in tape.get('failed_jobs', []) if job.get('id') == old]
        backup = path.with_suffix(f'.paused-{i}')
        if (len(links) != 1 or not backup.is_file()
                or sha256(backup.read_bytes()).hexdigest() != links[0]['sha256']
                or len(jobs) != 1 or jobs[0].get('kind') != 'reception'
                or old in seen or old == part['job_id'] or not part['job_id']):
            raise ValueError('Missing or inconsistent original failure record')
        previous = load(backup)
        row = previous['dialogue'][-1]
        log = previous['arrival_log']
        if (previous['digest'] != tape['digest'] or previous['case'] != tape['case']
                or previous['session_id'] != tape['session_id'] or len(log) != i
                or log[-1]['recorded_at'] != part['recorded_at'] or log[-1]['job_id'] != old
                or row['job_id'] != old or row['job_status'] != 'failed'
                or not (row['error'].startswith(('ConnectError:', 'ConnectTimeout:'))
                        or row['error']=='RemoteProtocolError: Server disconnected without sending a response.')
                or jobs[0].get('error') != row['error']
                or row.get('output') or (row.get('metrics') or {}).get('message_id')
                or any(t['name'] not in ('search_catalog','read_catalog') for t in row['tool_evidence'])):
            raise ValueError('Prior attempt does not match a read-only connection failure')
        recovered[i] = dict(job=part['job_id'], old=old, source_turn=row['source_turn'],
                            part_index=row['part_index'], steps=visible(row, set())['steps'])
        seen.add(old)
    return recovered


def version(tape, by_turn, materials, blobs, images, recovered=None):
    rows, slots, n = unfold(tape, by_turn)
    recovered = recovered or {}
    if set(recovered) != {part['index'] for part in tape.get('arrival_log', []) if part.get('failed_job_id')}:
        raise ValueError('Missing original connection failures')
    timed = tape.get('arrival_mode') == 'timed' or any(s and s[3] for s in slots)
    if tape.get('arrival_mode') == 'timed':
        log = tape['arrival_log']
        expected = [p['at'] for parts in by_turn.values() for p in parts]
        if ([(x['index'], x['recorded_at']) for x in log] != list(enumerate(expected[:len(log)],1))
                or len(log) < sum(s is not None for s in slots)
                or (tape.get('customer_tape_complete') and len(log) != len(expected))):
            raise ValueError('Inconsistent customer arrival log')
    data = trial(dict(tape, dialogue=rows, timing_audit=None), materials, blobs, images)
    gaps = {g['after_turn']: g for g in (tape.get('timing_audit') or {}).get('gaps', [])}
    cards = [item for event in data['events'] for item in event['items'] if 'prices' in item]
    for card, excerpt in zip(cards, receipts(rows), strict=True):
        card.clear()
        card.update(excerpt)
    hits, ordinal = [], 0
    for event, row, slot in zip(data['events'], rows, slots, strict=True):
        event['at'] = clock(row.get('business_time'))
        if row.get('steps'):
            event['steps'] = row['steps']
        if slot:
            index, count, merged, realtime = slot
            ordinal += 1
            event['ordinal'] = ordinal
            if ordinal in recovered:
                prior = recovered[ordinal]
                if (prior['job'] != row.get('job_id') or prior['source_turn'] != row['source_turn']
                        or prior['part_index'] != index):
                    raise ValueError('Resumed attempt differs from original source event')
                event['retry'] = dict(steps=prior['steps'],
                                      failure=f'第 {ordinal} 条消息首次接待连接失败，未展示回复')
            if realtime != timed:
                raise ValueError('Mixed chronological and sequential run')
            if count > 1:
                event['part'] = f'同组 {index}/{count}'
            if index > 1:
                event.pop('turn')
            if merged:
                event['event'] = '连续输入 · 与下一条一起处理'
            gap = gaps.get(row['source_turn'], {})
            if not timed and index == count and gap.get('timing') in ('before_first_result', 'possibly_interrupted'):
                event['timing_warning'] = f"下一条消息仅隔 {gap['gap_seconds']:.1f} 秒到达。这次按顺序回放，未模拟打断。"
        elif (row.get('background_task') or {}).get('kind') == 'summary':
            event.pop('timer', None)
            event['event'] = '更新会话摘要 · 未联系客户' if row.get('job_status') == 'completed' else '摘要任务未完成'
        if (row.get('metrics') or {}).get('held_for_advisor'):
            event['event'] = '等待人工接待 · 未追加回复'
        if row.get('job_status') == 'cancelled':
            reason = (row.get('metrics') or {}).get('reason')
            if reason == 'customer_superseded':
                event['event'] = ('客户新消息打断 · 已展示上方内容，旧任务停止' if event['items']
                                  else '客户新消息打断 · 旧任务没有展示内容')
                event['superseded'] = True
                if slot:
                    if row.get('requests') == 0 and not event['items']:
                        event['event'] = '新消息已到 · 旧任务未发起模型请求'
                    hits.append(row['source_turn'])
        if row.get('deferred'):
            event['deferred'] = row['deferred']
        if row.get('job_status') == 'evaluation_pending':
            event.pop('failure', None)
            event.pop('timer', None)
            event['event'] = '等待后续评估'
        elif row.get('job_status') == 'failed':
            kind = ('接待' if slot else '会话摘要' if (row.get('background_task') or {}).get('kind') == 'summary'
                    else '跟进')
            event['failure'] = kind + '任务失败'
            # Explain verified failure types, never embed a raw exception or model draft.
            error = row.get('error') or ''
            if isinstance(error, str):
                if error.startswith('BudgetExhausted: Model budget exhausted; no request sent'):
                    event['failure'] += ' · 本次请求因预算不足未发出'
                elif error.startswith('ModelUnavailable: Invalid tool envelope in message stream'):
                    event['failure'] += ' · 模型返回的工具调用格式无效'
        elif event.get('superseded'):
            event.pop('failure', None)
        queued = row.get('queue_seconds')
        if isinstance(queued, (int,float)) and queued >= .05:
            event['queue'] = round(queued,1)
        first = (row.get('metrics') or {}).get('first_effective_seconds')
        if isinstance(first,(int,float)) and 'seconds' in event and round(first,1) < event['seconds']:
            event['first'] = round(first,1)
    # Playback coverage and job success are separate. All customer inputs and
    # the observation window can be present even when a follow-up failed.
    recorded = sum(slot is not None for slot in slots)
    total = sum(len(parts) for parts in by_turn.values())
    if recorded < total:
        # A customer bubble may have arrived but not yet have an outcome. Missing
        # arrivals and missing outcomes are different, neither is a customer reply.
        arrived = len(tape.get('arrival_log', ())) if tape.get('arrival_mode') == 'timed' else recorded
        gaps = []
        if arrived > recorded:
            gaps.append(f'另有 {arrived-recorded} 条已到达，尚无执行记录')
        if total > arrived:
            span = f'第 {total} 条' if arrived+1 == total else f'第 {arrived+1} 至 {total} 条'
            gaps.append(f'{span}未进入本次回放')
        data['input_gap'] = f'客户消息已记录 {recorded}/{total} 条。' + '。'.join(gaps) + '。'
    data['inputs_complete'] = bool(tape.get('customer_tape_complete'))
    prior_jobs = [dict(job_id=x['old'], job_status='failed') for x in recovered.values()]
    data['failed'] = failure_count(rows + prior_jobs, tape.get('tail') or {})
    if recovered:
        data['reconnected'] = len(recovered)
    if tape.get('pending') or tape.get('failure'):
        data['complete'] = False
    data.update(recorded_turns=n, timed=timed, interruptions=hits)
    return data


def coverage(threads, stage):
    """Count every frozen conversation and incoming bubble. Coverage is not a quality score."""
    versions = [t['versions'][stage] for t in threads if stage in t['versions']]
    complete = sum(v['complete'] for v in versions)
    return dict(total=len(threads), complete=complete, partial=len(versions)-complete,
                missing=len(threads)-len(versions), failed=sum(v['failed'] for v in versions),
                reconnected=sum(v.get('reconnected', 0) for v in versions),
                reviewed=sum(bool(v['note']) for v in versions),
                recorded=sum('guest' in e for v in versions for e in v['events']),
                expected=sum('guest' in e for t in threads for e in t['historical']['events']))


def collect(archive, stages, notes, work, runs, blobs):
    cases, original = inputs(archive, work/'input')
    threads, parts, images, labels = {}, {}, {}, {}
    for case in cases:
        cid = case['source_conversation_id']
        history, parts[cid] = archived(original[cid], case)
        threads[cid] = dict(id=cid, title=TITLES[cid], turns=len(case['turns']),
                            historical=history, versions={})
    if not stages or len(set(stages)) != len(stages):
        raise ValueError('Specify separate, unique replay stages')
    for stage in stages:
        if stage not in COHORTS:
            raise ValueError('Only ten-session development runs may be displayed')
        folder = runs/stage/'frozen'
        manifest = load(folder/'manifest.json')
        if manifest['cases'] != cases or manifest['model_spec']['model'] != 'deepseek-flash':
            raise ValueError(f'Unexpected cohort or provider: {stage}')
        materials = {m['id']:m for m in load(folder/'D/catalog.json')['materials']}
        modes = set()
        for case in cases:
            cid = case['source_conversation_id']
            path = folder/'D'/f'{cid}-B-1.json'
            if not path.exists():
                continue
            tape = load(path)
            attempt = (tape.get('label') == path.stem if tape.get('arrival_mode') == 'timed' else
                       tape.get('arm') == 'B' and tape.get('repeat') == 1)
            if (tape['digest'] != manifest['digest'] or tape['model_spec'] != manifest['model_spec']
                    or tape['case'] != case or not attempt):
                raise ValueError(f'Mismatched attempt: {stage} #{cid}')
            info = version(tape, parts[cid], materials, blobs, images, recoveries(tape, path))
            if info['recorded_turns']:
                modes.add(info['timed'])
            info['note'] = redact(notes.get(stage, {}).get(str(cid), ''))
            threads[cid]['versions'][stage] = info
        if len(modes) > 1:
            raise ValueError(f'Mixed mode batch: {stage}')
        name = ('按到达时间' if True in modes else '顺序回放') if modes else '等待记录'
        labels[stage] = stage[-1].upper()+' · '+name
    cohort = list(threads.values())
    return dict(threads=cohort, stages=labels, images=images,
                coverage={stage:coverage(cohort, stage) for stage in stages})


def page(data):
    # Reuse the existing offline phone viewer and preserve its CSP and safe text insertion.
    # Fail loudly if the parent template changes an extension point.
    style = """
@media(min-width:861px){#cases{grid-template-columns:repeat(5,minmax(0,1fr))}}
#cases button{padding:9px 10px;gap:7px;font-size:14px}
#note .run{color:#486861;font-size:13px;margin:0 0 4px}
#note .run:only-child{margin:0}
#note .run{display:flex;align-items:center;flex-wrap:wrap;gap:4px 8px}
#note .run .compare{display:flex;gap:3px;margin-left:auto;padding:2px;border-radius:9px;background:#e3ece8}
#note .run .compare button{margin:0;background:transparent;color:#395b55;border-radius:7px}
#note .run .compare button[aria-pressed=true]{background:white;color:var(--teal);font-weight:700}
#cases .pending-run{background:#eef0f0;color:#586465;font-size:11px;padding:1px 5px;border-radius:12px;white-space:nowrap;margin-left:auto}
#old[data-status=failed] h2::before{background:#ba4126}
@media(max-width:680px){#note .run .compare{display:none}}
#cases .failed{background:#ffe6dd;color:#983321;font-size:11px;padding:1px 6px;border-radius:12px;margin-left:auto;white-space:nowrap}
#note .failed{font-size:13px;background:#fff1eb;color:#882b21;padding:6px 10px;border-radius:8px;margin:6px 0}
#note .failed button{color:inherit;text-decoration:underline}
#current[data-status=failed] h2::before{background:#ba4126}
.log .pending{margin:5px auto;max-width:97%;background:#ffffffbd}
.log .pending p{font-variant-numeric:tabular-nums;white-space:pre-line}
.log .work{margin:6px auto;padding:4px 9px;background:#ffffff88;font-size:12px;color:#456259}
.log .work p{font-variant-numeric:tabular-nums}
.log .arrival{font-size:12px;color:#425f62;text-align:left;margin:7px 0 -3px 3px}
.log .interrupted{scroll-margin-top:10px}
.log .time+.time{display:block}
#note .run button{color:#754813;background:#fff1df;border-radius:10px;margin-left:7px;padding:4px 8px}
.human{color:#49557b;text-align:right;margin:9px 4px 0;font-size:12px}
.gap-card{font-size:13px;color:#754813;background:#fff6eb;border:1px solid #eed4b4;
 padding:9px 12px;border-radius:10px;max-width:88%;margin:6px 0 6px auto}
.gap-card b{display:block;font-size:12px;margin-bottom:4px}
.interrupted{color:#824e1d;background:#fff1df;padding:6px;border-radius:9px;margin:8px auto;font-size:12px;text-align:center}
@media(max-width:680px){
 #cases{grid-template-columns:repeat(2,minmax(0,1fr));gap:4px}
 #cases button{padding:6px 5px;font-size:12px;gap:5px}
 #versions button{font-size:12px;flex:1 1 0;min-width:0}
 #versions span{display:none}
 #note .run{font-size:12px}
 .phone h2 small{font-size:10px}
}
"""
    changes = [
        ('</style>', style + '</style>'),
        ('顾问实测对照', '十段接待对照'),
        ("for(const id of stages){", "for(const id of [...stages].reverse()){"),
        ("const stages=Object.keys(data.stages);", "const stages=Object.keys(data.stages);let compareD=false;"),
        ("const original=panel.id==='old';", "const original=v===selected.historical;"),
        ("phone($('old'),'1.0 · 历史对话',selected.historical);", """
 const leftD=compareD&&stage==='ten19g'&&data.stages.ten19d&&!historyMode;
 phone($('old'),leftD?'D · 上轮演练':'1.0 · 历史对话',leftD?selected.versions.ten19d:selected.historical);"""),
        ("if(row.guest)el(log,'div',row.guest,'bubble guest');", """
  if(row.part)el(log,'div',row.part,'arrival');
  if(row.guest){
      const guest=el(log,'div',row.guest,'bubble guest');
      if(row.ordinal)guest.dataset.guest=row.ordinal;
  }
  if(row.retry){
    const block=el(log,'div',null,'problem failed-job prior-failure');
    el(block,'b',row.retry.failure);
    for(const step of row.retry.steps)el(block,'div',step);
    el(log,'div','同一条客户消息重新接待 · 以下为接续记录','mark clock');
  }"""),
        ('按公开展示记录还原图文和回复，', '按演练展示记录还原图文和回复。折叠的处理过程仅供复核，工具查询成功不会计为对客展示。'),
        ("if(row.timing_warning)", """if(row.steps?.length){
    const d=el(log,'details',null,'work');
    el(d,'summary','查看处理过程 · '+row.steps.length+' 步');
    row.steps.forEach((step,i)=>el(d,'p',(i+1)+'　'+step));
  }
  if(row.timing_warning)"""),
        ('1.0 为线上历史公开消息，保留未标记失败的 AI 消息及客户原话。',
         '1.0 保留客户原话及未标记失败的公开回复。归档推断来自人工的回复另行标明，不能据此判断旧版模型表现。'),
        ('连续输入在 2.0 可能合并为同一轮。', '同一轮可能包含多条客户消息。两侧按原始消息时间定位，2.0 的轮耗时另列。'),
        ('橙色为定时评估，等待和取消不会计作回复。', '定时评估与新消息打断均有提示。等待、取消和未展示的草稿不计作回复。'),
        ("v.complete?'recorded':'partial'", "v.failed?'failed':v.complete?'recorded':'partial'"),
        ("el(b,'span',t.title);", """el(b,'span',t.title);
   const entry=t.versions[stage];
   if(!historyMode&&entry?.failed)el(b,'small','失败 '+entry.failed,'failed');
   else if(!historyMode&&!entry?.complete)el(b,'small',entry?'未完成':'未测','pending-run');"""),
        ("if(missing)notice.parentElement.scrollTop=0;", """if(missing){
     const log=notice.parentElement;
     if(log.querySelector('.input-gap'))log.scrollTop=log.scrollHeight;
     else log.scrollTop=0;
   }"""),
        ("if(v.through)", """if(!original&&v.input_gap)el(log,'div',v.input_gap,'problem input-gap');
 if(v.through)"""),
        ("if(row.old_card)", "if(row.human)el(log,'div','人工回复（归档推断）','human');\n  if(row.old_card)"),
        ("if(row.failure)el(log,'div',row.failure,'problem');", """
  if(row.deferred?.length){
    const d=el(log,'details',null,'pending');
    el(d,'summary','查看同一任务的 '+row.deferred.length+' 次等待记录');
    for(const at of row.deferred)el(d,'p',at+'　等待后续评估');
  }
  if(row.failure)el(log,'div',row.failure,'problem failed-job');"""),
        ("if(row.event)el(log,'div',row.event,'time')",
         """if(row.event){
    const notice=el(log,'div',row.event,row.superseded?'interrupted':'time');
    if(row.superseded&&row.ordinal)notice.dataset.interrupt=row.ordinal;
  }"""),
        ("else if(item.prices){", """else if(item.gap){
       const card=el(log,'div',null,'gap-card');el(card,'b','费用卡 · 未确定金额');card.append(item.gap);
    }else if(item.prices){"""),
        ("'查看报价卡摘录'", "'查看'+(item.price_label||'报价')+'卡摘录'"),
        ("if(row.seconds!=null)", "if(row.queue!=null)el(log,'div','排队 '+row.queue+' 秒','time');if(row.seconds!=null)"),
        ("'本轮 '+row.seconds+' 秒'", "(row.first!=null?'首个展示 '+row.first+' 秒 · ':'')+'处理 '+row.seconds+' 秒'"),
        ("if(!historyMode&&ver?.note)", """
 const totals=data.coverage[stage];
 const status=selected.historical.humans?' · 原对话含 '+selected.historical.humans+' 条推断人工回复':'';
 const stats=['完整回放 '+totals.complete+'/'+totals.total+' 段','客户消息 '+totals.recorded+'/'+totals.expected+' 条'];
 if(totals.partial)stats.push(totals.partial+' 段未完成');
 if(totals.missing)stats.push(totals.missing+' 段未测');
 if(totals.failed)stats.push('任务失败 '+totals.failed+' 次');
 if(totals.reconnected)stats.push('接续 '+totals.reconnected+' 次');
 stats.push('有点评 '+totals.reviewed+'/'+totals.total+' 段');
 const run=el(note,'div',historyMode?'1.0 历史公开记录'+status:
   data.stages[stage]+'　'+stats.join(' · ')+status,'run');
 if(!historyMode&&stage==='ten19g'&&data.stages.ten19d){
    const group=el(run,'div',null,'compare');
    btn(group,'对照 1.0',!compareD,()=>{compareD=false;render()});
    btn(group,'对照 D',compareD,()=>{compareD=true;render()});
 }
 if(!historyMode&&ver?.failed){
   const state=ver.complete?(ver.reconnected?'整段已回放，含接续重试':'整段已回放'):ver.inputs_complete?'客户输入已回放，跟进观察未完成':'回放未完成';
   const box=el(note,'div',state+' · '+ver.failed+' 个任务失败','failed');
   if(ver.events.some(e=>e.failure||e.retry)){
     const b=el(box,'button','定位失败记录');let index=0;
     b.onclick=()=>{
       const log=$('current').querySelector('.log'),items=log.querySelectorAll('.failed-job');
       const item=items[index++%items.length];
       log.scrollTop+=item.getBoundingClientRect().top-log.getBoundingClientRect().top-90;
     };
   }
 }
 if(!historyMode&&ver?.interruptions?.length){
   const list=ver.interruptions;
   const next=el(run,'button','定位打断 · '+list.length+' 次','jump-interrupt');
   let index=0;
   next.onclick=()=>{
     const log=$('current').querySelector('.log'),i=index++%list.length;
     jump(list[i]);
     const item=log.querySelectorAll('[data-interrupt]')[i];
     if(item)log.scrollTop+=item.getBoundingClientRect().top-log.getBoundingClientRect().top-log.clientHeight*.55;
     next.textContent='定位打断 · '+(i+1)+'/'+list.length;
   };
 }
 if(!historyMode&&ver?.note)"""),
    ]
    html = PAGE
    for old, new in changes:
        if old not in html:
            raise ValueError('Original phone template changed')
        html = html.replace(old, new)
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    return html.replace('__DATA__', payload)


def build(archive, stages=None, notes=None, work=WORK, runs=HOME/'flash', blobs=BLOB_DIR):
    if stages is None:
        stages = [s for s in COHORTS if (runs/s/'frozen/manifest.json').is_file()]
    stages = sorted(stages)
    previous = load(work/'notes.json') if (work/'notes.json').exists() else {}
    merged = {}
    for stage in stages:
        if stage not in COHORTS:
            raise ValueError('Only ten-session development runs may be displayed')
        note_file = work / ('notes' + stage[-1].upper() + '.json')
        saved = load(note_file).get(stage, {}) if note_file.is_file() else {}
        merged[stage] = {**previous.get(stage, {}), **saved, **(notes or {}).get(stage, {})}
    report = collect(archive, stages, merged, work, runs, blobs)
    path = work/('十段顾问实测对照-' + stages[-1][-1].upper() + '.html')
    path.write_text(page(report), encoding='utf8')
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--notes', type=Path)
    parser.add_argument('--stages', nargs='+', choices=COHORTS, default=COHORTS)
    args = parser.parse_args()
    print(build(args.archive, args.stages, load(args.notes) if args.notes else None))
