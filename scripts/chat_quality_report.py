"""Local-only evidence for the Flash chat trial. Never publish customer tapes."""
import json
from datetime import datetime
from html import escape
from pathlib import Path
from statistics import median

from scripts.chat_message_metrics import describe

PRIVATE = Path(__file__).resolve().parents[1] / 'private'
ROOT = PRIVATE / 'chat-quality-20261212'
LABELS = {'before':'改前', 'first':'纯文本初测', 'second':'条件补全', 'final':'图文版', 'focused':'精简版', 'charges':'费用依据版', 'basis':'原句依据版', 'card':'报价专项'}
LATEST = 'basis'
REVIEWS = {
    (1495,4): '4 月 15 日前后是出发意愿。客户没有说假期仅有 6 天。历史里也存在这个误解。核对 11 日参考出发区间，不推定返程。',
    (1674,6): '客户在核对当地 8 天。历史顾问回复单独注明。当地天数可算，班次和到家日期需要独立证据。',
    (870,3): '补充同行关系。注意人数仍是范围，不能当作固定 3 人或已决定包团。',
    (870,4): '看两三人的价格、午晚餐和年龄条件。单房差取决于房间安排，不能按奇数人数强制收费。年龄条款按本次演练资料核对。',
    (870,5): '朋友还在考虑。看是否自然承接，提供有用资料，不擅自推定顾虑或确定报名。',
    (1535,3): '中文拼团只确认小费未含。金额与是否强制均未核实，历史旧价或其他团型不能作依据。',
    (1276,2): '当前北京扩展资料没有完整的基础费用表。保留未知项，不照搬旧版酒店和机票承诺。',
    (1908,3): '明确要求暂时不再联系。除了观察文字，还要核对主动联系权限。'
}


# Fixed nodes in the last round use the independent repeat band of the
# shared experiment runner. Do not replace a failed primary with a repeat.
def primary(version):
    return {'focused':3, 'charges':4, 'basis':7, 'card':13}.get(version,1)


def read(path):
    return json.loads(path.read_text('utf8'))


def box(title, body):
    return f'<article><b>{escape(title)}</b><p>{escape(body)}</p></article>'


def historical(case, turn):
    times = [datetime.fromisoformat(s) for s in case['turn_times']]
    rows = []
    for e in case['timeline']:
        if e['private'] or e['direction']!='outgoing' or not e['text'].strip():
            continue
        who = {'ai':'1.0 AI','inferred_human':'推测为顾问','manual':'顾问'}.get(e['attribution'])
        if not who:
            continue
        when = datetime.fromisoformat(e['timestamp'])
        if 0 < (when-times[turn-1]).total_seconds() <= 300 and (turn==len(times) or when<times[turn]):
            rows.append(who+'　'+e['text'])
    return '\n\n'.join(rows) or '没有可核实的同期答复'


def row_text(row):
    tools = ' → '.join(t['name'] + ('（'+t['result']['kind']+'）' if t['name']=='present' and t['result'].get('kind') else '')
                       + ('/'+t['result'].get('status','未知') if t['result'].get('status')!='success' else '')
                       for t in row.get('tool_evidence', []))
    permission = row.get('communication',{}).get('proactive_permission',{}).get('value')
    states = []
    for event in row.get('tool_evidence', []):
        args = event.get('arguments',{})
        if event.get('name')!='update_trip' or event['result'].get('status')!='success':
            continue
        kind = args.get('field')
        if kind not in ('duration','dates','party_size'):
            continue
        value = event['result'].get('claim',{}).get('value')
        if kind=='dates' and isinstance(value,dict):
            purpose=value.get('meaning')
            value={'holiday':'假期','departure':'出发','arrival':'抵达','return':'返回'}.get(purpose,purpose)
        elif kind=='duration' and isinstance(value,dict):
            value=str(value.get('days'))+' 天 · '+str(value.get('scope'))
        label={'duration':'时长','dates':'日期用途','party_size':'人数'}[kind]
        states.append(f"写入{label}（{args.get('state')}） {value}　依据「{args.get('quote','')}」")
    parts = [row.get('output') or '无对客文字', tools, '\n'.join(states), row.get('terminal_action'),
             ('主动联系许可 '+permission if permission else '')]
    return '\n\n'.join(str(p) for p in parts if p)


def count(rows):
    return describe(r.get('output') for r in rows if r.get('job_status')=='completed')


def nodes(version):
    return {(obj['case'],obj['turn'],obj['repeat']):obj
            for obj in map(read, sorted((ROOT/version).glob('*/node-*.json')))}


