"""Private, offline review of four historical 1.0 conversations and frozen Flash replays."""
import argparse
import json
from collections import Counter
from pathlib import Path
import re

from scripts.production_archive_check import check_tape, guest, load_archive, public_ai
from scripts.replay_chat import ROOT, clean, load, replay, resolved_rows, stamp


HOME = ROOT / 'private' / 'field-guide-20261218'
CASES = {870: '同行朋友在考虑', 963: '年龄与费用', 899: '询价后再考虑', 1908: '误点与拒联'}
STAGES = dict(control10='A · 改造前', service10='B · 图文与服务',
              verify10='C · 顾问经验', decision10='D · 决策复测',
              focus10='E · 问答衔接', boundary10='F · 年龄复核')
TOOL_MESSAGES = {
    'invalid_arguments': '参数不合规', 'not_applicable': '当前不适用',
    'insufficient_data': '资料不足', 'failed': '执行失败', 'error': '执行异常',
    'timeout': '执行超时', 'technical_failure': '执行异常',
}
TIMER = {'contact_invitation': '邀联评估', 'value_followup': '沉默跟进'}


def redact(text):
    text = re.sub(r'(?i)https?://\S+|www\.\S+|\btestguest\w*', '〔已隐藏〕', text)
    text = re.sub(r'(?i)(?:微信(?:号|號)?|line|whatsapp|wechat)\s*(?:id|账号|帳號|是)?'
                  r'\s*[:：=]?\s*[@+a-z0-9][a-z0-9._-]{4,}', '〔联系方式已隐藏〕', text)
    return clean(text)


def history(rows, case):
    # Keep the original incoming bubbles. A turn can have multiple messages.
    events = []
    turn, inside_turn = 1, False
    for msg in rows:
        incoming = guest(msg)
        if not incoming and not public_ai(msg):
            continue
        one = dict(at=stamp(msg['created_at']), items=[])
        if incoming:
            if not inside_turn:
                one['turn'] = turn
            one['guest'] = redact(msg['content'])
            inside_turn = msg['created_at'] != case['turn_times'][turn - 1]
            if not inside_turn:
                turn += 1
        else:
            if msg.get('files'):
                one['items'].append({'missing': True})
            if msg.get('content'):
                one['items'].append({'text': redact(msg['content'])})
        if incoming or one['items']:
            events.append(one)
    return dict(events=events, complete=True)


def fares(quote):
    # Show only attached public data as an expandable excerpt. Don't invent totals.
    lines = []
    for key in ('offers', 'references', 'conditional_offers', 'conditional_references'):
        for band in quote.get(key, []):
            if not (band.get('amount') and band.get('currency')):
                continue
            lo, hi = band.get('party_min'), band.get('party_max')
            group = {'shared': '拼团', 'private': '包团'}.get(band.get('group_type'), '')
            count = (f'{lo}–{hi}' if lo != hi else str(lo)) + ' 位' if lo and hi else ''
            unit = {'person': '/人', 'group': '/团'}.get(band.get('unit'), '')
            notice = (band.get('eligibility') or {}).get('minimum_notice_days')
            tags = [count + group, f"{band['currency']} {band['amount']}{unit}"]
            if notice:
                tags.append(f'至少提前 {notice} 天')
            dates = band.get('eligible_departure_dates') or []
            if dates:
                tags.append('匹配日期 ' + '、'.join(dates))
            lines.append(' · '.join(filter(None, tags)))
    if lines:
        # Mirror QuoteView's authorized coverage, never append it to a chat bubble.
        for key, label in (('included','包含'),('excluded','不含')):
            item = (quote.get('fare_coverage') or {}).get(key) or {}
            if item.get('state') != 'documented':
                continue
            for row in item.get('facts', []):
                if (row.get('audience') == 'customer' and row.get('status') == 'approved'
                        and isinstance(row.get('value'), str) and row['value'].strip()):
                    note = '（需核对适用条件）' if row.get('qualifying_facts') else ''
                    lines.append(label + ' · ' + redact(row['value']) + note)
    return lines


