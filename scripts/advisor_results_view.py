"""Local, self-contained review. Only redacted guest-visible excerpts and evidence counts."""
from html import escape
import json
from scripts.advisor_results_20261213 import BASE, read, audit

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>顾问接待复盘 · China2Go</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f6f5;color:#18312e;font:16px/1.65 system-ui,'Microsoft Yahei',sans-serif}
main,header div{max-width:1000px;margin:auto;padding:24px}
header{color:white;background:#103d3b;border-bottom:5px solid #b6dca7}
header small{color:#b6dca7;letter-spacing:2px}h1{font-size:clamp(23px,4vw,35px);margin:5px 0}
nav{display:flex;gap:10px;flex-wrap:wrap;align-items:center}select,input,button,textarea{padding:10px;border-radius:7px;border:1px solid #bdd0c8;font:inherit;background:white;color:inherit;max-width:100%}
input{flex:1;min-width:140px}button{cursor:pointer;color:white;background:#166355}details{background:white;margin:14px 0;border:1px solid #dde6e0;border-radius:12px;overflow:hidden}
summary{cursor:pointer;padding:16px 20px;font-weight:650}small,.muted{color:#496a65;font-size:14px}section{padding:0 20px 20px;overflow-wrap:anywhere}
p{margin:8px 0}article{border-top:1px solid #e9efeb;padding:12px 0;display:flex;flex-direction:column;gap:6px}
pre{font:inherit;line-height:1.6;white-space:pre-wrap;margin:0 0 6px;padding:12px 16px;border-radius:10px;background:#f1f4f3;width:fit-content;max-width:89%}
.guest{background:#e0f3e0;align-self:flex-end}em{font-style:normal;color:#3b6656}aside{border-left:3px solid #ae6927;background:#fff5e7;padding:10px;margin-bottom:14px}
textarea{width:100%;margin-top:10px}footer{padding:18px 0;color:#496a65}#counter{margin-left:auto}summary small{float:right}
@media(max-width:600px){main,header div{padding:14px}summary small{display:block;float:none}pre{max-width:100%}section{padding:0 12px 14px}}
</style>
<header><div><small>CHINA2GO　/　内部演练　/　2026.12.13</small>
<h1>客户说完这句话，顾问怎么接？</h1>脱敏回放和独立测试题分别展示。只在本地演练，未向客户发送。</div></header>
<main><nav><select id="filter" aria-label="样本类型"><option value="">全部样本</option>
<option>历史连续</option><option>历史节点</option><option>编写场景</option><option>保留场景</option></select>
<input id="query" type="search" placeholder="搜索编号、回复或顾虑" aria-label="搜索">
<button type="button" id="save">导出本次复核</button></nav>
<p class="muted" id="counter"></p>
<p class="muted">历史节点沿用当时的上文。连续回放沿用客户发言顺序，回复由本轮系统重新生成，后一句可能接的是原顾问的话。定时跟进按模拟时钟执行。图文仅显示演练记录和数量。评分只在本页保留，请在关闭前导出。</p>"""

END = """<footer>内部评审资料，请勿转发。没有留下联系方式不自动判为失败。</footer></main>
<script>
const rows=[...document.querySelectorAll('details')], q=document.querySelector('#query'),f=document.querySelector('#filter');
function update(){
const seen=new Set();let shown=0;
for(const row of rows){
row.hidden=(f.value && row.dataset.type!==f.value)||!row.textContent.toLowerCase().includes(q.value.trim().toLowerCase());
if(!row.hidden){seen.add(row.dataset.id);shown++}}
document.querySelector('#counter').textContent='显示 '+shown+' 份记录，涉及 '+seen.size+' 个会话或场景编号。重复运行单列。'}
q.oninput=f.onchange=update;update();
document.querySelector('#save').onclick=()=>{
const data=rows.map(r=>({key:r.dataset.key,quality:r.querySelector('select').value,note:r.querySelector('textarea').value})).filter(r=>r.quality||r.note);
const link=document.createElement('a');link.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
link.download='顾问接待复核.json';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000)}
</script></html>"""


def turn(t):
    m=t.get('metrics',{})
    intro=[e['result'] for e in t.get('tool_evidence',[]) if e['name']=='present'
           and e['result'].get('kind')=='introduction' and e['result'].get('presentation_id')]
    extra=''.join(f'<em>线路介绍 · {escape(z["product_id"])} · 本次记录 {len(z["items"])} 项 · '
                  + ('已完成' if z.get('complete') else '部分完成')+'</em>' for z in intro)
    kind='客户发言' if 'input' in t else '模拟沉默跟进'
    lead=f'<pre class="guest">{escape(t["input"])}</pre>' if 'input' in t else ''
    action=t.get('terminal_action') or m.get('action') or ''
    info = ['工具 '+str(len(t.get('tool_evidence',[])))+' 次']
    if m.get('total_seconds') is not None:
        info.append('整轮 %.1f 秒' % m['total_seconds'])
    actions={'handoff':'内部交接','contact_invitation':'邀请联系','wait':'等待','sourced_reply':'引用资料'}
    if action in actions:
        info.append(actions[action])
    answer=escape(t.get('output') or '本次没有文字回复')
    return f'<article><small>{kind}　·　{"　·　".join(info)}</small>{lead}{extra}<pre>{answer}</pre></article>'


def record(path,manifest,notes):
    r=read(path)
    fixed='response' in r
    if fixed:
        cid=r['case']
        rows=[r['response']]
        kind='历史节点'
        title=f'第 {r["turn"]} 轮'
        faults=[] if r.get('status')=='recorded' else ['incomplete']
    else:
        cid=r['case']['source_conversation_id']
        rows=r['dialogue']
        kind=('保留场景' if r['case']['held_out'] else '编写场景') if r['case']['origin']=='authored_branch' else '历史连续'
        title=f'{len(r["case"]["turns"])} 轮 · 第 {r["repeat"]} 次'
        faults=audit(r,manifest)['faults']
    key=path.relative_to(BASE).as_posix()
    caption=manifest['digest'][:8]
    detail=''.join(turn(t) for t in rows)
    note=notes.get(key)
    if note:
        detail='<aside>开发复核　'+escape(note)+'</aside>'+detail
    if faults:
        detail='<aside>执行记录待核查</aside>'+detail
    return f"""<details data-type="{kind}" data-id="{cid}" data-key="{escape(key)}">
<summary>#{cid}　{kind} · {title}<small>版本 {caption}</small></summary>
<section>{detail}<select aria-label="整段评价"><option value="">选择整段评价</option><option>可用</option><option>可用但可润色</option><option>明显影响接待</option><option>不可接受</option></select>
<textarea aria-label="复核意见" placeholder="哪一步最有帮助，哪里需要调整？请勿填写联系方式"></textarea></section></details>"""


def render():
    notes = read(BASE/'review-notes.json') if (BASE/'review-notes.json').exists() else {}
    content=[]
    for folder in sorted(BASE.glob('*/*/D'), reverse=True):
        if not (folder/'manifest.json').exists():
            continue
        manifest=read(folder/'manifest.json')
        paths=[*sorted(folder.glob('*-B-*.json')),*sorted(folder.glob('node-*.json'))]
        for path in paths:
            data=read(path)
            if not data.get('pending') and ('response' in data or 'dialogue' in data):
                content.append(record(path,manifest,notes))
    target=BASE/'顾问接待复盘.html'
    target.write_text(PAGE+''.join(content)+END,'utf8')
    print(len(content),target)


if __name__=='__main__':
    render()
