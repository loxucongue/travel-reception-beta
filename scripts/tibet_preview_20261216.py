"""Create the private, standalone Tibet introduction preview from a trial release.

python -m scripts.tibet_preview_20261216 [--candidate path/to/candidate.json]

This only reads approved catalogue output. It neither simulates an AI reply nor
extracts customer conversations, and does not use a model or message channel.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

from beta.catalog_service import CatalogService
from scripts.replay_chat import embed, load


WORK = ROOT / 'private/tibet-practice-20261216'
CANDIDATE = WORK / 'candidate.json'
OUTPUT = WORK / '线路介绍预览-1216.html'
VIEWS = (
    ('sales', 'zh', '台湾繁体'),
    ('au_chinese', 'zh', '澳洲简体'),
    ('sales', 'en', 'English'),
)


def collect(snapshot, *, all_routes=False):
    """Use the same catalogue renderer as present(introduction) for every view."""
    if snapshot.get('trial_only') is not True or not re.fullmatch('[a-f0-9]{64}', snapshot['digest']):
        raise ValueError('Expected a compiled rehearsal candidate')
    graph = snapshot['catalog']
    materials = {m['id']: m for m in graph['materials']}
    services = {m: CatalogService(graph, mode=m) for m in dict.fromkeys(v[0] for v in VIEWS)}
    routes = [e for e in graph['entities'] if e['kind'] == 'route' and e['status'] == 'approved'
              and (all_routes or e['destination_ids'] == ['tibet'])]
    if len({r['id'] for r in routes}) != len(routes) or not routes:
        raise ValueError('Missing or duplicate routes')
    routes.sort(key=lambda e: (e['destination_ids'] != ['tibet'], not e['id'].startswith('au-cn-'), e['id'] != 'au-cn-p11',
                               e['id'] != 'au-cn-p9'))
    assets = {}
    choices = []
    for route in routes:
        rid = route['id']
        versions = []
        for mode, language, _ in VIEWS:
            reply = services[mode].introduce([rid], display_language=language)
            if (reply.get('status') != 'success' or reply.get('product_id') != rid
                    or reply.get('display_language') != language or not reply.get('items')):
                raise ValueError(f'{rid} {mode}/{language} has no applicable package')
            messages = []
            for item in reply['items']:
                if item['kind'] == 'text' and item.get('value', '').strip() and item.get('evidence'):
                    messages.append({'text': item['value']})
                    continue
                if item['kind'] != 'material':
                    raise ValueError(f'{rid} has an unsupported or unsourced introduction item')
                key = item['material_id']
                material = materials[key]
                permission = material['usage_permission']
                if (rid not in material['entity_ids'] or permission['state'] != 'known'
                        or permission['value'] is not True or not material.get('evidence')
                        or material['blob_path'] != 'data/blobs/' + material['sha256']):
                    raise ValueError(f'{rid}: invalid material binding {key}')
                digest = embed(key, assets, materials, ROOT / 'data/blobs')
                messages.append({'image': digest, 'role': item.get('image_role')})
            versions.append(messages)
        choices.append({'id': rid, 'name': route['names']['zh'], 'views': versions,
                        'family': ('其他目的地' if route['destination_ids'] != ['tibet'] else
                                   '中文线路' if rid.startswith('au-cn-') else '英文线路')})
    data = {'routes': choices, 'views': [v[2] for v in VIEWS], 'digest': snapshot['digest'][:12]}
    return data, assets


def build(candidate=CANDIDATE):
    return write_preview(load(Path(candidate)), OUTPUT)


def write_preview(snapshot, target, *, all_routes=False):
    data, assets = collect(snapshot, all_routes=all_routes)
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    # One non-executing element per verified image. Keep large data URIs out of
    # the navigation JSON and only mount the selected route's pictures.
    page = PAGE.replace('西藏线路', '全部线路') if all_routes else PAGE
    start, end = page.split('<!--IMAGES-->')
    with target.open('w', encoding='utf8', newline='\n') as report:
        report.write(start.replace('/*ROUTES*/', payload))
        for digest, uri in assets.items():
            report.write(f'<script type="text/plain" id="img-{digest}">{uri}</script>\n')
        report.write(end)
    totals = Counter('images' if 'image' in m else 'texts'
                     for r in data['routes'] for view in r['views'] for m in view)
    print(json.dumps(dict(candidate=data['digest'], routes=len(data['routes']), views=len(VIEWS),
                          unique_images=len(assets), bytes=target.stat().st_size, **totals)))
    return target


PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'">
<title>西藏线路介绍预览 · China2Go</title>
<style>
*{box-sizing:border-box}
body{margin:0;color:#163c3a;background:#f3f6f4;font:14px/1.55 "Microsoft YaHei","PingFang SC",sans-serif}
h1,h2,h3,p{margin:0}h1{font-size:18px}h2{font-size:16px}h3{font-size:14px}
button,select{cursor:pointer;font:inherit;color:inherit;border:1px solid #d5e2dc;border-radius:10px;padding:8px 12px;background:#fff}
button:hover,select:hover{background:#e8f5ee}button:focus-visible,select:focus-visible{outline:3px solid #1d806b;outline-offset:-2px}
button:disabled{opacity:.35;cursor:default}button:disabled:hover{background:#fff}
.line{display:flex;align-items:center;gap:10px}.spread{justify-content:space-between}
main{height:100vh;height:100dvh;width:min(1240px,96vw);margin:auto;display:flex;flex-direction:column}
header{padding:14px 0}header strong{font:700 21px Arial,sans-serif;color:#006b55;letter-spacing:-.04em}
header h1{border-left:1px solid #cdded6;padding-left:12px}.flag{background:#deeee6;color:#155c49;border-radius:6px;padding:4px 9px;font-size:12px}
.layout{flex:1;min-height:0;display:grid;grid-template-columns:minmax(232px,1fr) minmax(366px,1.68fr) minmax(236px,1fr);gap:18px;padding-bottom:15px}
aside,article{border:1px solid #d7e3dd;border-radius:18px;background:#fff;min-width:0;min-height:0;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 5px 20px #18353705}
aside h2{padding:17px 17px 11px}small,.muted{color:#57736d;font-size:12px;font-weight:400}
#routes,.review,#screen{overflow:auto;scrollbar-width:thin;scrollbar-color:#b7cbc3 transparent;overscroll-behavior:contain}
#routes{padding:0 10px 14px}.group{padding:10px 8px 6px;color:#526e69;font-size:12px;font-weight:bold}
#routes button{width:100%;display:flex;align-items:center;gap:10px;text-align:left;border:0;padding:10px 8px;border-radius:9px}
#routes button+button{margin-top:2px}#routes button span:first-child{color:#80938f;font-size:12px;font-variant-numeric:tabular-nums}
#routes button[aria-current=true]{color:#00634d;background:#def1e7;font-weight:bold}
#routes button[aria-current=true] span:first-child{color:#00775d}
.mobile{display:none}article{box-shadow:0 8px 32px #154b3910;border-color:#c1d6cb}
.head{padding:15px 17px 12px}.head h2{font-weight:600;font-size:17px;line-height:1.4}
.switch{display:flex;gap:4px;margin:10px 0 0;padding:4px;border-radius:11px;background:#eef3f1}
.switch button{flex:1;padding:6px 3px;border:0;font-size:13px;background:none;border-radius:8px;white-space:nowrap;color:#476760}
.switch button[aria-pressed=true]{background:#fff;box-shadow:0 1px 3px #002c1e1c;color:#00604e;font-weight:bold}
#screen{flex:1;min-height:0;padding:10px 18px 17px;background:#edf3ef;border-block:1px solid #dbe7e0}
.event{text-align:center;color:#496b61;font-size:12px;line-height:1.65;padding:5px 0}
.msg{display:flex;flex-direction:column;align-items:flex-end;gap:4px;margin:12px 0}
.msg>small{font-size:11px;letter-spacing:.04em}.bubble{border-radius:15px 4px 15px 15px;max-width:90%;padding:11px 14px;background:#cdf1dc;color:#133f36;line-height:1.7;font-size:15px;white-space:pre-wrap;overflow-wrap:anywhere}
.picture{overflow:hidden;background:white;display:block;border-radius:15px 4px 15px 15px;border:1px solid #dae6df;width:min(90%,368px);padding:0;position:relative}
.picture img{display:block;width:100%;height:auto;max-height:54vh;object-fit:contain}
.picture span{position:absolute;right:8px;bottom:8px;color:#fff;background:#0e262cc4;border-radius:6px;padding:3px 8px;font-size:11px}
.msg.focus .bubble,.msg.focus .picture{outline:2px solid #229378;outline-offset:2px}
footer{padding:11px 14px;gap:5px}footer button{font-size:13px;padding:7px 10px}footer #top{color:#006b55;border:0}
.review{padding:17px}.review p{margin:6px 0 15px;font-size:13px;color:#435f59}
.review h3{margin:14px 0 6px}.review h3:first-child{margin-top:0}.review hr{border:0;border-top:1px solid #e3ebe6;margin:16px 0}
#index button{display:flex;align-items:center;gap:9px;border:0;width:100%;border-radius:6px;padding:6px 4px;text-align:left;font-size:13px}
#index b{color:#607b73;font:12px ui-monospace,monospace;flex:none}#index span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#index .photo span{color:#006b55;font-weight:bold}
.review .muted{font-size:12px}.revision{font:12px ui-monospace,monospace;color:#6b867f}
dialog{width:100vw;max-width:100vw;height:100dvh;max-height:100dvh;background:#12231ff5;border:none;padding:0;color:white}
dialog::backdrop{background:#112421}dialog[open]{display:flex;flex-direction:column}
dialog .line{padding:12px;justify-content:center;flex-wrap:wrap}dialog button{border:1px solid #ffffff60;background:#fff1;font-size:13px}
dialog button:hover{background:#fff3}#frame{flex:1;min-height:0;overflow:auto;display:flex;padding:8px}
#frame img{display:block;margin:auto;object-fit:contain;max-width:100%;max-height:100%}
#frame.zoom img{max-width:none;max-height:none;flex:none}
@media(max-width:1000px){.layout{grid-template-columns:minmax(226px,1fr) minmax(360px,1.7fr);max-width:880px;width:100%;margin:auto}.review{display:none}}
@media(max-width:685px){
main{width:100%}header{padding:8px 12px}header strong{font-size:17px}header h1{font-size:15px}
header .flag{font-size:11px;padding:3px 6px}.layout{display:flex;flex-direction:column;gap:0;padding:0}
.sidebar,.head h2{display:none}.mobile{display:block}article{flex:1;border-radius:0;border:none}
.head{padding:8px 12px}.head select{width:100%;min-width:0;white-space:nowrap;text-overflow:ellipsis;padding:7px 9px}
.switch{margin-top:6px}.switch button{padding:5px 1px}#screen{padding:7px 12px 12px}
.bubble,.picture{max-width:93%}.picture{width:min(93%,358px)}
footer{padding:7px 10px max(8px,env(safe-area-inset-bottom))}footer button{padding:7px 8px}
}
</style></head>
<body><main>
<header class="line spread"><div class="line"><strong>China2Go</strong><h1>西藏线路介绍</h1></div><span class="flag">离线预览 · 未发送</span></header>
<div class="layout">
<aside class="sidebar"><h2 class="line spread">选择线路 <small id="total"></small></h2><nav id="routes" aria-label="西藏线路列表"></nav></aside>
<article aria-label="手机图文预览">
<div class="head">
<h2 id="title"></h2><select id="choose" class="mobile" aria-label="选择线路"></select>
<div id="switch" class="switch" role="group" aria-label="接待模式和展示语言"></div>
</div>
<section id="screen" tabindex="0" aria-label="顾问图文介绍"></section>
<footer class="line spread"><button id="prev">‹ 上一条</button><small id="position" aria-live="polite"></small><button id="top">回顶部</button><button id="next">下一条 ›</button></footer>
</article>
<aside class="review"><h3>图文顺序</h3><small>点击跳到该段，点击图片可查看原图。</small><div id="index"></div>
<hr><h3>这套介绍什么时候发？</h3>
<p>模型结合前后对话判断客人是否选线、是否想看完整介绍。只问一个细节时，可以先答那个问题。</p>
<h3>介绍后怎么接着聊？</h3>
<p>先接住客人中途提出的问题。人数和时间已经说过就沿用，是否追问由模型根据需要决定。</p>
<p class="muted">这里展示候选配置的原始顺序。切换语言不会改变所选产品和服务条件。英文页签为销售模式的英文展示。</p>
<span id="version" class="revision"></span></aside>
</div></main>
<dialog id="photo" aria-label="查看原图"><div class="line"><span id="caption"></span><button id="zoom">原寸查看</button><button id="close">关闭</button></div><div id="frame"><img alt=""></div></dialog>
<script id="data" type="application/json">/*ROUTES*/</script>
<!--IMAGES-->
<script>
'use strict';
const $=s=>document.querySelector(s), data=JSON.parse($('#data').textContent), list=data.routes;
const roles={overview:'线路总览',scene:'沿途亮点',stay:'住宿参考',vehicle:'用车参考'};
const number=i=>String(i+1).padStart(2,'0');
let current=0, view=0;
function add(parent,tag,text,cls=''){
 const el=document.createElement(tag);el.className=cls;if(text!==undefined)el.textContent=text;parent.append(el);return el;
}
function zoom(on){
 $('#frame').classList.toggle('zoom',on);$('#zoom').textContent=on?'适应屏幕':'原寸查看';
 $('#frame').scrollTo(0,0);
}
function openPicture(item,label){
 const img=$('#frame img');img.src=$('#img-'+item.image).textContent;img.alt=label;
 $('#caption').textContent=label;zoom(false);$('#photo').showModal();
}
$('#zoom').onclick=()=>zoom(!$('#frame').classList.contains('zoom'));
$('#close').onclick=()=>$('#photo').close();
$('#frame').onclick=e=>{if(e.target===$('#frame'))$('#photo').close()};
$('#photo').onclose=()=>$('#frame img').removeAttribute('src');
$('#total').textContent=list.length+' 条';
$('#version').textContent='候选 '+data.digest;
let family;
const routeButtons=list.map((route,i)=>{
 if(route.family!==family){family=route.family;add($('#routes'),'div',family,'group')}
 const button=add($('#routes'),'button');add(button,'span',number(i));add(button,'span',route.name);
 button.onclick=()=>show(i,view);add($('#choose'),'option',number(i)+'　'+route.name).value=i;
 return button;
});
const switches=data.views.map((name,i)=>{
 const button=add($('#switch'),'button',name);button.onclick=()=>show(current,i);return button;
});
function show(i,v){
 current=i;view=v;
 const route=list[i], items=route.views[v], screen=$('#screen'), index=$('#index');
 $('#title').textContent=route.name;$('#choose').value=i;
 routeButtons.forEach((b,k)=>b.setAttribute('aria-current',String(k===i)));
 routeButtons[i].scrollIntoView({block:'nearest'});
 switches.forEach((b,k)=>b.setAttribute('aria-pressed',String(k===v)));
 $('#prev').disabled=i===0;$('#next').disabled=i===list.length-1;
 $('#position').textContent=(i+1)+' / '+list.length;
 const photos=items.filter(m=>m.image).length;
 screen.replaceChildren();index.replaceChildren();
 add(screen,'div','模型判断选线后，按需展示 '+photos+' 张图、'+(items.length-photos)+' 段文字','event');
 add(screen,'div','候选图文预览，非历史对话','event mobile');
 items.forEach((m,j)=>{
  const el=add(screen,'div',undefined,'msg'), sequence=number(j), title=roles[m.role]||'线路图片';
  add(el,'small',sequence+'  ·  顾问'+(m.image?'  ·  '+title:''));
  if(m.image){
   const b=add(el,'button',undefined,'picture'), im=add(b,'img');
   im.alt=title;im.src=$('#img-'+m.image).textContent;
   add(b,'span','查看原图');b.onclick=()=>openPicture(m,sequence+' · '+title);
  }else{
   const reply=add(el,'div',m.text,'bubble');reply.lang=['zh-Hant','zh-Hans','en'][v];
  }
  const link=add(index,'button',undefined,m.image?'photo':'');
  add(link,'b',sequence);add(link,'span',m.image?title:m.text);
  link.onclick=()=>{
   screen.querySelector('.focus')?.classList.remove('focus');el.classList.add('focus');
   el.scrollIntoView({block:'center'});
  };
 });
 add(screen,'div','介绍到这里结束。接下来是否追问，由模型结合客人已说的内容决定。','event');
 screen.scrollTo(0,0);$('.review').scrollTo(0,0);
}
$('#choose').onchange=e=>show(+e.target.value,view);
$('#prev').onclick=()=>show(current-1,view);$('#next').onclick=()=>show(current+1,view);
$('#top').onclick=()=>$('#screen').scrollTo(0,0);show(0,0);
</script></body></html>"""


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, default=CANDIDATE)
    print(build(parser.parse_args().candidate))