def trial(tape, materials, blobs, images):
    records = resolved_rows(tape['dialogue'])
    events = replay(tape, images, materials, blobs)
    # replay() appends an interruption marker. Here it belongs in the version banner.
    if len(events) > len(records):
        events.pop()
    quotes, receipts = {}, set()
    gaps = {g['after_turn']:g for g in (tape.get('timing_audit') or {}).get('gaps',[])}
    for row, event in zip(records, events, strict=True):
        if 'input' in row:
            event['turn'] = row['source_turn']
            event['guest'] = redact(row['input'])
            gap = gaps.get(row['source_turn'],{})
            timing = {'before_first_result':'早于本轮首个有效结果',
                      'possibly_interrupted':'早于本轮完整结束'}.get(gap.get('timing'))
            if timing and isinstance(gap.get('gap_seconds'), (float,int)):
                event['timing_warning'] = f"历史下一条消息相隔 {gap['gap_seconds']:.1f} 秒，{timing}。此处按顺序回放，实际可能被打断。"
        else:
            purpose = (row.get('background_task') or {}).get('purpose')
            event['timer'] = TIMER.get(purpose, '定时评估')
        errors = Counter()
        cards = []
        for tool in row['tool_evidence']:
            result = tool.get('result') or {}
            if tool['name'] == 'quote' and tool.get('record_id'):
                quotes[tool['record_id']] = result
            status = result.get('status')
            if status in TOOL_MESSAGES:
                errors[TOOL_MESSAGES[status]] += 1
            if tool['name'] != 'present' or status != 'success' or result.get('already_presented'):
                continue
            receipt = result.get('presentation_id')
            if not receipt or receipt in receipts:
                continue
            receipts.add(receipt)
            if result.get('quote_source_id'):
                cards.append(fares(quotes.get(result['quote_source_id'], {})))
            if any('display_items' not in card and card.get('material_ids') for card in result.get('cards', [])):
                event['old_card'] = True
        for item in event['items']:
            if 'text' in item:
                item['text'] = redact(item['text'])
            if 'prices' in item:
                item['prices'] = cards.pop(0)
        if row.get('error') or row.get('job_status') not in (None, 'completed', 'cancelled'):
            event['failure'] = '本轮未正常完成'
        if errors:
            event['issues'] = '，'.join(f'{label} × {n}' for label, n in errors.items())
        if row.get('terminal_action') == 'wait':
            event['event'] = '等待，未追加消息'
        elif row.get('job_status') == 'cancelled' and not event['items']:
            event['event'] = '任务已取消，未展示'
        seconds = (row.get('metrics') or {}).get('total_seconds')
        if isinstance(seconds, (float, int)):
            event['seconds'] = round(seconds, 1)
    tail = tape.get('tail') or {}
    counts = Counter(x.get('status') for x in tail.get('jobs', []))
    return dict(events=events, recorded_turns=sum('input' in row for row in records),
                complete=bool(tape.get('customer_tape_complete') and tail),
                through=stamp(tail.get('through')), cancelled=counts['cancelled'],
                failed=counts['failed'], build=tape['digest'][:12])


def point_checks(home, tape, turn):
    """Individual retries never count as conversations or replace a recorded turn."""
    item, = [t for t in tape['dialogue'] if t.get('source_turn') == turn and 'input' in t]
    groups = []
    for stage, label in [('continuity10', 'G · 衔接上一问'), ('explain10', 'H · 补充适用条件'),
                         ('guard10', 'I · 核对记忆和回复权限')]:
        samples = []
        for path in sorted((home/'flash'/stage/'points').glob('*/result.json')):
            row = load(path)
            if (row['digest'] != tape['digest'] or row['source'] != 'boundary10'
                    or row['source_turn'] != turn or row['input'] != item['input']
                    or row['history_verified'] is not True or row['job_status'] != 'completed'
                    or row['metrics']['sent'] is not False
                    or any(t['result'].get('sent') or t['result'].get('delivery_confirmed')
                           for t in row['tool_evidence'])):
                raise ValueError('Unverified point comparison')
            samples.append(redact(row['output']) or '〔无文字回复〕')
        if samples:
            groups.append(dict(stage=stage, name=label, samples=samples))
    return dict(input=redact(item['input']), groups=groups)


