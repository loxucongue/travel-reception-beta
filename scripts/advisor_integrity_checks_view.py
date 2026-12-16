"""Offline, read-only viewer for designed advisor checks.

python -m scripts.advisor_integrity_checks_view
The result is private. No model credentials, request bodies or hidden notes are exported.
"""
import json
import re
from hashlib import sha256

from beta.config import digest
from scripts.replay_chat import ROOT, clean, load, replay, resolved_rows

WORK = ROOT/'private/advisor-integrity-20261216'
FIXTURES = ROOT/'seed/advisor-checkpoints-20261216.json'
MODES = dict(sales='中文顾问', platform='原平台咨询', en_advisor='英文顾问', au_chinese='澳洲中文')


GRADES = ('可用', '可润色', '影响接待', '不可接受', '中断')


def batch_folders(work):
    # Never enumerate adjacent private projects or unopened evaluation folders.
    return [work/name for name in ('a', 'b', 'c', 'd', 'e') if (work/name/'D/manifest.json').is_file()]


def attempt_paths(folder):
    files = list((folder/'D').glob('*-B-*.json'))
    if any(not re.fullmatch(r'[1-9]\d*-B-[1-9]\d*', p.stem) for p in files):
        raise ValueError('Unexpected development tape name')
    return sorted(files, key=lambda p: tuple(map(int, p.stem.split('-B-'))))


def redact(value):
    """Apply display-only masking to all three reports, including reviewers' prose."""
    value = re.sub(r'(?i)(?<![a-z0-9])(?:sk-|Bearer\s+|wxid_)[a-z0-9_.=/-]+', '〔已隐藏〕', value)
    value = re.sub(r'(?i)(?:https?://|www\.)[^\s，。！；）]+', '〔链接已隐藏〕', value)
    value = re.sub(r'(?i)[a-z0-9._+-]+@[a-z0-9.-]+\.[a-z]{2,}', '〔邮箱已隐藏〕', value)
    value = re.sub(r'(?i)@[a-z0-9_.-]+', '〔账号已隐藏〕', value)
    value = re.sub(r'(?i)((?:line|微信|wechat|whatsapp|社交账号|聯絡帳號|联系账号)[ \t_-]*'
                   r'(?:(?:id|帳號|账号|號碼|号码|号|號)[ \t]*(?:[=:：]|是|为|為|\bis\b)?|[=:：]|是|为|為|\bis\b)'
                   r'[ \t]*)(?!20\d\d-\d\d-\d\d)[a-z0-9_.-]{3,}', r'\1〔已隐藏〕', value)
    value = re.sub(r'(?i)((?:line|微信|wechat|whatsapp)[ \t]*)(?!20\d\d-\d\d-\d\d)'
                   r'(?=[a-z0-9_.-]*\d)[a-z0-9_.-]{4,}', r'\1〔已隐藏〕', value)
    value = re.sub(r'(?i)(微信[ \t]+)(?!line\b|whatsapp\b|wechat\b)[a-z_.-]{4,}', r'\1〔已隐藏〕', value)
    value = re.sub(r'(?<!\d)(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)|\d{2,4})'
                   r'[ .-]\d{3,4}[ .-]\d{3,4}(?!\d)', '〔号码已隐藏〕', value)
    return clean(value)


def checked_note(review, checksum, key, tape):
    if review is None:
        return {}
    if (review.get('sha256') != checksum or review.get('grade') not in GRADES
            or not isinstance(review.get('summary'), str) or not review['summary'].strip()):
        raise ValueError('Unreviewed or changed '+key)
    if (review['grade'] == '中断') != bool(tape.get('failure')):
        raise ValueError('Check interrupted attempts separately '+key)
    labels = set()
    guest = scheduled = 0
    for row in resolved_rows(tape['dialogue']):
        if 'input' in row:
            guest += 1
            labels.add(str(guest))
        else:
            scheduled += 1
            labels.add('s'+str(scheduled))
    notes = review.get('turns', {})
    if (not set(notes) <= labels or any(not isinstance(s, str) or not s.strip() for s in notes.values())):
        raise ValueError('Unknown review turn or empty annotation '+key)
    return dict(grade=review['grade'], summary=redact(review['summary']), sha256=checksum,
                turns={label: redact(note) for label, note in notes.items()})


