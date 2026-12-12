"""Internal offline view over isolated trial evidence. No DB writes, no external calls."""
from html import escape
from beta.catalog_release import compile_catalog_release
from scripts.advisor_continuity_trial import WORK,read,candidate
from scripts.advisor_comparison_report import HEAD,TAIL


def render():
    flow,controls,silence=[read(WORK/name) for name in ('offline-flows.json','controls.json','silence.json')]
    cfg,graph=candidate()
    cfg['provider']='test'
    if {a['digest'] for a in (flow,controls,silence)}!={compile_catalog_release(cfg,graph,trial=True)['digest']}:
        raise ValueError('Evidence is for a different draft')
    source=(WORK/'接待对照与复核.html').read_text('utf8')
    if not source.startswith(HEAD) or not source.endswith(TAIL):
        raise ValueError('Rebuild the fixed node review first')
    names={e['id']:e['names']['zh'] for e in graph['entities'] if e['kind']=='route'}
    samples={r['route']:r for r in flow['flows']}
    sample=samples['au-cn-p9']
    if sample['committed_text']!=samples['au-cn-p11']['committed_text']:
        raise ValueError('Review the two products separately')
    options=[]
    bodies=[]
    labels={'available':'可取用','scope':'此模式未开放','no_package':'没有介绍包'}
    for key,items in flow['probes'].items():
        mode,lang=key.split('-')
        label=cfg['modes'][mode]['name']+' · '+{'zh':'中文','en':'英文'}[lang]
        options.append(f'<option value="{key}">{escape(label)}</option>')
        lines=[]
        for r in items:
            both=set(r['coverage'])=={'included','excluded'}
            fee='可直接展示两项' if both else '需核实展示范围' if not r['coverage'] else '仅一项'
            image=str(r['shown_images']) if r['intro']=='available' else '—'
            lines.append(f'<tr><td>{escape(names[r["id"]])}</td><td>{labels[r["intro"]]}</td><td>{image}</td><td>{fee}</td></tr>')
        bodies.append(f'<tbody id="{key}" hidden>'+''.join(lines)+'</tbody>')
    times={'new':'出现尚未解释的费用资料','none':'暂时没有新帮助','tomorrow':'次日仍无新内容',
        'change':'客户改问另一条线路','human':'顾问中途接手','stop':'客户要求停止联系',
        'repeat':'想把看过的地图换个形式再发','expired':'已过允许跟进的期限'}
    rows=''
    for x in silence['cases']:
        action='取消旧任务' if x['status']=='cancelled' else '等待' if x['action']=='wait' else '展示费用说明'
        rows+=f'<tr><td>{times[x["case"]]}</td><td>{action}</td><td>{x["new_visible"]}</td></tr>'
    page=HEAD.replace('同一条客户问题，顾问会怎么接？','顾问接待 2.0　/　业务复核').replace('同一条问题，逐句对照','业务复核')
    page+="""
<style>
html{scroll-behavior:smooth}body{overflow-wrap:anywhere}
nav{display:flex;gap:8px;flex-wrap:wrap;margin:20px 0 32px}nav a{background:#fff;color:#144960;text-decoration:none;border-radius:8px;padding:8px 14px;border:1px solid #cbdde4}
a:hover,button:hover{background:#134965;color:white}table{background:white;border-collapse:collapse;width:100%;font-size:15px}
td,th{text-align:left;border-bottom:1px solid #e4ecf1;padding:11px 12px}th{color:white;background:#214762}
label{display:block;margin-bottom:14px}#save{margin-bottom:6px}.tag{font-size:13px;color:#0d6662;letter-spacing:1px}
@media(max-width:580px){td,th{font-size:13px;padding:7px 5px}header{padding:20px}article{padding:13px}select{margin-top:8px}}
@media print{nav,button{display:none}article,form,tr{break-inside:avoid}}
</style>
<nav><a href="#compare">01　原话与评分</a><a href="#steps">02　改口与承接</a><a href="#silence">03　沉默后怎么办</a><a href="#routes">04　产品检查</a><a href="#save">导出意见</a></nav>
<div id="compare" class="tag">01　真实历史节点　/　请按整次咨询需要判断</div>
"""
    page+=source[len(HEAD):-len(TAIL)]
    page+=f"""
<h2 id="steps">02　客户改口后，下一步要跟着变</h2>
<p>以下为脚本指定动作的演练。使用真实产品资料，检查记录和界面能否正确承接。与上面的真实模型答复分开阅读。</p>
<div class="q">客人想看完整行程，也担心小费。</div>
<article><h3>桃花 9 日和 11 日都完成图文介绍，随后按资料答疑</h3>
<blockquote>{escape(sample['committed_text'])}</blockquote>
<p>已确认费用范围，计法仍待核实。请在复核时留意，这两件事有没有讲清楚。</p></article>
<div class="q">更正，我其實是在擔心住宿安排。</div>
<section><article><h3>刚提议帮忙</h3>原费用顾虑标记更正。新问题是住宿。询问是否方便接收资料后，尚无已承诺任务。</article>
<article><h3>确认愿意联系并提供资料</h3>渠道偏好、同意和资料收到分别记录。承诺帮忙核实每晚住宿后，每段产生 {sample['pending']} 项待办，已确认添加 {sample['confirmed_external']} 次。</article></section>
<h2 id="silence">03　客户没再回复，什么值得补充？</h2>
<p>测试时钟推进到跟进时刻。脚本选择动作，系统核对资料、时间窗口、会话版本、重复内容及控制权。所有数量均为演练展示。</p>
<table><thead><tr><th>场景</th><th>执行结果</th><th>新增回复</th></tr></thead><tbody>{rows}</tbody></table>
<h2 id="routes">04　不同接待模式能用哪些资料？</h2>
<p>选择模式与语言，检查本次候选中能直接使用的内容。介绍包按服务模式取用，语言选项检查费用文案的直接展示权限，不会自动翻译整包。图数只统计介绍包内已找到的不同图片。</p>
<label>接待范围　<select id="scope">{''.join(options)}</select></label>
<table><thead><tr><th>产品</th><th>有序介绍</th><th>图数</th><th>费用包含与不含</th></tr></thead>{''.join(bodies)}</table>
<p>没有介绍包的线路仍可按已核实资料答疑。没有直接展示权限时需查依据。可取用一张地图不代表所有风景、住宿和服务都已介绍。北京当前只使用补充知识。</p>
<small>隔离检查版本　{flow['digest'][:12]}　·　{sum(len(x['checks']) for x in controls['rows'])} 项程序边界检查　·　未接真实客户</small>"""
    page+="""<script>
const scope=document.getElementById('scope');
function syncMode(){document.querySelectorAll('tbody[id]').forEach(body=>body.hidden=body.id!==scope.value)}
scope.onchange=syncMode;syncMode()
</script>"""
    result=WORK/'业务验收与对照.html'
    result.write_text(page+TAIL,'utf8')
    print(result.name)


if __name__=='__main__':
    render()