def collect(groups, home=HOME, blobs=ROOT / 'data/blobs', notes=None):
    notes = notes or {}
    images = {}
    threads = {cid: dict(id=cid, title=name, versions={}) for cid, name in CASES.items()}
    stages = {}
    for stage, label in STAGES.items():
        folder = home / 'flash' / stage / 'frozen' / 'D'
        files = {cid: folder / f'{cid}-B-1.json' for cid in CASES}
        # A–C are the original comparison tabs. Later trials appear only after
        # their first recorded input. Never substitute another run for a gap.
        files = {cid: path for cid, path in files.items() if path.is_file()}
        if stage in ('control10', 'service10', 'verify10'):
            stages[stage] = label
        if not files:
            continue
        manifest = load(folder.parent / 'manifest.json')
        materials = {x['id']: x for x in load(folder/'catalog.json')['materials']}
        for cid, path in files.items():
            tape = load(path)
            case, = (x for x in manifest['cases'] if x.get('source_conversation_id') == cid)
            if (case.get('privacy_review') != 'reviewed' or case.get('held_out')
                    or case.get('group') != 'calibration' or tape['digest'] != manifest['digest']
                    or tape['case'].get('source_conversation_id') != cid
                    or not check_tape(groups[cid], case)):
                raise ValueError(f'Unverified archive, case or version: {stage} #{cid}')
            actual = [(t.get('source_turn'), t['input']) for t in tape['dialogue'] if 'input' in t]
            expected = list(enumerate(case['turns'], 1))
            if actual != expected[:len(actual)] or (tape.get('customer_tape_complete') and actual != expected):
                raise ValueError(f'Inputs diverged: {stage} #{cid}')
            thread = threads[cid]
            if 'historical' not in thread:
                thread.update(historical=history(groups[cid], case), turns=len(expected))
            elif thread['historical'] != history(groups[cid], case):
                raise ValueError(f'Historic grouping differs: {stage} #{cid}')
            if not actual:
                continue
            stages[stage] = label
            version = trial(tape, materials, blobs, images)
            version['note'] = redact(notes.get(stage, {}).get(str(cid), ''))
            thread['versions'][stage] = version
            if cid == 963 and stage == 'boundary10' and len(actual) >= 5:
                thread['probes'] = point_checks(home, tape, 5)
                for group in thread['probes']['groups']:
                    group['comment'] = redact(notes.get(group['stage'], {}).get(str(cid), ''))
    if not all('historical' in t for t in threads.values()):
        raise ValueError('No verified tape for one or more cases')
    return dict(threads=list(threads.values()), stages=stages, images=images)


def build(archive, notes=None, home=HOME, blobs=ROOT / 'data/blobs'):
    data = collect(load_archive(archive), home, blobs, notes)
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    target = home / '顾问实测对照.html'
    target.write_text(PAGE.replace('__DATA__', payload), encoding='utf8')
    return target