def verified_batch(folder):
    manifest = load(folder/'manifest.json')
    snap = load(folder/'candidate.json')
    if (manifest != load(folder/'D/manifest.json')
            or snap['trial_only'] is not True or snap['model_spec']['model'] != 'deepseek-flash'
            or snap['model_spec'] != manifest['model_spec'] or snap['digest'] != manifest['digest']
            or snap['digest'] != digest({k: v for k, v in snap.items() if k != 'digest'})):
        raise ValueError(f'{folder.name}: unexpected rehearsal snapshot')
    if (len({c['source_conversation_id'] for c in manifest['cases']}) != len(manifest['cases'])
            or any(c.get('held_out') is not False
                   or (c['group'], c['privacy_review']) not in {('synthetic', 'synthetic'), ('calibration', 'reviewed')}
                   for c in manifest['cases'])):
        raise ValueError('Only distinct development cases may be displayed')
    cases = {c['source_conversation_id']: c for c in manifest['cases'] if c['group'] == 'synthetic'}
    materials = {m['id']: m for m in snap['catalog']['materials']
                 if m['status'] == 'approved' and m.get('usage_permission', {}).get('state') == 'known'
                 and m['usage_permission']['value'] is True}
    return manifest, cases, materials


def verify_tape(tape, case, check, label, manifest):
    cid, _, repeat = label.split('-')
    if not (tape['label'] == label and tape['arm'] == 'B' and tape['repeat'] == int(repeat)
            and tape['digest'] == manifest['digest'] and tape['model_spec'] == manifest['model_spec']
            and tape['case'] == case and case['source_conversation_id'] == int(cid)
            and case['group'] == case['privacy_review'] == 'synthetic'
            and case['origin'] == 'designed' and case['held_out'] is False
            and [case['mode'], case['review_focus'], *case['turns']] == check):
        raise ValueError(f'{label}: unverified case or version')
    validate_dialogue(tape, case, label)


def validate_dialogue(tape, case, label):
    index = 0
    for row in tape['dialogue']:
        receipts = (row.get('invitation_history') or {}).get('recorded_contact_invitations') or []
        evidence = [(op.get('result') or {}) for op in row.get('tool_evidence') or []]
        if any(ev.get('sent') or ev.get('delivery_confirmed') for ev in
               [row.get('metrics') or {}, *receipts, *evidence]):
            raise ValueError(f'{label}: unexpected external action')
        if 'input' in row:
            index += 1
            if (index > len(case['turns']) or row['source_turn'] != index
                    or row['input'] != case['turns'][index-1]
                    or ('turn_times' in case and row.get('business_time') != case['turn_times'][index-1])):
                raise ValueError(f'{label}: customer sequence changed')
    if tape.get('customer_tape_complete') and index != len(case['turns']):
        raise ValueError(f'{label}: missing turns')


def customer_done(tape):
    if tape.get('failure') or tape.get('pending') or not tape.get('customer_tape_complete'):
        return False
    for row in resolved_rows(tape['dialogue']):
        if row.get('error'):
            return False
        if row['job_status'] == 'completed':
            continue
        if (row['job_status'] == 'cancelled'
                and ((row.get('metrics') or {}).get('reason') == 'current_policy'
                     or row.get('terminal_action') == 'awaiting_human')):
            continue
        return False
    return True


def visible_item(item):
    if 'text' in item:
        return dict(text=redact(item['text']))
    if 'prices' in item:
        rows = []
        for q in item['prices']:
            unit = ' / 人' if q['unit'] == 'person' else ' / '+str(q['unit']) if q.get('unit') else ''
            row = f"{q['type']} {q['currency']} {q['amount']}{unit}"
            lo, hi = q.get('party_min'), q.get('party_max')
            if lo is not None or hi is not None:
                row += f" · {lo}–{hi} 人" if lo is not None and hi is not None else (
                    f" · 至少 {lo} 人" if lo is not None else f" · 最多 {hi} 人")
            if q.get('valid_from') or q.get('valid_until'):
                row += f" · {q.get('valid_from') or '未注明'} 至 {q.get('valid_until') or '未注明'}"
            if q['dates']:
                row += '\n' + '、'.join(q['dates'])
            rows.append(redact(row))
        return dict(card='\n'.join(dict.fromkeys(rows)) or '未提取到对应金额，请核对演练记录')
    return dict(image=item['image'])


