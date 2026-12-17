"""Build local, anonymized historical comparisons separately from scripted checks."""
from html import escape
import json
from scripts.advisor_validation_ledger import WORK
from scripts.advisor_validation import runtime
from scripts.advisor_quality_cycle import read, require


def words(turn):
    return "\n".join(i.get('text') or i.get('card') or '〔图片或附件，详见原报告〕'
                     for i in turn['items'])


def extract(chats, verified):
    result=[]
    for chat in chats:
        cid=chat['id']
        if cid not in verified:
            continue
        prev=[]
        history=chat['options'][-1]['turns']
        replay=chat['options'][0]
        for t in replay['turns']:
            if not t['number'].isdigit():
                if words(t):
                    prev.append('〔定时跟进〕'+words(t))
                continue
            number=int(t['number'])
            i=next(i for i,h in enumerate(history) if h.get('anchor')==number)
            j=next((j for j in range(i+1,len(history)) if history[j].get('anchor')),len(history))
            group=history[i:j]
            prior=next((words(h) for h in reversed(history[:i]) if h['who']!='guest' and words(h)), '')
            reply='\n'.join(words(h) for h in group if h['who']!='guest')
            guest='\n'.join(words(h) for h in group if h['who']=='guest')
            result.append(dict(cid=cid,n=number,name=chat['title'],version=replay['label'],
                               before=prior,guest=guest,original=reply,alternative=words(t),
                               prior='\n'.join(prev),input=t['guest']))
            prev=[words(t)] if words(t) else []
    return result


def build(root):
    folder=WORK/'report'
    source=(folder/'顾问自主实答-L.html').read_text('utf8')
    data=json.loads(source.split('id="dataset">')[1].split('</script>')[0])
    nodes=read(root/'nodes.json')
    keys={(n['cid'],n['turn']) for n in nodes['nodes']}
    rows=extract(data['chats'],{c for c,n in keys})
    require(len(rows)==len(keys)==55 and {(x['cid'],x['n']) for x in rows}==keys,'Missing nodes')
    fare=read(root/'fare-control.json')
    branches=read(root/'branches.json')
    require(fare['scripted'] and all(x['scripted'] for x in branches),'Incorrect evidence label')
    cases=''.join('<h4>'+escape(label)+'</h4><pre>'+escape(fare[k]['text'])+'</pre>'
                  for label,k in [('只选核价 · 仍然漏答','old_action'),('增加手写建议 · 仅验证合并','combined')])
    cases+='<h3>留资分支 · 模拟下一句</h3>'
    for b in branches:
        msg='〔模拟账号已隐藏〕' if b['route']=='share' else b['guest']
        cases+='<pre>'+escape(b['turns'][0]['text'])+'</pre><pre class="guest">'+escape(msg)+'</pre>'
        cases+='<pre>'+escape(b['turns'][1]['text'])+'</pre><hr>'
    html=PAGE.replace('@ROWS@',json.dumps(rows,ensure_ascii=False).replace('<',r'\u003c')).replace('@CONTROL@',cases)
    target=folder/'顾问接待复核-N.html'
    target.write_text(html,encoding='utf8')
    print(target)


PAGE="""<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>顾问接待复核 · 12 月 17 日</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:1020px;font:16px/1.6 system-ui;color:#173743;background:#f6f8f8;padding:16px}
h1{font-size:24px;margin:12px 0}h3,h4{margin:12px 0 6px}small,a{color:#086963}
nav{display:flex;gap:6px;flex-wrap:wrap;margin:12px auto}button,select{padding:9px;border:1px solid #bdd4d4;background:white;border-radius:9px;font:inherit;max-width:100%;min-width:0;color:inherit}
button,summary{cursor:pointer}select{flex:1}button:disabled{opacity:.45}summary{color:#106a66}
section{background:#e7efef;padding:13px;border-radius:16px;margin:10px 0;min-width:0}
pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere;background:white;border-radius:4px 13px 13px;padding:12px;margin:6px 6% 12px 0}
.guest{margin:6px 0 12px 6%;background:#bcecdc;border-radius:13px 4px 13px 13px}
aside{border-left:4px solid #da8b39;background:#fff2e1;padding:10px;font-size:15px}
article{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}hr{border:1px solid #d3dddd}
@media(max-width:680px){article{display:block}body{padding:10px}button,select{font-size:14px}}
</style><small>CHINA2GO　/　开发复核　·　离线</small><h1>客户这句话，在回答什么？</h1>
<aside>N 版只验证了程序执行。以下对话来自 1.0 历史和早期 2.0 演练，不能用来给 N 版打分。</aside>
<nav><button onclick="go(1813,3)">留 LINE</button><button onclick="go(870,3)">说朋友</button><button onclick="go(1674,12)">讨论日期</button><button onclick="go(1908,3)">拒绝联系</button></nav>
<nav><button id="back">上一轮</button><select aria-label="客户及轮次" id="pick"></select><button id="next">下一轮</button></nav>
<b id="note"></b><article></article><a id="link">打开旧版完整聊天和图片 ↗</a>
<section><details id="checks"><summary>查看 N 的程序对照 · 手写动作，无模型生成</summary>
<h3>#1674 同一核价请求</h3>客户还问了进藏、火车、当地五天等问题。第二条只展示合并能力，两条都不算完整接待。@CONTROL@</details></section>
<script>
const rows=@ROWS@,pick=document.querySelector('#pick'),back=document.querySelector('#back'),next=document.querySelector('#next');
rows.forEach((x,i)=>pick.add(new Option('#'+x.cid+' · '+x.name+' · 第'+x.n+'轮',i)));
function go(id,n){pick.selectedIndex=rows.findIndex(x=>x.cid===id&&x.n===n);render()}
function render(){
const i=pick.selectedIndex,x=rows[i],a=document.querySelector('article');a.replaceChildren();back.disabled=!i;next.disabled=i===rows.length-1;
document.querySelector('#note').textContent=({'1813/3':'原对话邀请过。演练中历史客户照样留下账号，不能归功于邀联。','870/3':'同样说朋友，上一句问的是同行人还是日期？','1674/12':'讨论不代表日期已确定。留意新旧日期是否被合并。','1908/3':'明确要求停止后，要核对后续有没有主动发送。'})[x.cid+'/'+x.n]||'对照上文再评价这次回答。';
for(const [title,b,g,r] of [['1.0 · 原对话（含人工）',x.before,x.guest,x.original],['2.0 · 历史演练 '+x.version,x.prior,x.input,x.alternative]]){
const p=document.createElement('section');a.append(p);
function el(tag,text,cls=''){const e=document.createElement(tag);e.className=cls;e.textContent=text;p.append(e)}
el('b',title);el('br','');el('small','此前顾问消息节选');el('pre',b||'〔没有前一句或未展示〕');el('small','客户');el('pre',g,'guest');el('small','随后回复');el('pre',r||'〔无可见回复〕')}
document.querySelector('#link').href='顾问自主实答-L.html#'+x.cid+'/'+x.n+'/'+x.version}
pick.onchange=render;back.onclick=()=>{pick.selectedIndex--;render()};next.onclick=()=>{pick.selectedIndex++;render()};go(1813,3)
</script></html>"""


if __name__=='__main__':
    root,=(WORK/'integrated').glob('n-'+runtime()[:10]+'-*/nodes.json')
    build(root.parent)