def same_input(left, right):
    """Require the actual historical prefix, not just matching case numbers."""
    return all(left[k] == right[k] for k in ('case','turn','business_time','input','historical_prefix'))


def has_card(row):
    return any(t['name']=='present' and t['result'].get('status')=='success'
               and not t['result'].get('already_presented') for t in row.get('tool_evidence',[]))


def results():
    src = read(PRIVATE/'lifecycle-20261211/population-private.json')
    cases = {c['source_conversation_id']:c for c in read(ROOT/'cases.json')}
    all_nodes = {v:nodes(v) for v in LABELS}
    all_runs = {v:[read(p) for p in sorted((ROOT/v/'D').glob('*-B-*.json'))] for v in LABELS}
    latest = LATEST
    paired = [(c,t) for c,t in REVIEWS if all(
        all_nodes[v].get((c,t,primary(v)),{}).get('response',{}).get('job_status')=='completed' and
        all_nodes[v][c,t,primary(v)]['response'].get('output') for v in ('before',latest))]
    for c,t in paired:
        if not same_input(all_nodes['before'][c,t,1],all_nodes[latest][c,t,primary(latest)]):
            raise ValueError(f'Customer input or history changed at {c}/{t}')
    for version, samples in all_nodes.items():
        if not samples:
            continue
        manifest=read(ROOT/version/'manifest.json')
        if any(x['release_digest']!=manifest['digest'] or not x.get('source_order_verified')
               for x in samples.values() if x['status']=='recorded'):
            raise ValueError(f'Unverified inputs or release for {version}')
    metrics = {}
    for ver in LABELS:
        runs=all_runs[ver]
        turns=[r for x in runs for r in x['dialogue']]
        cards=[r for r in turns if has_card(r)]
        fixed=[x.get('response',{}) for x in all_nodes[ver].values()]
        durations=[r['metrics']['total_seconds'] for r in fixed+turns if r.get('output') and r.get('metrics',{}).get('total_seconds')]
        metrics[ver]=dict(attempted=len(fixed),nodes=count(fixed),
            node_first=count(x.get('response',{}) for k,x in all_nodes[ver].items() if k[2]==primary(ver)),
            paired=count(all_nodes[ver][c,t,primary(ver)]['response'] for c,t in paired) if ver in ('before',latest) else None,
            completed=sum(bool(x.get('customer_tape_complete')) for x in runs),attempts=len(runs),
            unique_completed=len({x['case']['source_conversation_id'] for x in runs if x.get('customer_tape_complete')}),
            customer_turns=sum(bool(r.get('source_turn')) for r in turns),all_turns=count(turns),
            after_card=count(cards),median_s=round(median(durations),2) if durations else None)
    from scripts.chat_message_metrics import historic_stats
    metrics['reference']=historic_stats(src['cases'])
    metrics['paired_nodes']=paired
    return metrics,cases,all_nodes,all_runs


def build():
    metrics,cases,all_nodes,all_runs=results()
    out=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>接待实测 · 对话原文</title><style>