def attempt(key, tape, review, images, materials, blobs):
    rows = resolved_rows(tape['dialogue'])
    # replay appends one generic incomplete-tail event. The footer here distinguishes
    # scheduled reviews not requested from a failed model request or cancelled job.
    visible = replay(tape, images, materials, blobs)[:len(rows)]
    turns = []
    normal = scheduled = 0
    failed = bool(tape.get('failure'))
    for row, view in zip(rows, visible, strict=True):
        if view.get('scheduled'):
            scheduled += 1
            number = 's' + str(scheduled)
        else:
            normal += 1
            number = str(normal)
        status = row['job_status']
        if row.get('error') or status not in ('completed', 'cancelled', 'evaluation_pending'):
            failed = True
            state = '执行失败'
        else:
            state = {'cancelled': '已取消', 'evaluation_pending': '尚未执行'}.get(status, '')
        turns.append(dict(
            number=number, at=view['at'], guest=redact(view.get('guest', '')),
            items=[visible_item(x) for x in view['items']], event=(
                '展示后选择等待' if view['items'] and row.get('terminal_action') == 'wait' else view.get('event', '')),
            status=state, note=redact(review.get('turns', {}).get(number, ''))))
    done = customer_done(tape)
    observed = done and bool(tape.get('tail'))
    status = '执行失败' if failed else '对话与尾段已跑完' if observed else '客户轮已跑完' if done else '执行未完成'
    if review and not done and not failed:
        raise ValueError('An unfinished attempt cannot receive a quality grade')
    pending = tape.get('pending') or {}
    interrupted = pending.get('turn') if pending.get('stage') == 'turn' else None
    return dict(
        key=key, digest=tape['digest'][:8], status=status, complete=done and not failed,
        grade=redact(review.get('grade', '')) or '待复核', summary=redact(review.get('summary', '')),
        turns=turns, interrupted=interrupted, answered=normal,
        tail='已观察沉默尾段' if observed else '尾段未完成' if pending.get('stage') == 'silence_observation'
        else '未运行沉默尾段', observed=observed)


