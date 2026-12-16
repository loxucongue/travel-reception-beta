"""Build a local-only three-way review of development conversations.

    python -m scripts.advisor_decisions_view_20261216 [--pin-notes]

Optional reviews.json under private/advisor-decisions-20261216/:
{"870":{"1":{"summary":"本次简评","turns":{"3":"第 3 轮","s1":"第 1 次定时评估"}}}}
Use the real attempt number, then 1-based guest or scheduled event number.
--pin-notes writes reviews.pinned.json with the reviewed tape digests. Pass that
file via --notes to reject subsequent changes to any annotated tape.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from scripts.replay_chat import ROOT, load
from scripts.tibet_compare_20261216 import CASES, branch, history, read_trial, redact
from scripts.tibet_trace_check_20261216 import WORK, tapes

TRIAL = WORK / 'flash/trial/D'
RETEST = WORK / 'flash/retest/D'
RECONNECT = WORK / 'flash/reconnect/D'
PRIORITY = (870, 1468, 1594, 1658, 1979, 1535, 379, 1781, 1908, 1276)


def local(path):
    path = Path(path).resolve()
    if WORK.resolve() not in path.parents:
        raise ValueError('Use the private development folder only')
    return path


def make_branch(path, source, cache, images, expected=None):
    folder = path.parent
    checksum = sha256(path.read_bytes()).hexdigest()
    tape, media = read_trial(path, cache)
    manifest = cache[folder][0]
    cid = source['source_conversation_id']
    number = tape['repeat']
    if (not manifest or tape['case'] != source or tape['arm'] != 'B'
            or tape['model_spec'] != manifest['model_spec']
            or tape['model_spec']['model'] != 'deepseek-flash'
            or type(number) is not int or number < 1 or path.name != f'{cid}-B-{number}.json'
            or (expected is not None and number != expected)):
        raise ValueError(f'Unexpected model, case or attempt for #{cid}')
    catalog = folder / 'catalog.json'
    hashes = {k.replace('\\', '/'): v for k, v in manifest['files'].items()}
    if hashes.get(catalog.relative_to(ROOT).as_posix()) != sha256(catalog.read_bytes()).hexdigest():
        raise ValueError('Catalogue changed since the replay')
    view = branch(tape, source, media, images, ROOT / 'data/blobs')
    scheduled = 0
    for turn in view['turns']:
        if turn.get('scheduled'):
            scheduled += 1
            turn['key'] = 's' + str(scheduled)
        else:
            turn['key'] = str(turn['anchor'])
        if turn['items'] and '选择等待 · 未发消息' in turn['events']:
            turn['events'].remove('选择等待 · 未发消息')
            turn['events'].append('展示后选择等待')
    if tape.get('failure') or any(r.get('error') for r in tape['dialogue']):
        reason = str(tape.get('failure') or '').partition(':')[0]
        if any(str(r.get('error') or '').startswith('ConnectTimeout:') for r in tape['dialogue']):
            reason = 'ConnectTimeout'
        view['state'] = {'ConnectTimeout': '连接超时', 'ReadTimeout': '响应超时'}.get(reason, '中途失败')
        view['failed'] = True
    elif tape.get('pending'):
        view['state'] = '结果未齐'
    if checksum != sha256(path.read_bytes()).hexdigest():
        raise ValueError('Snapshot changed while reading the tape')
    view.update(digest=tape['digest'], number=number, scheduled=scheduled, sha256=checksum)
    return view


def add_review(view, review):
    if not review or not isinstance(review, dict) or set(review) - {'summary', 'turns', 'sha256'}:
        raise ValueError('Use summary, turns and optional sha256')
    if review.get('sha256', view['sha256']) != view['sha256'] or view.get('state') == '结果未齐':
        raise ValueError('Reviewing a changed or pending conversation')
    review['sha256'] = view['sha256']
    if review.get('summary'):
        view['summary'] = redact(review['summary'])
    by_key = {turn['key']: turn for turn in view['turns']}
    for key, comment in review.get('turns', {}).items():
        if key not in by_key or not isinstance(comment, str) or not comment.strip():
            raise ValueError(f'Unknown event or missing comment for {key}')
        by_key[key]['review'] = redact(comment)


def build(new_dir=TRIAL, retest_dir=RETEST, output=WORK/'接待对照.html', notes=None, pin_notes=False,
          include_missing=False, reconnect_dir=RECONNECT):
    target = local(output)
    if target.suffix.lower() != '.html':
        raise ValueError('The report must be an HTML file')
    if notes is None and (WORK/'reviews.json').is_file():
        notes = WORK/'reviews.json'
    reviews = load(local(notes)) if notes else {}
    if not isinstance(reviews, dict) or set(reviews) - set(map(str, PRIORITY)):
        raise ValueError('Unexpected reviews outside this development set')
    baselines = {t['case']['source_conversation_id']: (p, t['case']) for p, t in tapes()}
    labels = {cid: (name, focus, question) for _, cid, name, focus, question in CASES}
    if set(baselines) != set(PRIORITY):
        raise ValueError('Incomplete or changed development set')
    images, cache, chats = {}, {}, []
    for cid in PRIORITY:
        old_path, case = baselines[cid]
        name, focus, question = labels[cid]
        if not 1 <= focus <= len(case['turns']):
            raise ValueError(f'Unknown focus in #{cid}')
        attempts = []
        comments = reviews.get(str(cid), {})
        for number, directory in enumerate((new_dir, retest_dir, reconnect_dir), 1):
            path = local(local(directory) / f'{cid}-B-{number}.json')
            if not path.is_file():
                continue
            current = make_branch(path, case, cache, images, number)
            if number == 3:
                # The third attempt only repeats the second candidate after
                # a connection failure. Do not silently promote a new release.
                reference = load(local(local(retest_dir).parent / 'manifest.json'))
                manifest = cache[path.parent][0]
                if any(reference[k] != manifest[k] for k in ('digest', 'model_spec')):
                    raise ValueError(f'Reconnect differs from the retested candidate for #{cid}')
            if str(number) in comments:
                add_review(current, comments[str(number)])
            attempts.append(current)
        if set(comments) - {str(v['number']) for v in attempts}:
            raise ValueError(f'No matching run for a review in #{cid}')
        if not attempts and not include_missing:
            continue
        old = make_branch(old_path, case, cache, images)
        if any(v['sha256'] == old['sha256'] for v in attempts):
            raise ValueError('Do not present a baseline as a new result')
        chats.append(dict(id=cid, title=name, focus=focus, question=question,
                          inputs=[redact(x) for x in case['turns']], history=history(case),
                          old=old, attempts=attempts))
    if not chats:
        raise ValueError('No attempts yet. Use --include-missing for an explicit historical preview.')
    if pin_notes:
        if not reviews:
            raise ValueError('No reviews to pin')
        pinned = local(WORK/'reviews.pinned.json')
        pinned.write_text(json.dumps(reviews, ensure_ascii=False, indent=2), 'utf8')
    data = json.dumps(dict(chats=chats, images=images, planned=len(PRIORITY)), ensure_ascii=False,
                      separators=(',', ':')).replace('<', r'\u003c')
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_text(PAGE.replace('/*DATA*/', data), 'utf8')
    return target


PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>顾问接待对照 · China2Go</title>
<style>
*{box-sizing:border-box}body{margin:0;font:14px/1.55 system-ui,"Microsoft YaHei","PingFang SC",sans-serif;color:#223942;background:#f3f6f5}
button,select{max-width:100%;border:1px solid #d4dfdc;background:white;color:inherit;font:inherit;border-radius:9px;padding:7px 11px;cursor:pointer;min-width:0}
button:disabled{opacity:.4;cursor:default}button:enabled:hover{border-color:#0e806c}button:focus-visible,select:focus-visible{outline:2px solid #168a7a}
main{max-width:1720px;height:100vh;height:100dvh;margin:auto;padding:0 2vw;display:flex;flex-direction:column}
header,nav,footer,.bar,.cap,.tabs,#runs,#moves{display:flex;align-items:center;gap:8px}
header{height:56px;flex-shrink:0;border-bottom:1px solid #d7e3df}h1,h2,p{margin:0}h1{font-size:18px;letter-spacing:.02em}h2{font-size:16px}
strong{color:#006f5a}#total{margin-left:auto}small,footer,#total{color:#536b70;font-size:12px}
nav{padding:12px 0 8px;justify-content:space-between}#cases{font-weight:650;flex:1;padding:8px}
#runs:empty,#moves:empty{display:none}#runs button{font-size:13px;white-space:nowrap}
#note{display:flex;align-items:center;padding:9px 12px;font-size:13px;line-height:1.65;gap:8px;border-radius:10px;background:#fff5df;color:#6d4a1c}
#note b{white-space:nowrap}#note p{flex:1;min-width:0;overflow-wrap:anywhere;max-height:12vh;overflow:auto;white-space:pre-wrap}
#note button{padding:4px 8px;border-color:#dac8a7;background:transparent;font-size:12px}#moves{flex-wrap:wrap;gap:4px}
.bar{margin:11px 0}#turn{flex:1;text-overflow:ellipsis}.primary,button.on{background:#006b59;color:white;border-color:#006b59}
.tabs{display:none}#phones{flex:1;min-height:0;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
article{--bg:#eaf0ee;--bubble:#d2eee0;min-width:0;min-height:0;display:flex;flex-direction:column;border:1px solid #d6e2e0;overflow:hidden;border-radius:21px;background:var(--bg);box-shadow:0 5px 14px #10343206}
article:nth-child(2){--bg:#ecf0f4;--bubble:#d8e7fa}article:nth-child(3){--bg:#e5f2ed;--bubble:#bfead7;border-color:#b4dcca}
.cap,.stats{background:white}.cap{padding:11px 14px 4px;justify-content:space-between;flex-wrap:wrap}
.stats{font-size:12px;color:#4e6770;border-bottom:1px solid #d8e1df;padding:0 14px 10px}
.flag{background:#edf7f2;color:#1f6756;border-radius:6px;font-size:12px;padding:3px 7px}.partial,.missing{background:#fbeadc;color:#834a27}
.screen{min-height:0;flex:1;overflow:auto;padding:0 14px 24px;scrollbar-width:thin;scrollbar-color:#b3cac7 transparent;overscroll-behavior:contain}
.msg{display:flex;flex-direction:column;align-items:flex-end;gap:5px;margin:13px 0}
.msg.guest{align-items:flex-start}.speaker{font-size:11px;color:#526e70;letter-spacing:.01em}
.bubble,.quote{max-width:92%;background:var(--bubble);padding:10px 13px;border-radius:15px 4px 15px 15px;overflow-wrap:anywhere;white-space:pre-wrap;line-height:1.68}
.guest .bubble{background:white;border-radius:4px 15px 15px}.advisor .bubble{background:#fce6c7}
.target .bubble{outline:2px solid #138776}.target .speaker{font-weight:bold;color:#086251}
.photo{padding:0;overflow:hidden;width:270px;max-width:92%;border:0;background:#dae5e1;border-radius:12px}
.photo img{width:100%;height:170px;object-fit:contain;display:block}
.event,.gap{color:#536b70;text-align:center;font-size:12px;margin:10px auto}.event span{display:inline-block;padding:3px 10px;background:#ffffffbd;border-radius:12px}
.gap{margin:0;background:#fff4df;color:#774b20;width:100%;padding:5px}.gap:empty{display:none}
.quote{background:#fbfffd;font-size:12px;border:1px solid #b7d1ca;text-align:left}.quote p{margin:.5em 0}
.review{padding:9px 11px;margin:9px 0;border-radius:8px;background:#fff5df;border-left:3px solid #d89b40;color:#684218;font-size:13px;overflow-wrap:anywhere;white-space:pre-wrap}
.empty{padding:25% 12%;color:#526d72;text-align:center}.empty p{margin:8px 0}footer{padding:9px 0;justify-content:space-between}footer button{font-size:13px}
dialog{border:0;border-radius:16px;padding:20px;max-width:min(94vw,580px);color:inherit}dialog::backdrop{background:#142a30c4}dialog p{margin:12px 0}#photo{background:#0c2328;padding:6px;text-align:center;max-width:95vw;max-height:96vh}#photo img{display:block;max-width:90vw;max-height:82vh;margin:0 auto 6px}#photo button{color:#183535}#evidence p{overflow-wrap:anywhere;font-size:12px;color:#526e70}
@media(max-width:1030px){
main{max-width:650px;padding:0 10px}#phones{display:flex;gap:0}article{flex:1;border-radius:14px}article:not(.active){display:none}
.tabs{display:flex;margin:0 0 8px}.tabs button{flex:1;font-size:13px;padding:6px 1px}
header{height:auto;padding:7px 0 5px;gap:3px;flex-wrap:wrap}h1{font-size:16px}.detail{display:none}header button{margin-left:auto}
#total{display:block;order:3;flex-basis:100%;font-size:11px}
nav{flex-direction:column;align-items:stretch;gap:6px;padding:8px 0}#runs{gap:4px}#runs button{flex:1;padding:5px 2px;font-size:clamp(11px,3vw,13px)}
#note{padding:7px 9px;display:block;line-height:1.5}#note p{max-height:10vh;display:inline-block;vertical-align:top;width:calc(100% - 5em)}
#note b{display:inline-block;width:5em}#moves{margin-top:5px;max-height:6vh;overflow:auto}
.bar{gap:5px;margin:8px 0}.bar button{font-size:13px;padding:7px 8px}#turn{padding:7px 3px;font-size:13px}
.cap{padding:8px 11px 3px}.stats{padding:0 11px 7px}.screen{padding:0 11px 20px}
footer{padding:5px 0}footer button{padding:4px 8px}header button{padding:5px 8px;font-size:12px}
}
@media(max-height:620px){main{min-height:610px}}
</style></head>
<body><main>
<header><h1><strong>China2Go</strong>　接待对照</h1><small id="total"></small><button id="about">阅读说明</button></header>
<nav><select aria-label="选择历史会话" id="cases"></select><div id="runs"></div></nav>
<div id="note"><b></b><p></p><div id="moves"></div></div>
<div class="bar"><button class="primary" id="focus">关键轮</button><button id="first">开场</button>
<button id="back" aria-label="上一轮">‹</button><select id="turn" aria-label="客户原话"></select>
<button id="next" aria-label="下一轮">›</button><button id="end">结尾</button></div>
<div class="tabs"></div><section id="phones" aria-label="会话对照"></section>
<footer><span>内部演练 · 未发送<span class="detail">　按历史客户原话连续演练，后续输入不代表客户对新回复的反应。时间为北京时间。</span></span>
<button id="more">下一条会话 →</button></footer>
</main>
<dialog id="aboutBox"><h2>如何核对</h2><p id="counts"></p>
<p>点击关键轮按同一轮客户输入定位。原会话保留连续短消息，演练将同一轮合并。定时评估按各自发生顺序列出。两边回复不同可能改变后续语境。</p>
<p>1.0 只保留已脱敏、可归属的公开消息。历史图片缺少原件时只显示附件数量。所报价格只用于历史对照。2.0 的图文取自演练展示记录，报价卡只摘录价目，条件请结合原话查看。</p>
<p>顶部按每条会话的最新一次尝试统计。箭头对比同一批跑完的会话在上轮 2.0 和本轮 2.0 中有邀请回执的会话数，不代表真实留资。中断次数和先前的回复保留在各次演练中。本轮默认选最新尝试，即使中途失败也保留。第 1 次为首测，第 2 次为复测，第 3 次为沿用复测候选的重连。只列出有实际记录的尝试，可逐次切换。结果完整只表示演练跑完。浅黄色标注为开发点评，不计入对客文案。邀请按有记录的动作统计，跟进按定时评估中有展示内容的次数统计。</p>
<p>脱敏开发集不计入独立盲验。未向客户发送演练消息。</p>
<details><summary>版本与文件摘要</summary><div id="evidence"></div></details>
<button class="primary" onclick="this.closest('dialog').close()">返回对照</button></dialog>
<dialog id="photo"><img alt="产品图预览"><button onclick="this.closest('dialog').close()">关闭预览</button></dialog>
<script type="application/json" id="data">/*DATA*/</script>
<script>
const $=s=>document.querySelector(s),data=JSON.parse($('#data').textContent);
const titles=['1.0 原对话','2.0 上轮','2.0 本轮'];
const tags={full:'连续演练',partial:'未完成',node:'单轮演练',history:'历史记录',missing:'本轮未测'};
const runs=data.chats.flatMap(c=>c.attempts);
const tested=data.chats.filter(c=>c.attempts.length).length;
const failures=data.chats.filter(c=>c.attempts.some(r=>r.failed)).length;
const finished=data.chats.filter(c=>c.attempts.at(-1)?.kind==='full'&&!c.attempts.at(-1)?.failed);
const invited=which=>finished.filter(c=>which(c).stats?.invite>0).length;
const total='已跑完 '+finished.length+' / '+tested+' 条 · 有邀联的会话 '+invited(c=>c.old)+' → '+invited(c=>c.attempts.at(-1))+' 条';
$('#total').textContent=total;
$('#counts').textContent=total+'。开发集共 '+data.planned+' 条，本批已测 '+tested+' 条。共 '+runs.length+' 次演练，'+runs.filter(r=>r.kind==='full'&&!r.failed).length+' 次跑完，'+failures+' 条会话曾有中断。';
let chat,versions,shown=2,selected=0,index=1,ending=false;
function el(parent,tag,value,cls){
 const node=document.createElement(tag);
 if(value!=null)node.textContent=value;
 if(cls)node.className=cls;
 parent.append(node);return node;
}
function selectPanel(i){
 shown=i;
 Array.from($('#phones').children).forEach((e,k)=>e.classList.toggle('active',k===i));
 Array.from($('.tabs').children).forEach((e,k)=>{e.classList.toggle('on',k===i);e.setAttribute('aria-pressed',k===i)});
}
function item(parent,x){
 if(x.text!=null)el(parent,'div',x.text,'bubble');
 if(x.missing)el(parent,'div','历史附件 × '+x.missing+' · 缺少原件','bubble');
 if(x.image){
  const photo=el(parent,'button',null,'photo'),img=el(photo,'img');
  img.alt='查看已展示的产品图';img.src=data.images[x.image];
  photo.onclick=()=>{$('#photo img').src=img.src;$('#photo').showModal()};
 }
 if(x.prices){
  const box=el(parent,'div',null,'quote');
  el(box,'strong',x.prices.length?(x.basis||'报价')+' · 卡片摘录':'报价卡 · 无可追溯金额');
  for(const p of x.prices){
   const group=p.party_min?[p.party_min,p.party_max].filter(Boolean).join('–')+' 位':'';
   const price=[p.currency,p.amount,({person:'每人',group:'每团',room:'每间'})[p.unit]||p.unit].join(' ');
   el(box,'p',[p.type,group,price,[p.valid_from,p.valid_until].filter(Boolean).join(' 至 ')].filter(Boolean).join(' · '));
  }
 }
}
function event(parent,value){el(el(parent,'div',null,'event'),'span',value)}
function msg(screen,who,when,i,anchor){
 const box=el(screen,'div',null,'msg '+who);
 if(anchor)box.dataset.turn=anchor;
 const label=who==='guest'?'客户':who==='advisor'?'推测为人工':i?'2.0 演练':'1.0 AI';
 el(box,'span',label+'　'+(when||''),'speaker');return box;
}
function draw(version,i){
 const phone=el($('#phones'),'article'),top=el(phone,'div',null,'cap');
 el(top,'h2',titles[i]);el(top,'span',(version.state||tags[version.kind])+(version.digest?' · '+version.digest.slice(0,7):''),'flag '+version.kind);
 const a=version.actors||{},s=version.stats||{};
 el(phone,'div',!i?'客户 '+(a.guest||0)+' 条　AI '+(a.agent||0)+' 条　推测人工 '+(a.advisor||0)+' 条':
  version.kind==='missing'?'无本轮回复，不计入已完成':
  '完整介绍 '+(s.intro||0)+' 次　展示 '+(s.images||0)+' 图　邀联 '+(s.invite||0)+' 次　跟进 '+(s.follow||0)+' 次','stats');
 el(phone,'div',null,'gap');
 const view=el(phone,'div',null,'screen');view.tabIndex=0;view.setAttribute('aria-label',titles[i]);
 if(version.kind==='missing'){
  const b=el(view,'div',null,'empty');el(b,'b','尚无本轮演练结果');el(b,'p','可先查看 1.0 原对话与 2.0 上轮记录。');return;
 }
 for(const r of version.turns){
  const group=el(view,'div');if(r.key)group.dataset.key=r.key;
  if(r.guest!=null)item(msg(group,'guest',r.at,i,r.anchor),{text:r.guest});
  if(r.scheduled)event(group,r.at+' · 定时评估 '+r.key.slice(1));
  if(r.items.length){
   const b=msg(group,r.who,r.at,i,i?null:r.anchor);
   r.items.forEach(x=>item(b,x));
  }
  (r.events||[]).forEach(x=>event(group,x));
  if(r.review)el(group,'div','开发复核 · '+r.review,'review');
 }
 if(version.kind==='partial')event(view,(version.state||'演练未完成')+' · 仅展示已记录内容');
}
function jump(at,bottom=false){
 index=at;ending=bottom;
 $('#turn').value=index;$('#back').disabled=index===1;$('#next').disabled=index===chat.inputs.length;
 document.querySelectorAll('.screen').forEach((screen,i)=>{
  const anchor=screen.querySelector('[data-turn="'+index+'"]');
  screen.querySelectorAll('.target').forEach(node=>node.classList.remove('target'));
  if(anchor)anchor.classList.add('target');
  screen.previousElementSibling.textContent=!anchor&&versions[i].kind!=='missing'?'缺少第 '+index+' 轮，仅显示已有记录':'';
  if(screen.clientHeight===0)return;
  if(!anchor||bottom)screen.scrollTop=screen.scrollHeight;
  else screen.scrollTop+=anchor.getBoundingClientRect().top-screen.getBoundingClientRect().top-8;
 });
}
function toNote(key){
 const v=versions[2],k=v.turns.findIndex(r=>r.key===key);
 const source=v.turns.slice(0,k+1).filter(r=>r.anchor).pop();
 selectPanel(2);jump(source?.anchor||1);
 const screen=document.querySelectorAll('.screen')[2];
 const note=screen.querySelector('[data-key="'+key+'"] .review');
 screen.scrollTop+=note.getBoundingClientRect().bottom-screen.getBoundingClientRect().bottom+28;
}
function show(pos,current,at){
 selected=pos;chat=data.chats[pos];$('#cases').value=pos;
 current=current||chat.attempts.at(-1)||{kind:'missing',turns:[]};
 versions=[chat.history,chat.old,current];
 for(const id of ['#runs','#turn','#phones','#moves','#evidence'])$(id).replaceChildren();
 if(chat.attempts.length>1||current.number>1){
  for(const a of chat.attempts){
   const b=el($('#runs'),'button','第'+a.number+'次 · '+(a.state||tags[a.kind]),a===current?'on':null);
   b.title=['首次演练','修订后复测','同配置重连'][a.number-1];
   b.setAttribute('aria-pressed',a===current);b.onclick=()=>{selectPanel(2);show(pos,a,index)};
  }
 }
 $('#note b').textContent=current.summary?'开发复核':'复核重点';
 $('#note p').textContent=current.summary||chat.question;
 current.turns.filter(t=>t.review).forEach(r=>{
  const label=r.scheduled?'定时 '+r.key.slice(1):'第 '+r.key+' 轮';
  el($('#moves'),'button',label).onclick=()=>toNote(r.key);
 });
 chat.inputs.forEach((s,n)=>el($('#turn'),'option','第 '+(n+1)+' 轮　'+s.replace(/\s+/g,' ').slice(0,90)).value=n+1);
 versions.forEach(draw);
 for(const v of [chat.old,...chat.attempts]){
  el($('#evidence'),'p',(v===chat.old?'上轮':'本轮第 '+v.number+' 次')+' · DeepSeek Flash · 版本 '+v.digest+' · 记录 SHA256 '+v.sha256);
 }
 selectPanel(shown);jump(at||chat.focus);
}
data.chats.forEach((c,i)=>{
 const last=c.attempts.at(-1);
 el($('#cases'),'option','#'+c.id+'　'+c.title+'　· '+(last?(last.state||tags[last.kind]):'本轮未测')).value=i;
});
titles.forEach((title,i)=>el($('.tabs'),'button',title).onclick=()=>{selectPanel(i);jump(index,ending)});
$('#about').onclick=()=>$('#aboutBox').showModal();
$('#first').onclick=()=>jump(1);$('#end').onclick=()=>jump(chat.inputs.length,true);
$('#back').onclick=()=>jump(index-1);$('#next').onclick=()=>jump(index+1);
$('#focus').onclick=()=>jump(chat.focus);$('#turn').onchange=e=>jump(+e.target.value);
$('#more').onclick=()=>show((selected+1)%data.chats.length);$('#cases').onchange=e=>show(+e.target.value);
window.matchMedia('(max-width:1030px)').addEventListener('change',()=>jump(index,ending));
show(0);
</script></body></html>"""


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--new-dir', type=Path, default=TRIAL)
    parser.add_argument('--retest-dir', type=Path, default=RETEST)
    parser.add_argument('--reconnect-dir', type=Path, default=RECONNECT)
    parser.add_argument('--output', type=Path, default=WORK/'接待对照.html')
    parser.add_argument('--notes', type=Path)
    parser.add_argument('--pin-notes', action='store_true')
    parser.add_argument('--include-missing', action='store_true', help='Preview untested cases, explicitly labeled')
    print(build(**vars(parser.parse_args())))