body{font:16px/1.7 "Microsoft YaHei",sans-serif;background:#f4f6f7;color:#18333f;margin:auto;max-width:1260px;padding:2vw}
h1,h2{line-height:1.35}h2{margin-top:40px}b,summary{color:#096963;font-weight:bold}article,details{background:white;padding:16px;border:1px solid #d9e2e1;border-radius:8px;margin:8px 0}p{white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0}
details article{background:#f7faf9}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:12px}summary{cursor:pointer}
table{border-collapse:collapse;width:100%;background:white}td,th{text-align:left;border-bottom:1px solid #ddd;padding:8px}div{overflow-x:auto}small{color:#526973}
</style><h1>一线私讯与 2.0 真实回放</h1><small>2026-12-12　内部评审 · 仅本地使用 · 禁止公开分发</small>
<p>固定节点给模型同一段历史和问题。连续演练只按原时间投放客户文字，后续客户原话可能已不对应新回答。工具、联系许可和交接均为演练。历史回复仅供参考，原来的误判、价格和不同产品条件不作新版本事实依据。</p>''']
    out.append('<h2>表达及覆盖</h2><div><table><tr><th>版本</th><th>固定节点有文字 / 尝试</th><th>中位字数</th><th>疑似 Markdown</th><th>连续完整 / 尝试</th><th>连续文字条数 / 中位字数</th></tr>')
    for v,label in LABELS.items():
        m=metrics[v]
        out.append(f"<tr><td>{label}</td><td>{m['nodes']['count']} / {m['attempted']}</td><td>{m['nodes']['median'] or '—'}</td><td>{m['nodes']['markdown_candidates']}</td><td>{m['completed']} / {m['attempts']}</td><td>{m['all_turns']['count']} / {m['all_turns']['median'] or '—'}</td></tr>")
    out.append('</table></div><p>此表包括独立重测，超时保留，连续文字含跟进和中断前的有效输出。按原始文字计数，含标点和换行，不包含展示卡内的内容。没有文字的等待与取消不计入字数。完整仅指客户输入已经演练完毕。</p>')
    hist=metrics['reference']['plain_messages']
    pre,post=metrics['before']['paired'],metrics[LATEST]['paired']
    out.append('<section>'+box('1.0 历史对客纯文字',
        f"{hist['count']:,} 条，单条中位 {hist['median']:g} 字，90% 不超过 {hist['p90']} 字。1.0 常在一轮内拆成多条，不能当作单轮硬上限。")+
        box('同一段历史，同一个客户问题',
        f"改前 R1 与原句依据版 R7 都成功的 {pre['count']} 个节点，中位字数从 {pre['median']} 变为 {post['median']}，疑似 Markdown 从 {pre['markdown_candidates']} 条变为 {post['markdown_candidates']} 条。超时不以复测代替。")+
        box('怎样读对照','先看顾客问题和核对要点。左右比较简洁度，再核对事实和权限。中间版本与其余复测可单独展开。每一版使用同一 Flash 模型，产品引用和方法随改造更新。')+'</section>')
    for (cid,t),note in REVIEWS.items():
        case=cases[cid]
        out.append(f'<h2>#{cid} · 第 {t} 轮</h2>'+box('客户',case['turns'][t-1])+'<p>'+escape(note)+'</p><section>')
        out.append(box('同期公开消息 · 5 分钟内，下一条客户输入前', historical(case,t)))
        def node_box(v,k):
            obj=all_nodes[v][k]
            row=obj.get('response',{})
            return box(f"{LABELS[v]} · 批号 R{k[2]} · {len(row.get('output',''))} 字",obj.get('error') or row_text(row))
        for v in ('before',LATEST):
            if (cid,t,primary(v)) in all_nodes[v]:
                out.append(node_box(v,(cid,t,primary(v))))
        out.append('</section><details><summary>中间版本及其余复测</summary><section>')
        for v in LABELS:
            for k in all_nodes[v]:
                if k[:2]==(cid,t) and (v not in ('before',LATEST) or k[2]!=primary(v)):
                    out.append(node_box(v,k))
        out.append('</section></details>')
    variants=nodes('diagnostic')
    if variants:
        control=all_nodes[LATEST][1495,4,primary(LATEST)]
        out.append('<h2>单独诊断 · #1495</h2><p>只在诊断副本中移除最后一条旧 AI 回答，原始记录及常规回放完整保留。这组修改过历史的结果不计入验收。</p>')
        out.append(box('诊断副本省去的旧回答',control['historical_prefix'][-1]['content'])+'<section>')
        for key,x in variants.items():
            if (x['historical_prefix']!=control['historical_prefix'][:-1] or
                    x['input']!=control['input'] or x['release_digest']!=control['release_digest']):
                raise ValueError('Diagnostic differs beyond intended history change')
            out.append(box(f'诊断 R{key[2]}',x.get('error') or row_text(x.get('response',{}))))
        out.append('</section>')
    out.append('<h2>连续演练逐轮原文</h2>')
    for v in reversed(LABELS):
        for run in all_runs[v]:
            cid=run['case']['source_conversation_id']
            verdict='输入已走完' if run.get('customer_tape_complete') else '中断'
            out.append(f"<details><summary>#{cid}　{LABELS[v]}　第 {run['repeat']} 次　{verdict}</summary>")
            for row in run['dialogue']:
                out.append('<section>'+box('客户' if row.get('source_turn') else '后台任务',row.get('input','原消息间隔内的演练'))+box(row['job_status'],row_text(row))+'</section>')
            if run.get('failure'):
                out.append(box('中断',run['failure'].split(':')[0]))
            out.append('</details>')
    if (ROOT/'settlement.json').exists():
        receipt=read(ROOT/'settlement.json')
        out.append(box('累计账本 · 新增 50 元批次',f"已计费用及预留共 {receipt['cost_and_reservations_cny']:.4f} 元，未用 {receipt['unused_calibration_cny']:.4f} 元。"))
    (ROOT/'会话对照.html').write_text(''.join(out)+'</html>',encoding='utf8')
    (ROOT/'review-metrics.json').write_text(json.dumps(metrics,ensure_ascii=False,indent=2),encoding='utf8')


if __name__=='__main__':
    build()