def build(work=WORK, fixtures=FIXTURES, blobs=ROOT/'data/blobs'):
    checks = {90001+n: row for n, row in enumerate(load(fixtures))}
    cases = {i: dict(id=i, mode=MODES[mode], title=redact(goal),
                     inputs=list(map(redact, inputs)), runs=[]) for i, (mode, goal, *inputs) in checks.items()}
    images = {}
    reviews = load(work/'reviews.json') if (work/'reviews.json').is_file() else {}
    for folder in batch_folders(work):
        tapes = [p for p in attempt_paths(folder) if int(p.stem.split('-')[0]) in checks]
        if not tapes:
            continue
        manifest, batch, materials = verified_batch(folder)
        for path in tapes:
            cid = int(path.stem.split('-')[0])
            key = folder.name+'/'+path.stem
            raw = path.read_bytes()
            tape = json.loads(raw)
            verify_tape(tape, batch[cid], checks[cid], path.stem, manifest)
            review = checked_note(reviews.get(key), sha256(raw).hexdigest(), key, tape)
            run = attempt(key, tape, review, images, materials, blobs)
            cases[cid]['runs'].append(run)
    data = json.dumps(dict(cases=list(cases.values()), images=images),
                      ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    target = work/'专项反例.html'
    target.write_text(TEMPLATE.replace('__DATA__', data), encoding='utf8')
    print(target, len(cases), 'designed cases,', sum(bool(c['runs']) for c in cases.values()),
          'started,', sum(len(c['runs']) for c in cases.values()), 'runs,', len(images), 'images')
    return target


TEMPLATE = r"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>专项反例 · China2Go</title>
<style>
*{box-sizing:border-box}
:root{--ink:#17353c;--teal:#006759;--line:#d6e3e1;--soft:#516970}
body{margin:0;color:var(--ink);background:#eef4f3;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
button,select{font:inherit;color:inherit;border:1px solid var(--line);border-radius:9px;background:white;min-width:0;cursor:pointer;padding:7px 10px}
button:hover{background:#e0f2ec}button:disabled{opacity:.4;cursor:default}
small{font-size:13px;color:var(--soft)}h1,h2,p{margin:0}h1{font-size:20px}h2{font-size:18px}
#app{max-width:1220px;margin:auto;display:grid;grid-template-columns:285px minmax(0,1fr) 275px;min-height:100vh;background:#fff}
aside,section{position:sticky;top:0;height:100dvh;overflow-y:auto;padding:18px}
aside{border-right:1px solid var(--line)}section{border-left:1px solid var(--line)}
.logo{display:inline-block;border-radius:9px;padding:1px 8px;background:var(--teal);color:white;margin-right:7px;font-size:17px}
#totals{display:block;margin:6px 0 14px}
#menu button{display:block;width:100%;text-align:left;margin-bottom:4px;border:0}
#menu button[aria-current=true]{background:#dcf2eb;color:#00584a;font-weight:650}
#menu small,#summary small{display:block;font-weight:400}
main{min-width:0;background:#edf3f2}
header{position:sticky;top:0;padding:14px 18px 12px;background:#fff;border-bottom:1px solid var(--line);z-index:2}
nav{display:flex;align-items:center;gap:7px}
nav select{flex:1;width:0}nav button{font-weight:600;color:var(--teal)}
#runs{display:flex;gap:5px;flex-wrap:wrap;margin-top:8px}
#runs button{padding:4px 9px;font-size:13px}
#runs button[aria-current=true]{background:var(--teal);border-color:var(--teal);color:#fff}
#scope{display:block;margin-top:8px}
#summary{padding-top:12px}#summary b{display:block;margin:10px 0 4px;color:var(--teal)}
#summary p{white-space:pre-wrap}
#jump{display:grid;gap:4px;margin-top:18px}
#jump button{text-align:left;font-size:14px}
#jump b{display:block;color:var(--teal)}
#thread{padding:2px 18px 34px;display:flex;flex-direction:column;gap:6px}
.marker{align-self:center;color:var(--soft);font-size:13px;margin:16px auto 3px;scroll-margin-top:210px}
.bubble,.notice,.note{white-space:pre-wrap;max-width:88%;padding:10px 13px;background:white;border-radius:4px 14px 14px;box-shadow:0 1px 2px #1028270c}
.reply{align-self:flex-end;border-radius:14px 4px 14px 14px;background:#c9f3e4}
.card{border:1px solid #b2d7cd;background:white;font-size:14px}
.note,.notice{max-width:none;background:#fff6df;border-left:3px solid #cb8716;border-radius:5px;font-size:14px;margin:8px 0;color:#613f0b}
.notice{background:#fff;border-color:#98b4b2;color:var(--soft)}
.note b{display:block;margin-bottom:3px}.photo{padding:0;overflow:hidden;border:0}
.photo img{display:block;max-width:min(300px,65vw);max-height:335px;object-fit:contain}
dialog{border:0;background:none;text-align:center;max-width:98vw;padding:4px}
dialog::backdrop{background:#06242bbf}dialog img{display:block;max-width:94vw;max-height:80dvh;margin-bottom:10px}
@media(max-width:965px){
 #app{display:flex;flex-direction:column;max-width:680px;background:#edf3f2}
 aside{position:static;height:auto;border:0;background:white;padding:12px 14px 2px}
 #menu,#jump{display:none}#totals{margin:3px 0}
 main{display:contents}header{padding:10px 14px;order:1}
 #scope{margin-top:5px}section{order:2;height:auto;border:0;padding:12px 15px;background:#fcfefd;position:static}
 section h2{display:none}#summary{padding:0}#summary b{margin-top:6px}
 #summary p{font-size:14px}#thread{order:3;padding:0 12px 40px}
 #runs{max-height:78px;overflow:auto}#runs:empty{display:none}nav select{font-size:16px}
}
</style>
<body>
<div id="app">
<aside><h1><span class="logo">China2Go</span>专项反例</h1><small id="totals"></small><div id="menu"></div></aside>
<main>
<header>
<nav><button id="prev" aria-label="上一题">‹</button><select id="cases" aria-label="切换设计案例"></select><button id="next" aria-label="下一题">›</button></nav>
<div id="runs" aria-label="本题各次演练"></div>
<small id="scope">设计问题 · 独立演练 · 未联系真实客户</small>
</header>
<div id="thread"></div>
</main>
<section><h2>接待复核</h2><div id="summary"></div><div id="jump"></div></section>
</div>
<dialog><img alt="已展示线路图"><button>关闭图片</button></dialog>
<script id="data" type="application/json">__DATA__</script>
<script>
'use strict';
const {cases,images}=JSON.parse(document.getElementById('data').textContent);
const $=id=>document.getElementById(id);
const menu=$('menu'),sel=$('cases'),summary=$('summary'),jump=$('jump'),runs=$('runs'),thread=$('thread'),modal=document.querySelector('dialog');
function el(parent,tag,text='',style=''){
 const e=document.createElement(tag);if(style)e.className=style;
 e.textContent=text;parent.append(e);return e;
}
function activate(e,on){e.setAttribute('aria-current',String(on))}
function number(n){return n.startsWith('s')?'跟进 '+n.slice(1):'第 '+n+' 轮'}
function last(c){return c.runs[c.runs.length-1]}
function action(r){return r.complete?r.grade:r.status}
const completed=cases.filter(c=>last(c)?.complete).length;
const blank=cases.filter(c=>!last(c)).length;
$('totals').textContent=cases.length+' 道设计题 · '+completed+' 最近一次已跑完客户轮 · '+blank+' 未测';
cases.forEach((c,i)=>{
 const label=(i+1)+'. '+c.title;
 const result=last(c)?action(last(c)):'未测';
 const btn=el(menu,'button',label);
 el(btn,'small',c.id+' · '+result+(c.runs.length>1?' · '+c.runs.length+' 次':''));
 btn.onclick=()=>select(i);
 el(sel,'option',label+' · '+result).value=i;
});
function showImage(key){
 const btn=el(thread,'button','','reply photo'),img=el(btn,'img');
 img.src=images[key];img.alt='查看演练中展示的图片';
 btn.onclick=()=>{modal.querySelector('img').src=img.src;modal.showModal()};
}
function render(t){
 const marker=el(thread,'div',number(t.number)+'　'+t.at,'marker');
 if(t.guest) el(thread,'div',t.guest,'bubble');
 el(thread,'small',t.guest?'顾问 · 演练':'沉默跟进评估').style.alignSelf='flex-end';
 for(const m of t.items){
  if(m.image) showImage(m.image);
  else if(m.card) el(thread,'div','报价卡节选 · 待核对适用条件\n'+m.card,'bubble reply card');
  else el(thread,'div',m.text,'bubble reply')
 }
 if(t.status||t.event)el(thread,'div',[t.status,t.event].filter(Boolean).join(' · '),'notice');
 if(t.note){
  const note=el(thread,'div','','note');el(note,'b','复核 · '+number(t.number));el(note,'span',t.note);
 }
 const link=el(jump,'button');el(link,'b',number(t.number));
 el(link,'span',t.note||t.status||t.event||(t.guest?Array.from(t.guest).slice(0,35).join(''):'查看本次跟进'));
 link.onclick=()=>marker.scrollIntoView({block:'start'});
}
function select(i,index=cases[i].runs.length-1){
 const c=cases[i],r=c.runs[index];
 sel.selectedIndex=i;
 Array.from(menu.children).forEach((b,j)=>activate(b,i===j));
 const active=menu.children[i];if(active.offsetHeight)menu.parentNode.scrollTop=Math.max(0,active.offsetTop-200);
 $('prev').disabled=i===0;$('next').disabled=i===cases.length-1;
 [thread,runs,jump,summary].forEach(e=>e.replaceChildren());
 c.runs.slice().reverse().forEach((run,n)=>{
  const j=c.runs.length-1-n;
  const button=el(runs,'button',run.key[0].toUpperCase()+' 批 · 第 '+run.key.split('-').pop()+' 次 · '+action(run));
  activate(button,j===index);button.onclick=()=>select(i,j)
 });
 el(summary,'small','设计案例 '+c.id+' · '+c.mode);
 if(r){
  el(summary,'small','Flash · '+r.digest+' · '+r.answered+'/'+c.inputs.length+' 轮已记录');
  el(summary,'b',r.status+'　'+r.grade);
  if(r.summary)el(summary,'p',r.summary);
  if(r.turns.length)r.turns.forEach(render);
  if(r.status==='执行失败')el(thread,'div','本次执行失败。下列未完成部分不计入回复效果。原始错误仅保留在本地运行记录中。','note');
 }else{
  el(summary,'b','未测');el(summary,'p','已列入设计案例，尚无对应演练记录。');
 }
 const n=r?r.answered:0;
 c.inputs.slice(n).forEach((text,k)=>{
  const turn=n+k+1;
  const state=r&&r.interrupted===turn?'执行中断 · 未取得完整结果':'未测';
  el(thread,'div','第 '+turn+' 轮 · '+state+'\n'+text,'notice');
 });
 el(thread,'div',r?r.tail:'未运行沉默尾段','notice');
 el(thread,'small','白色为设计提问，绿色为演练回复。图文按实际演练记录展示，未发送给客户。');
 const hash='#'+(r?r.key:c.id);
 if(location.hash!==hash)location.replace(hash);
 window.scrollTo(0,0);
}
function initial(){
 const hash=location.hash.slice(1);
 const i=cases.findIndex(c=>String(c.id)===hash||c.runs.some(r=>r.key===hash));
 if(i<0){
  const newest=cases.reduce((m,c)=>last(c)&&last(c).key[0]>m?last(c).key[0]:m,'');
  return select(Math.max(0,cases.findIndex(c=>last(c)?.key[0]===newest)));
 }
 const j=cases[i].runs.findIndex(r=>r.key===hash);
 select(i,j<0?undefined:j)
}
sel.onchange=()=>select(sel.selectedIndex);
$('prev').onclick=()=>select(sel.selectedIndex-1);
$('next').onclick=()=>select(sel.selectedIndex+1);
modal.onclick=()=>modal.close();
initial();
</script></body></html>"""


if __name__ == '__main__':
    build()