PAGE = r"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline';img-src data:;base-uri 'none'">
<title>China2Go · 顾问实测对照</title>
<style>
:root{--ink:#203a37;--teal:#00695e;--muted:#5d7471;--stroke:#dae4df;--pale:#e2f4ee;color-scheme:light}
*{box-sizing:border-box}body{margin:0;background:#f3f6f4;color:var(--ink);font:15px/1.58 system-ui,'Microsoft YaHei',sans-serif}
button,summary{cursor:pointer}button{font:inherit;color:inherit;border:0;background:none;line-height:1.35}
button:focus-visible,summary:focus-visible{outline:3px solid #dc9548;outline-offset:2px}
header{background:white;border-bottom:1px solid var(--stroke)}
.head,main{width:min(1080px,100%);margin:auto;padding:0 22px}.head,.bar,.phone h2,.tail{display:flex;align-items:center;gap:10px}
.head{height:64px}.brand{color:var(--teal);font-size:19px;font-weight:800}.flag{margin-left:auto;color:var(--muted);font-size:12px}
h1{margin:0 0 0 4px;font-size:17px;border-left:1px solid var(--stroke);padding-left:16px}
#cases{margin:18px 0 14px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px}
#cases button{display:flex;gap:10px;align-items:center;text-align:left;background:white;border:1px solid var(--stroke);padding:14px;border-radius:13px;font-weight:600}
#cases b{color:var(--muted);font-size:13px}#cases button[aria-pressed=true]{background:var(--teal);border-color:var(--teal);color:white}
#cases button[aria-pressed=true] b{color:#b7f4de}
.bar{justify-content:space-between;flex-wrap:wrap;margin-bottom:10px}#versions,#jumps{display:flex;gap:4px;align-items:center;flex-wrap:wrap}
#versions{padding:4px;border-radius:10px;background:#dfe9e5}#versions button{border-radius:7px;padding:8px 12px;font-size:14px}
#versions [aria-pressed=true]{color:var(--teal);font-weight:700;background:white;box-shadow:0 1px 3px #12262214}
#jumps{font-size:13px;color:var(--muted)}#jumps button{border:1px solid var(--stroke);border-radius:8px;height:32px;min-width:32px;background:white}
#jumps button:hover,#jumps button[aria-pressed=true]{color:white;background:var(--teal)}
#guidance{font-size:13px;margin:0 0 10px;color:var(--muted)}
#note{font-size:14px;white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:10px 14px;border-radius:10px;border:1px solid var(--stroke);margin-bottom:12px}
#note details{margin-top:10px;border-top:1px solid var(--stroke);padding:10px 0 2px}
#note summary{color:var(--teal);font-weight:650;cursor:pointer}
#note .sample{margin:7px 0 12px;padding:10px 12px;background:#edf6f1;border-radius:10px}
#note:empty{display:none}#note b{color:var(--teal);margin-right:10px}
#pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.phone{overflow:hidden;border-radius:18px;background:white;border:1px solid var(--stroke);box-shadow:0 5px 12px #10363005}
.phone h2{margin:0;padding:14px 18px;font-size:16px;line-height:1.45}.phone h2::before{content:'';width:9px;height:9px;border-radius:50%;background:#899b9b}
#current h2::before{background:#07967d}#current[data-status=partial] h2::before{background:#c4771a}#current[data-status=missing] h2::before{background:#899b9b}
.phone h2 small{font-size:12px;color:var(--muted);font-weight:400;margin-left:auto}
.log{background:#e8efec;height:clamp(430px,calc(100dvh - 360px),820px);overflow-y:auto;scrollbar-width:thin;padding:6px 14px 18px}
#old .log{background:#eaeef1}
.bubble{width:fit-content;max-width:88%;margin:5px 0 5px auto;padding:10px 13px;border-radius:15px 4px 15px 15px;background:#cbf1df;box-shadow:0 1px 2px #102f2810;white-space:pre-wrap;overflow-wrap:anywhere}
#old .bubble:not(.guest){background:#d4e7f8}.guest{background:white;border-radius:4px 15px 15px 15px;margin:6px auto 10px 0}
.mark,.time,.problem,.tip{font-size:12px;color:#536968;text-align:center;margin:10px 0 6px}
.mark{font-weight:600;margin:13px auto 9px;width:fit-content;padding:3px 12px;background:#ffffffad;border-radius:12px}
.clock{color:#755225;background:#fff3df}.problem{color:#943620;background:#fff2ed;padding:6px 9px;border-radius:8px}
.tip{font-size:14px;margin:60px 12px}.time{margin:3px 0;color:#5b7170}.time+.time{display:none}
.photo{display:block;max-width:84%;margin:6px 0 6px auto;padding:0}.photo img{display:block;width:100%;max-height:320px;object-fit:contain;border-radius:12px}
.missing{font-size:13px;text-align:right;color:#526874;background:#ffffff95;border:1px dashed #adbec3;border-radius:10px;padding:7px 11px;width:fit-content;margin:5px 0 5px auto}
.log details{background:#ffffffba;border-radius:10px;padding:7px 11px;margin:6px 0 6px auto;width:fit-content;max-width:88%;color:#465e59;font-size:13px}
.log details p{margin:6px 0;overflow-wrap:anywhere}.tail{min-height:42px;padding:8px 14px;font-size:12px;color:var(--muted);flex-wrap:wrap;gap:6px}
.tail button{margin-left:auto;color:var(--teal);font-weight:600}
footer{font-size:13px;color:var(--muted);margin:13px 0 25px}footer p{margin:6px 0}
dialog{width:auto;max-width:98vw;max-height:99dvh;border:none;background:none;padding:0}
dialog::backdrop{background:#102527e6}dialog img{display:block;max-width:95vw;max-height:90dvh;object-fit:contain}
dialog button{position:fixed;right:15px;top:15px;border-radius:99px;background:white;font-size:16px;padding:8px 14px}
#versions .history{display:none}
@media(max-width:860px){#cases{grid-template-columns:repeat(2,minmax(0,1fr))}#cases button{padding:11px}#cases b{font-size:12px}}
@media(max-width:680px){
 .head,main{padding:0 10px}.head{height:48px}.brand,h1{font-size:15px}h1{padding-left:10px;margin:0}.flag{font-size:11px}
 #cases{margin:10px 0;gap:6px}#cases button{font-size:13px;gap:6px;padding:9px 6px}
 .bar{gap:8px}#versions{width:100%}#versions .history{display:block}#versions button{font-size:14px;flex:1 0 auto;padding:8px 4px}
 #versions span,.hideSmall{display:none}#guidance{font-size:12px}
 #pair{display:block}#pair:not(.historical) #old,#pair.historical #current{display:none}
 .log{height:67dvh;min-height:360px;padding:5px 10px 15px}.bubble{font-size:15px;padding:9px 12px}
 .phone h2{padding:11px 12px;font-size:15px}.phone h2 small{font-size:11px}#note{font-size:13px;padding:8px 10px}
 #jumps button{min-width:28px}#jumps{gap:3px}.tail{padding:9px}
}
</style>
<header><div class="head"><div class="brand">China2Go</div><h1>顾问实测对照</h1><span class="flag">本地复核<span class="hideSmall"> · 未发送给客户</span></span></div></header>
<main>
<nav id="cases" aria-label="选择客户"></nav>
<div class="bar"><nav id="versions" aria-label="选择版本"></nav><nav id="jumps" aria-label="定位轮次"></nav></div>
<p id="guidance">客户原话按历史时间重放。新版回复变化后，后续原话可能接不上，不能据此推断客户对新版的反应。</p>
<div id="note"></div>
<div id="pair"><section id="old" class="phone"></section><section id="current" class="phone"></section></div>
<footer><details><summary>如何核对记录</summary>
<p>1.0 为线上历史公开消息，保留未标记失败的 AI 消息及客户原话。原图没有随文本存档提供，仅保留附件位置。连续输入在 2.0 可能合并为同一轮。</p>
<p>2.0 为 Flash 隔离演练，未联系客户。按公开展示记录还原图文和回复，报价卡只摘录部分条件，不作为当前销售依据。旧卡未记录逐项顺序时，按当时界面的文字、图片顺序展示。</p>
<p>橙色为定时评估，等待和取消不会计作回复。工具未执行的提示单独标出，同一轮仍可能补正。各版点评独立记录，未点评不代表通过。时间均为北京时间。</p>
</details></footer></main>
<dialog id="photo"><button type="button">关闭</button><img alt="放大演练图片"></dialog>
<script type="application/json" id="source">__DATA__</script>
<script>
const $=id=>document.getElementById(id), data=JSON.parse($('source').textContent);
const stages=Object.keys(data.stages);
// The last whole cohort is the primary comparison. A targeted follow-up
// stays accessible without substituting it for missing customer histories.
let stage=data.stages.boundary10&&data.stages.focus10?'focus10':stages.at(-1),
    selected=data.threads.find(t=>t.versions[stage])||data.threads[0], historyMode=false, active=1;
function el(parent,tag,content,cls){
 const e=document.createElement(tag);if(cls)e.className=cls;if(content!=null)e.textContent=content;parent.append(e);return e;
}
function btn(parent,title,on,action){
 const b=el(parent,'button',title);b.type='button';b.setAttribute('aria-pressed',String(on));b.onclick=action;return b;
}
function preview(key){
 const dlg=$('photo');dlg.querySelector('img').src=data.images[key];dlg.showModal();
}
$('photo').onclick=()=>$('photo').close();
function align(log,index){
 const mark=log.querySelector('[data-turn="'+index+'"]');
 if(mark)log.scrollTop+=mark.getBoundingClientRect().top-log.getBoundingClientRect().top-6;
}
function jump(index){
 active=index;
 for(const log of document.querySelectorAll('.log'))align(log,index);
 const notice=$('current').querySelector('.partial');
 if(notice){
   const missing=index>selected.versions[stage].recorded_turns;
   notice.textContent=missing?'第 '+index+' 轮未测，以下仅为已记录的部分。':'本次演练未完成，仅展示已记录的部分。';
   if(missing)notice.parentElement.scrollTop=0;
 }
 [...$('jumps').children].forEach((b,i)=>b.setAttribute('aria-pressed',String(i+1===index)));
}
function phone(panel,title,v){
 panel.replaceChildren();
 const original=panel.id==='old';
 panel.dataset.status=original?'historical':!v?'missing':v.complete?'recorded':'partial';
 const h=el(panel,'h2',title);
 if(!v){el(h,'small','未测');el(el(panel,'div',null,'log'),'div','此版本未测，没有可展示的回复。','tip');return}
 el(h,'small',original?'1.0 线上存档':'2.0 演练 · '+(v.complete?'Flash':'已记录 '+v.recorded_turns+'/'+selected.turns+' 轮')+' · '+v.build);
 const log=el(panel,'div',null,'log');log.tabIndex=0;log.setAttribute('aria-label',title+'聊天记录');
 if(!original&&!v.complete)el(log,'div','本次演练未完成，仅展示已记录的部分。','problem partial');
 let last='',images=0,missing=0;
 for(const row of v.events){
  if(row.turn){
    const mark=el(log,'div','第 '+row.turn+' 轮　'+row.at,'mark');mark.dataset.turn=row.turn;
  }else if(row.timer)el(log,'div','定时 · '+row.timer+'　'+row.at,'mark clock');
  else if(row.at && row.at!==last)el(log,'div',row.at,'time');
  last=row.at;
  if(row.guest)el(log,'div',row.guest,'bubble guest');
  if(row.old_card)el(log,'div','旧版图文卡 · 按原界面顺序','time');
  for(const item of row.items){
    if(item.image){
      const b=el(log,'button',null,'photo');b.onclick=()=>preview(item.image);b.setAttribute('aria-label','放大图片');
      const img=el(b,'img');img.alt='演练展示的第 '+(++images)+' 张图片';img.src=data.images[item.image];
    }else if(item.text)el(log,'div',item.text,'bubble');
    else if(item.missing)el(log,'div','▧  原附件 '+(++missing)+' · 未提供原图','missing');
    else if(item.prices){
      const d=el(log,'details');el(d,'summary','查看报价卡摘录');
      for(const p of item.prices)el(d,'p',p);
      el(d,'p','仅供核对当轮记录，团期和适用条件以完整报价为准。');
    }
  }
  if(row.event)el(log,'div',row.event,'time');
  if(row.failure)el(log,'div',row.failure,'problem');
  if(row.issues)el(log,'div','工具未执行或资料不足　'+row.issues,'problem');
  if(row.seconds!=null)el(log,'div','本轮 '+row.seconds+' 秒','time');
  if(row.timing_warning)el(log,'div',row.timing_warning,'problem');
 }
 if(v.through)el(log,'div','观察至 '+v.through+(v.cancelled?' · 取消 '+v.cancelled+' 项任务':'')+(v.failed?' · '+v.failed+' 项失败':''),v.failed?'problem':'mark');
 const f=el(panel,'div',null,'tail');
 el(f,'span',original?missing+' 张原附件占位':images+' 张图 · 定时评估 '+v.events.filter(x=>x.timer).length+' 次'+(v.complete?'':' · 未完成'));
 const end=el(f,'button','看结尾 ↓');end.onclick=()=>{log.scrollTop=log.scrollHeight};
}
function render(){
 const c=$('cases'),vs=$('versions'),js=$('jumps'),note=$('note'); c.replaceChildren();vs.replaceChildren();js.replaceChildren();note.replaceChildren();
 for(const t of data.threads){
   const b=btn(c,'',t===selected,()=>{selected=t;active=1;render()});
   el(b,'b','#'+t.id);el(b,'span',t.title);
 }
 btn(vs,'1.0',historyMode,()=>{historyMode=true;render()}).className='history';
 for(const id of stages){
   const label=data.stages[id],v=selected.versions[id],status=!v?'未测':!v.complete?'未完成':'';
   const b=btn(vs,label[0],!historyMode&&id===stage,()=>{stage=id;historyMode=false;render()});
   el(b,'span',label.slice(1));if(status)b.append(' · '+status);b.setAttribute('aria-label',label+(status?' '+status:''));
 }
 js.append('定位轮次　');
 for(let i=1;i<=selected.turns;i++)btn(js,i,i===active,()=>jump(i));
 const ver=selected.versions[stage];
 if(!historyMode&&ver?.note){el(note,'b','复核点评');note.append(ver.note)}
 if(!historyMode&&selected.probes?.groups.length&&['focus10','boundary10'].includes(stage)){
   const box=el(note,'details'),probes=selected.probes;
   el(box,'summary','展开第 5 轮单独复测 · '+probes.input);
   el(box,'p','各次使用 F 版第 4 轮结束后的同一段历史。以下是独立重试，整段对话在下方保持原样。');
   for(const group of probes.groups){
     el(box,'b',group.name);
     if(group.comment)el(box,'p',group.comment);
     group.samples.forEach((text,i)=>el(box,'div','第 '+(i+1)+' 次　'+text,'sample'));
   }
 }
 $('pair').classList.toggle('historical',historyMode);
 phone($('old'),'1.0 · 历史对话',selected.historical);
 phone($('current'),data.stages[stage],ver);
 if(active>1)jump(active);
}
matchMedia('(max-width:680px)').addEventListener('change',e=>{if(!e.matches&&historyMode){historyMode=false;render()}});
render();
</script></html>"""


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--notes', type=Path)
    args = parser.parse_args()
    print(build(args.archive, load(args.notes) if args.notes else None))
