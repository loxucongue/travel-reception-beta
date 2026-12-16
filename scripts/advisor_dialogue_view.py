"""Offline phone comparison of Flash development runs.

python -m scripts.advisor_dialogue_view [--revised | --pairs]
Optional private/advisor-coaching-20261216/点评.json:
{"summary":"本批摘要", "highlight":"优先看第5轮", "nodes":{"870:5:original":"固定节点点评"},
 "trial":{"870":{"summary":"整段点评","turns":{"1":"第1轮","s1":"第1次定时评估"}}}}
Only the current responses are annotated. Earlier historical views are read-only.
"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path

from beta.config import digest
from scripts.advisor_decisions_view_20261216 import add_review, make_branch
from scripts.advisor_dialogue_candidate import PIN
from scripts.advisor_dialogue_check import paths
from scripts.replay_chat import ROOT, load
from scripts.tibet_compare_20261216 import CASES, branch, history, redact

WORK = ROOT / 'private/advisor-coaching-20261216'
VARIANTS = ('original', 'invited', 'declined')
TITLES = {cid: (title, focus) for _, cid, title, focus, _ in CASES}


def private(path):
    path = Path(path).resolve()
    if (ROOT / 'private').resolve() not in path.parents:
        raise ValueError('Private files only')
    return path


def read_requests(rows, snapshot, mode):
    if rows is None:
        return None
    result = []
    if not isinstance(rows, list):
        raise ValueError('Unexpected request evidence')
    for row in rows:
        names = row['automatic']
        illustration = row.get('illustration') or ''
        if (not isinstance(names, list) or not all(isinstance(n, str) for n in names)
                or not isinstance(illustration, str) or type(row['explicit']) is not bool):
            raise ValueError('Unexpected request evidence')
        # Only the audited, mode-scoped line and contrast are safe to show.
        # Neither the raw tool output nor an entire customer prompt is embedded.
        item = dict(automatic=[redact(n) for n in names],
                    illustration=redact(illustration), explicit=row['explicit'])
        if illustration:
            reference, = [e for e in snapshot['config']['advisor_examples']
                          if e['mode'] == mode and e['situation'] == illustration]
            if ('occasion' in row and row['occasion'] != reference['occasion']
                    or row['explicit'] and names or not row['explicit'] and len(names) != 1):
                raise ValueError('Ambiguous teaching example')
            line = reference['sample'] if row['explicit'] else reference.get('service_line') or reference['sample']
            item.update(example=redact(line), contrast=redact(reference['contrast']))
            if reference.get('help'):
                item['help'] = redact(reference['help'])
        result.append(item)
    return result


def measure(value):
    if value is None:
        return
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError('Invalid elapsed time or cost')
    return value


def single(run, case, before, snapshot, images, checkpoint):
    cid, turn, variant = run['case'], run['turn'], run['variant']
    if (variant not in VARIANTS or type(turn) is not int or not 1 <= turn <= len(case['turns'])
            or cid != case['source_conversation_id'] or run['model'] != 'deepseek-flash'
            or run['source_sha256'] != before['sha256'] or run['digest'] != snapshot['digest']):
        raise ValueError('Mismatched Flash node or prior conversation')
    row = run['row']
    if row.get('source_turn', turn) != turn or row.get('sent'):
        raise ValueError('Unexpected node or send')
    if variant == 'original' and row.get('synthetic_branch'):
        raise ValueError('A synthetic branch is not the original node')
    synthetic = row.get('synthetic_branch')
    if variant != 'original' and (not synthetic or synthetic.get('synthetic') is not True
                                  or synthetic.get('role') != ('assistant' if variant == 'invited' else 'user')):
        raise ValueError('Synthetic context required for changed history')
    tape = dict(case=case, dialogue=[dict(row, source_turn=turn)],
                digest=run['digest'], model_spec=snapshot['model_spec'], scope='node')
    media = {item['id']:item for item in snapshot['catalog']['materials']}
    result = branch(tape, case, media, images, ROOT / 'data/blobs')
    result.update(digest=run['digest'], variant=variant, focus=turn,
                  seconds=measure(run.get('seconds')), cost=measure(run.get('cost_cny')),
                  failed=bool(row.get('error') or row['job_status'] != 'completed'))
    message, = result['turns']
    message.update(key=str(turn), requests=read_requests(run.get('requests'), snapshot, case['mode']))
    if synthetic:
        message['simulated'] = redact(synthetic['content'])
    invitations = row.get('new_invitations')
    if invitations is not None and invitations != result['stats'].get('invite', 0):
        raise ValueError('New invitations differ from attributed receipts')
    if message['items'] and '选择等待 · 未发消息' in message['events']:
        message['events'].remove('选择等待 · 未发消息')
        message['events'].append('展示后选择等待')
    if checkpoint:
        if not isinstance(checkpoint, str):
            raise ValueError('Expected developer note text')
        message['review'] = redact(checkpoint)
    return result


def collect(*, revised=False, pairs=False):
    if revised and pairs:
        raise ValueError('Select exactly one candidate')
    variant = 'pairs' if pairs else 'revised' if revised else 'trial'
    prefix = '' if variant == 'trial' else variant + '-'
    flash = private(WORK / 'flash')
    trial_dir = flash / variant
    node_dir = flash / (prefix + 'nodes')
    note_file = private(WORK / ('对照点评.json' if pairs else '修订点评.json' if revised else '点评.json'))
    notes = load(note_file) if note_file.is_file() else {}
    coverage_file = private(flash / (prefix + 'coverage.json'))
    coverage = load(coverage_file) if coverage_file.is_file() else {}
    if set(notes) - {'nodes', 'trial', 'summary', 'highlight'}:
        raise ValueError('Unknown review category')
    snapshot = load(private(trial_dir / 'candidate.json'))
    if (snapshot['digest'] == PIN or snapshot['digest'] != digest({k:v for k,v in snapshot.items() if k != 'digest'})
            or not snapshot['trial_only'] or snapshot['model_spec']['model'] != 'deepseek-flash'):
        raise ValueError('Expected a new frozen Flash rehearsal')
    records, node_keys, trials = {}, set(), set()
    for path in sorted(node_dir.glob('*.json')):
        path = private(path)
        raw = path.read_bytes()
        run = json.loads(raw)
        key = f"{run['case']}:{run['turn']}:{run['variant']}"
        if key in node_keys:
            raise ValueError('Duplicate node')
        node_keys.add(key)
        records.setdefault(run['case'], []).append((run, key, sha256(raw).hexdigest()))
    full = {}
    for path in sorted((trial_dir / 'D').glob('*-B-*.json')):
        path = private(path)
        cid = int(path.name.split('-')[0])
        if cid in full:
            raise ValueError('Ambiguous continuous attempt')
        full[cid] = path
        trials.add(str(cid))
    if pairs and full:
        from scripts.advisor_coaching_coverage import verify
        verified, _ = verify(flash)
        if verified != coverage:
            raise ValueError('Refresh trace coverage before including full conversations')
    if (set(notes.get('nodes', {})) - node_keys or set(notes.get('trial', {})) - trials
            or set(coverage) - trials):
        raise ValueError('Evidence has no corresponding run')
    cache, images, chats = {}, {}, []
    for archived in paths():
        archived = private(archived)
        cid = int(archived.stem.split('-')[0])
        if cid not in records and cid not in full:
            continue
        case = load(archived)['case']
        if (case.get('held_out') is not False or case.get('privacy_review') != 'reviewed'
                or case['source_conversation_id'] != cid):
            raise ValueError('Only reviewed development conversations')
        before = make_branch(archived, case, cache, images)
        if before['digest'] != PIN or before['kind'] != 'full':
            raise ValueError('Unexpected historical candidate or incomplete dialogue')
        title, focus = TITLES[cid]
        nodes = []
        for run, key, checksum in records.pop(cid, []):
            view = single(run, case, before, snapshot, images, notes.get('nodes', {}).get(key))
            view['sha256'] = checksum
            nodes.append(view)
        nodes.sort(key=lambda n: (n['focus'] != focus, n['focus'], VARIANTS.index(n['variant'])))
        trial = None
        if cid in full:
            trial = make_branch(full.pop(cid), case, cache, images, 1)
            if trial['digest'] != snapshot['digest']:
                raise ValueError('Continuous replay used another candidate')
            requests = coverage.get(str(cid), {})
            if set(requests) - {t['key'] for t in trial['turns']}:
                raise ValueError('Unexpected request turn')
            for t in trial['turns']:
                t['requests'] = read_requests(requests.get(t['key']), snapshot, case['mode'])
            note = notes.get('trial', {}).get(str(cid))
            if note:
                add_review(trial, note)
        chats.append(dict(id=cid, title=title, focus=focus, inputs=[redact(x) for x in case['turns']],
                          history=history(case), before=before, nodes=nodes, trial=trial))
    if records or full or not chats:
        raise ValueError('Missing runs or unverified historical case')
    return dict(release=snapshot['digest'], revised=revised, pairs=pairs, chats=chats, images=images,
                summary=redact(notes.get('summary', '')), highlight=redact(notes.get('highlight', '')))


def build(*, revised=False, pairs=False):
    report = collect(revised=revised, pairs=pairs)
    name = '顾问回复实测.html' if pairs else '修订版回复对照.html' if revised else '新版回复对照.html'
    target = private(WORK / name)
    if target.parent != WORK.resolve() or target.name != name:
        raise ValueError('Unexpected output location')
    data = json.dumps(report, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    target.write_text(PAGE.replace('/*DATA*/', data), 'utf8')
    return target


PAGE = r"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>新版回复对照 · China2Go</title>
<style>
*{box-sizing:border-box}body{margin:0;font:14px/1.55 system-ui,"Microsoft YaHei",sans-serif;color:#17304b;background:#f3f6f8;--line:#dce4e8;--muted:#556d80;--ink:#006553}
button,select{font:inherit;cursor:pointer;color:inherit;background:white;border:1px solid var(--line);padding:7px 11px;border-radius:9px;min-width:0}
button:disabled{cursor:default;opacity:.44}button:not(:disabled):hover,select:hover{border-color:#72968e}button:focus-visible,select:focus-visible{outline:3px solid #589eec}
button.on{background:var(--ink);border-color:var(--ink);color:white;font-weight:600}
header,.toolbar,.switch,.choices,.title,.foot,.tabs,.cap,.head{display:flex;align-items:center;gap:8px;min-width:0}
header{border-bottom:1px solid var(--line);background:white;padding:11px clamp(10px,2vw,28px)}
h1,h2,h3,p{margin:0}h1{font-size:18px}h2{font-size:16px}h3{font-size:15px}
header b{font-size:18px;color:var(--ink);margin-right:9px}header span,.grow{margin-right:auto}
header span,.muted,.foot,.speaker,.flag{color:var(--muted)}header span{padding-left:9px}
main{height:100vh;height:100dvh;display:flex;flex-direction:column;min-height:540px}
.panel{max-width:1640px;margin:0 auto;display:flex;flex-direction:column;width:100%;min-height:0;flex:1;padding:12px clamp(10px,2vw,28px) 9px;gap:10px}
.toolbar{justify-content:space-between}.switch{gap:4px;background:#e6ecef;border-radius:10px;padding:3px}
.switch button{background:transparent;border:none;font-weight:500;padding:6px 11px}.switch button.on{background:#fff;color:var(--ink);box-shadow:0 1px 3px #1334331a;font-weight:700}
#cases{flex:1;font-weight:600}#turn{flex:1;max-width:610px}.choices{flex:1;justify-content:flex-end}
.choices button{white-space:nowrap}.choices button:not(.on){background:#ffffffa6}
.title{justify-content:space-between;gap:12px;flex-wrap:wrap}.title h2{margin-right:auto}
#hint{color:var(--muted);font-size:13px;margin-left:2px}.tabs{display:none}
#phones{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;flex:1;min-height:0}
article{border:1px solid var(--line);background:#edf1f4;border-radius:15px;display:flex;flex-direction:column;min-height:0;overflow:hidden}
article.fresh{border:1px solid #74b8a4;background:#e9f3f0;box-shadow:0 4px 12px #084b3b0a}
.cap{padding:11px 14px;border-bottom:1px solid var(--line);background:white;justify-content:space-between;flex-wrap:wrap;gap:3px}
.fresh .cap h2{color:var(--ink)}.flag{font-size:12px}.warn{color:#a43c17}
.screen{flex:1;overflow-y:auto;scrollbar-width:thin;overscroll-behavior:contain;padding:9px 14px 18px;overflow-wrap:anywhere}
.block{padding-top:4px}.line{display:flex;flex-direction:column;gap:6px;margin:6px 0 15px;align-items:flex-end}
.line.guest{align-items:flex-start}.speaker{font-size:12px}.bubble,.quote{font-size:15px;line-height:1.66;width:fit-content;max-width:92%;padding:9px 13px;white-space:pre-wrap;background:#d9e7f2;border-radius:14px 4px 14px 14px}
.fresh .bubble,.fresh .quote{background:#c5eedb;color:#103d31}.guest .bubble{background:white;color:#172f46;border-radius:4px 14px 14px 14px}
.block.mark .guest .bubble{box-shadow:0 0 0 1px #78afa3}.event,.jump{font-size:12px;text-align:center;color:var(--muted);padding:4px}
.event span{background:#ffffffb8;display:inline-block;border-radius:8px;padding:3px 9px}
.jump{display:block;margin:0 auto 7px}.photo{border:0;padding:0;border-radius:12px;overflow:hidden;max-width:85%}
.photo img{display:block;object-fit:contain;width:240px;height:165px;max-width:100%}
.quote p{border-top:1px solid #3064501f;margin-top:4px;padding-top:5px;font-size:13px}
.review,.notice{border:1px solid #f2dfaf;background:#fff8e6;color:#744920;border-radius:10px;padding:10px 12px;margin:10px 0;font-size:14px;white-space:pre-wrap}
.review b{display:block;font-size:12px;margin-bottom:4px}.notice{margin:0 0 7px}
.req{font-size:13px;text-align:left;color:var(--ink);background:#ffffffd9;border:1px solid #b6dbd1;border-radius:10px;margin:2px 0 10px;width:100%;padding:9px 12px}
.req:after{content:"›";float:right;font-weight:700}.foot{font-size:13px;justify-content:space-between}
dialog{border:none;border-radius:18px;padding:19px;width:min(540px,94vw);max-height:86dvh;color:inherit;overflow-wrap:anywhere}
dialog::backdrop{background:#0e243ca8}.head{justify-content:space-between;margin-bottom:10px}.head button{padding:4px 12px}
dialog p{margin:9px 0}dialog code{font-size:12px;display:block;color:var(--muted)}dialog section{padding:12px 0;border-top:1px solid var(--line)}
#photo{width:fit-content;padding:10px;max-height:96dvh}#photo img{display:block;max-width:85vw;max-height:75dvh;object-fit:contain}
#photo button{display:block;margin:9px auto 0}#brief{text-align:left;background:#fff8e8;border:1px solid #ebd7a0;color:#77511e;padding:6px 10px}
#brief strong,#brief span{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
#brief strong{color:#754512}#brief:after{content:'›';float:right;font-size:18px;margin:-26px 0 0 0}
#brief strong,#brief span{padding-right:15px}
@media(max-width:1050px){
 #phones{grid-template-columns:minmax(0,1fr)}article{display:none}article.active{display:flex}
 .tabs{display:flex;gap:4px}.tabs button{flex:1;padding:5px 0}header span{display:none}h1{flex:1}
 .toolbar{flex-wrap:wrap}.title{gap:5px}.screen{padding:9px clamp(10px,3vw,29px) 15px}
}
@media(max-width:740px){
 .panel{padding:8px 9px 5px;gap:7px}header{padding:8px 11px;gap:3px}h1,header b{font-size:16px}
 button,select{padding:6px 9px;font-size:13px}#cases{flex-basis:100%;order:-1}
 .switch{flex:1}.switch button{padding:5px 4px;flex:1;white-space:nowrap}.choices{justify-content:flex-start;flex:0 1 100%;gap:5px}
 .toolbar,.title{gap:6px}#turn{max-width:100%}.choices button{padding:5px;flex:1}#back,#next{flex:0 0 32px;font-size:16px;padding:2px 5px}.cap{padding:7px 11px}.cap h2{font-size:14px}
 .flag,.foot,#hint{font-size:12px}.foot{gap:3px}.foot button{font-size:12px}.wide{display:none}
 .bubble{max-width:94%;padding:8px 11px}.tabs button{font-size:13px}#hint{overflow-wrap:anywhere}
}
@media(max-width:365px){header b{display:none}.toolbar{gap:3px}.switch button,.choices button{font-size:12px}#turn{font-size:12px}}
</style>
<main>
<header><b>China2Go</b><h1>新版回复对照</h1><span>DeepSeek Flash · 历史客户输入，未向客户发消息</span>
<button id="about">阅读说明</button></header>
<div class="panel">
<div class="toolbar">
<div class="switch"><button id="fixed">固定节点</button><button id="full">连续演练</button></div>
<select id="cases" aria-label="切换客户"></select><button id="marks">看点评</button>
</div>
<div class="title">
<div class="choices"><button id="back" aria-label="上一轮">‹</button><select id="turn" aria-label="切换轮次"></select><button id="next" aria-label="下一轮">›</button></div>
<div id="variants" class="choices"></div>
</div>
<button id="brief" hidden><strong></strong><span></span></button><div id="hint"></div>
<div class="tabs" aria-label="对比版本"></div>
<div id="phones" aria-label="实际聊天回复"></div>
<div class="foot"><span>本地演练 · 未发送<span class="wide">　点开新版消息下方的「模型输入」核对实际加载内容</span></span>
<button id="critical">关键轮</button><button id="more">下一位客户 →</button></div>
</div>
</main>
<dialog id="detail"><div class="head"><h2></h2><button>关闭</button></div><div id="contents"></div></dialog>
<dialog id="photo"><img alt="已展示的产品图"><button>关闭预览</button></dialog>
<script type="application/json" id="data">/*DATA*/</script>
<script>
const $=s=>document.querySelector(s),all=s=>Array.from(document.querySelectorAll(s));
const data=JSON.parse($('#data').textContent);
const titles=['1.0 原对话','2.0 改造前',data.pairs?'2.0 最新实测':data.revised?'2.0 修订后':'2.0 改造后'];
if(data.pairs){$('h1').textContent='顾问回复实测';document.title='顾问回复实测 · China2Go';}
else if(data.revised){$('h1').textContent='修订版回复对照';document.title='修订版回复对照 · China2Go';}
const variants={original:'原始情境',invited:'已邀联',declined:'已拒绝'};
const skills={contact:'联系邀请',consultation:'咨询接待',pricing:'核价',reengagement:'沉默跟进',introduction:'完整介绍'};
const nodeCount=data.chats.reduce((n,c)=>n+c.nodes.length,0),trials=data.chats.filter(c=>c.trial).length;
let fixed=nodeCount>0,chat,current,at,variant,active=2,turns,group;
function add(parent,tag,value,cls){
 const node=document.createElement(tag);
 if(cls)node.className=cls;
 if(value!=null)node.textContent=value;
 parent.append(node);return node
}
function button(parent,label,action,cls){
 const b=add(parent,'button',label,cls);b.onclick=action;return b
}
function on(b,state){b.classList.toggle('on',state);b.setAttribute('aria-pressed',state)}
function dialog(title){
 $('#detail h2').textContent=title;$('#contents').replaceChildren();$('#detail').showModal();return $('#contents')
}
$('#detail button').onclick=()=>$('#detail').close();
$('#photo button').onclick=()=>$('#photo').close();
function describe(t){
 const list=t.requests;
 const h=dialog('模型输入 · '+turnLabel(t));
 if(!list){add(h,'p','本条没有逐请求记录，无法据此判断加载情况。');return}
 add(h,'p','以下为发送给模型的内容记录。模型看到了经验，不代表它采纳了建议。回答是否自然请结合原话判断。','muted');
 if(!list.length)add(h,'p','本条未记录模型请求。');
 list.forEach((r,i)=>{
  const box=add(h,'section');
  add(box,'h3','请求 '+(i+1)+' / '+list.length);
  add(box,'p','自动判断经验　'+(r.automatic.map(v=>skills[v]||v).join('、')||'未附加'));
  add(box,'p','案例示范　'+(!r.illustration?'未附加':r.explicit?'主动读取后可见':'自动提供'));
  if(r.illustration){
   add(box,'p','示范情境　'+r.illustration);
   if(r.help)add(box,'p','判断方法　'+r.help);
   add(box,'div',r.example,'notice');
   add(box,'p','对照情境　'+r.contrast);
  }
  if(!r.illustration&&r.explicit)add(box,'p','有显式读取记录，该请求未附示范正文。','muted');
 });
 add(h,'p','黄底显示该请求对应的示范。自动提供时优先使用服务短句，主动读取时提供完整示范。请在聊天气泡查看实际回复。','muted')
}
function event(parent,value){add(add(parent,'div',null,'event'),'span',value)}
function item(parent,x){
 if(x.text!=null)add(parent,'div',x.text,'bubble');
 if(x.missing)add(parent,'div','历史附件 × '+x.missing+' · 缺少原件','bubble');
 if(x.image){
  const b=button(parent,'',()=>{$('#photo img').src=data.images[x.image];$('#photo').showModal()},'photo');
  const img=add(b,'img');img.alt='查看已展示的产品图';img.src=data.images[x.image];
 }
 if(x.prices){
  const box=add(parent,'div',null,'quote');
  add(box,'strong',x.prices.length?(x.basis||'报价')+' · 卡片摘录':'报价卡 · 无可追溯金额');
  for(const p of x.prices){
   const group=p.party_min?[p.party_min,p.party_max].filter(Boolean).join('–')+' 位':'';
   const price=[p.currency,p.amount,({person:'每人',group:'每团',room:'每间'})[p.unit]||p.unit].join(' ');
   add(box,'p',[p.type,group,price,p.dates?.join('、')||[p.valid_from,p.valid_until].filter(Boolean).join(' 至 ')].filter(Boolean).join(' · '));
  }
 }
}
function line(parent,who,when,i){
 const box=add(parent,'div',null,'line '+who);
 const label=who==='guest'?'客户':who==='advisor'?'推测为人工':i===2?'新版 Flash':i?'改造前 Flash':'1.0 AI';
 add(box,'span',label+(when?'　'+when:''),'speaker');return box
}
function turnLabel(t){return t.scheduled?'第 '+t.key.slice(1)+' 次定时评估':'第 '+t.key+' 轮'}
function paint(panel,version,i){
 const screen=add(panel,'div',null,'screen');screen.tabIndex=0;screen.setAttribute('aria-label',titles[i]);
 let anchor=0;
 for(const t of version.turns){
  if(t.anchor)anchor=t.anchor;
  if(fixed&&(anchor!==at||t.scheduled))continue;
  const block=add(screen,'div',null,'block');
  if(t.anchor)block.dataset.turn=t.anchor;
  if(t.key)block.dataset.key=t.key;
  if(t.simulated)add(block,'div','模拟前情 · '+(variant==='invited'?'顾问':'客户')+'　'+t.simulated,'notice');
  if(t.guest!=null)item(line(block,'guest',t.at,i),{text:t.guest});
  if(t.scheduled)event(block,[t.at,turnLabel(t)].filter(Boolean).join(' · '));
  if(t.items.length){
   const sender=line(block,t.who,t.at,i);t.items.forEach(x=>item(sender,x))
  }
  (t.events||[]).forEach(x=>event(block,x));
  if(i===2){
   if(t.review){const review=add(block,'div',null,'review');add(review,'b','开发点评');add(review,'div',t.review)}
   if(t.requests?.length){
    const n=t.requests.length,hasExample=t.requests.some(r=>r.illustration);
    const label=hasExample?'可见案例示范':t.requests.some(r=>r.automatic.length)?'有判断经验':'未附案例';
    button(block,'模型输入 · '+n+' 次请求 · '+label,()=>describe(t),'req')
   }else if(t.requests==null)event(block,'逐请求证据未提供');
  }
 }
 if(i===2&&(version.failed||version.kind==='partial'))event(screen,'演练未完成 · 仅显示已有记录');
}
function draw(v,i){
 const panel=add($('#phones'),'article',null,i===2?'fresh':''),top=add(panel,'div',null,'cap');
 add(top,'h2',titles[i]);
 let flag=i===0?'历史公开消息':i===1?'历史演练':v.failed?'运行失败':fixed?'固定节点':v.kind==='full'?'连续演练完成':'演练未完成';
 if(i===2&&fixed&&variant!=='original')flag+=' · 模拟前置状态';
 add(top,'span',flag,'flag'+(v.failed||v.kind==='partial'?' warn':''));
 paint(panel,v,i)
}
function selectVersion(i){
 active=i;all('#phones article').forEach((p,k)=>p.classList.toggle('active',i===k));
 all('.tabs button').forEach((b,k)=>on(b,k===i));
}
function align(key){
 all('.screen').forEach((screen,i)=>{
  if(!screen.clientHeight)return;
  const a=screen.querySelector('[data-turn="'+at+'"]');
  if(a)a.classList.add('mark');
  const target=(i===2&&key?screen.querySelector('[data-key="'+key+'"]'):null)||a;
  if(target)screen.scrollTop+=target.getBoundingClientRect().top-screen.getBoundingClientRect().top-7;
  else screen.scrollTop=screen.scrollHeight;
 });
}
function jump(n,choice='original',key=null){
 at=n;$('#turn').value=n;
 const v=$('#variants');v.replaceChildren();v.style.display=fixed?'':'none';
 if(fixed){
  const options=chat.nodes.filter(d=>d.focus===at);
  current=options.find(d=>d.variant===choice)||options[0];variant=current.variant;
  for(const o of options)on(button(v,variants[o.variant],()=>{active=2;jump(n,o.variant)}),o===current);
  $('#hint').textContent=variant==='original'?'只复测这一轮，历史对话作参照。未生成后续回复。':
   '仅新版模拟'+(variant==='invited'?'此前已经邀请':'此前已拒绝换平台')+'。两列历史回复仍为原始情境。';
 }else{
  current=chat.trial;
  $('#hint').textContent=(current.kind==='full'&&!current.failed?'完整重放':'部分重放')+' · '+current.count+' / '+chat.inputs.length+' 轮。后续输入沿用客户原话。';
 }
 $('#back').disabled=at===turns[0];$('#next').disabled=at===turns.at(-1);
 $('#marks').disabled=!current.summary&&!current.turns.some(t=>t.review);
 $('#phones').replaceChildren();[chat.history,chat.before,current].forEach(draw);
 selectVersion(active);align(key)
}
function show(c){
 chat=c;active=2;$('#cases').value=c.id;
 turns=fixed?[...new Set(c.nodes.map(v=>v.focus))].sort((a,b)=>a-b):
       c.trial.turns.filter(t=>t.anchor).map(t=>t.anchor);
 if(!turns.length)turns=[1];
 $('#turn').replaceChildren();
 for(const n of turns)add($('#turn'),'option','第 '+n+' 轮　'+c.inputs[n-1].replace(/\s+/g,' ').slice(0,55)).value=n;
 jump(critical());
}
function critical(){return turns.includes(chat.focus)?chat.focus:(fixed?chat.nodes[0].focus:turns[0])}
function setup(single){
 fixed=single;
 group=data.chats.filter(c=>fixed?c.nodes.length:c.trial);
 $('#cases').replaceChildren();
 group.forEach(c=>add($('#cases'),'option','#'+c.id+' · '+c.title).value=c.id);
 on($('#fixed'),fixed);on($('#full'),!fixed);
 $('#more').disabled=group.length===1;
 show(group.find(c=>c===chat)||group[0]);
}
function reviews(){
 const box=dialog('开发点评 · #'+chat.id);
 if(current.summary)add(box,'p',current.summary);
 const marks=add(box,'div');let n=1;
 for(const t of current.turns){
  if(t.anchor)n=t.anchor;
  if(!t.review)continue;
  const focus=n;
  const b=button(marks,'',()=>{$('#detail').close();active=2;jump(focus,variant,t.key)});
  b.style='display:block;text-align:left;margin:8px 0;width:100%';
  add(b,'strong',turnLabel(t)+'　›');add(b,'div',t.review);
 }
}
function about(){
 const d=dialog('怎样阅读这份对照');
 if(data.pairs){
  add(d,'p','当前展示第三轮。电脑上三列并排，手机上可点版本页签切换。下方可回看前两轮的固定节点。');
  for(const [file,label] of [['新版回复对照.html','第一轮 · 示范自动加载'],['修订版回复对照.html','第二轮 · 缩短示范']]){
    const a=document.createElement('a');a.href=file;a.textContent=label;a.style.display='block';d.appendChild(a);
  }
 }
 add(d,'p','固定节点 '+nodeCount+' 个，连续演练 '+trials+' 段。包含已记录的失败或未完尝试。');
 add(d,'p','1.0 保留历史公开消息，人工身份依历史标注推测，旧附件只显示数量。另两列为 DeepSeek Flash 隔离演练。图片取自实际展示记录。');
 add(d,'p','固定节点沿用改造前演练的历史前文，只重做选中轮次。模拟已邀请或已拒绝时，仅新版的前置条件改变。连续演练从头接待，保留实际定时跟进、等待和取消。客户输入沿用历史记录，并非客户对新版的反应。');
 add(d,'p','黄底为开发点评。每次模型请求中可见的经验与案例由输入记录提供，不能据此判断是否采纳。');
 if(fixed&&current.seconds!=null)add(d,'p','当前节点耗时 '+current.seconds.toFixed(1)+' 秒'+(current.cost!=null?'，费用约 '+current.cost.toFixed(4)+' 元':'')+'。');
 for(const [label,v] of [['改造前',chat.before],['改造后',current]]){
  add(d,'h3',label+' · #'+chat.id);
  add(d,'code','候选 '+v.digest);add(d,'code','记录 '+v.sha256);
 }
}
titles.forEach((name,i)=>button($('.tabs'),name,()=>{selectVersion(i);align()}));
if(data.summary||data.highlight){
 $('#brief').hidden=false;
 $('#brief strong').textContent=data.highlight;
 $('#brief span').textContent=data.summary;
 $('#brief').onclick=()=>{
   const content=dialog('开发复核 · '+data.release.slice(0,7));
   if(data.highlight)add(content,'div',data.highlight,'notice');
   if(data.summary)add(content,'p',data.summary);
 }
}
$('#fixed').disabled=!nodeCount;$('#full').disabled=!trials;
$('#fixed').textContent+=' '+nodeCount;$('#full').textContent+=' '+trials;
$('#fixed').onclick=()=>setup(true);$('#full').onclick=()=>setup(false);
$('#cases').onchange=e=>show(group.find(c=>c.id===Number(e.target.value)));
$('#turn').onchange=e=>jump(Number(e.target.value));$('#back').onclick=()=>jump(turns[turns.indexOf(at)-1]);
$('#next').onclick=()=>jump(turns[turns.indexOf(at)+1]);$('#marks').onclick=reviews;$('#critical').onclick=()=>{active=2;jump(critical())};
$('#more').onclick=()=>show(group[(group.indexOf(chat)+1)%group.length]);$('#about').onclick=about;
window.matchMedia('(max-width:1050px)').addEventListener('change',()=>align());
const start=data.chats.find(c=>c.id===870&&(fixed?c.nodes.length:c.trial));
if(start)chat=start;
setup(fixed&&(!trials||location.hash!=='#full'));
</script></body></html>"""


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    version = parser.add_mutually_exclusive_group()
    version.add_argument('--revised', action='store_true')
    version.add_argument('--pairs', action='store_true')
    print(build(**vars(parser.parse_args())))
