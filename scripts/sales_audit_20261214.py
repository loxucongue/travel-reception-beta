"""Offline audit of provider-visible evidence and enacted replies. Never score wording."""
from collections import Counter
import json
from html import escape
from scripts.harbin_catalog_20261213 import WORK, read, write
from scripts.winter_report_20261213 import report


def trace(path, key):
    seen={}
    for file in sorted((path/'requests'/key).glob('*.json')):
        request=read(file)
        for msg in request['body']['messages']:
            if msg['role']!='tool' or not msg.get('tool_call_id'):
                continue
            try:
                tool=json.loads(msg['content'])
            except (ValueError,TypeError):
                continue
            if not isinstance(tool,dict) or tool.get('quote_kind')!='unpriced':
                continue
            seen.setdefault(msg['tool_call_id'],dict(request=file.name,turn=request['turn'],
                missing_band='applicable_recorded_price_band' in tool.get('missing',[]),
                optional_next_step=bool(tool.get('optional_next_step')),
                cost_evidence=bool(tool.get('cost_items_to_explain',{}).get('facts'))))
    return list(seen.values())


def inspect_session(path, log, key):
    receipts=[]
    for number,turn in enumerate(log['dialogue'],1):
        actions=[]
        for e in turn['tool_evidence']:
            r=e.get('result') or {}
            if r.get('status')!='success' or r.get('already_presented'):
                continue
            if e['name']=='present' and r.get('turn_complete'):
                actions.extend(e['arguments'].get('asked_for',[]))
        comm=turn.get('communication') or {}
        receipts.append(dict(number=number,source=turn.get('source_turn'),inbound=bool(turn.get('input')),
            action=turn.get('terminal_action'),question_labels=list(dict.fromkeys(actions)),
            current_channel=(comm.get('channel_preference') or {}).get('value'),
            allow_outreach=(comm.get('proactive_permission') or {}).get('value'),
            committed_invitations=len((turn.get('invitation_history') or {}).get('recorded_contact_invitations',[]))))
    return dict(digest=log['digest'],turns=receipts,unpriced=trace(path,key))


def audit(path):
    cases={f.stem:inspect_session(path,read(f),f.stem) for f in sorted(path.glob('*-B-*.json'))}
    stats=Counter()
    for case in cases.values():
        for t in case['turns']:
            stats['inputs' if t['inbound'] else 'scheduled']+=1
            stats['marked_questions']+=bool(t['question_labels'])
            stats['invitation_actions']+=t['action']=='contact_invitation'
            if not t['inbound']:
                stats['wait']+=t['action']=='wait'
        for v in case['unpriced']:
            stats.update({k:int(v[k]) for k in ('missing_band','optional_next_step','cost_evidence')})
    write(path.parent/'sales-audit.json',dict(counts=dict(stats),cases=cases))
    print(path.parent.name,dict(stats))


    return cases


def index():
    links=[]
    cases={}
    titles={'wire':'核价建议传递','consult':'提问与顾虑','support':'逐团费用依据',
            'channels':'沟通偏好与沉默','final':'新场景与长对话','polish':'三组定向复测'}
    for phase in ('questions','sales','silence','fresh'):
        order={key:i for i,key in enumerate(titles)}
        for path in sorted((WORK/phase).glob('*/D'),key=lambda p:order.get(p.parent.name,len(order))):
            if not (path.parent/'assessment.json').exists():
                continue
            name=path.parent.name
            scores=read(path.parent/'assessment.json')
            report(path)
            links.append(f'<a href="顾问接待复盘-{escape(name)}.html">{escape(titles.get(name,name))} ↗</a>')
            for key,row in audit(path).items():
                case=read(path/(key+'.json'))
                title=escape(titles.get(name,name))
                pieces=[f'<h3>{title} <small>{escape(row["digest"][:8])}</small></h3>',
                        '<aside>'+escape(scores.get(key,'未评定'))+'</aside>']
                for turn,info in zip(case['dialogue'],row['turns'],strict=True):
                    guest=turn.get('input')
                    pieces.append('<p class="guest">'+escape(guest or '模拟沉默后评估')+'</p>')
                    call_info=[]
                    for q in row['unpriced']:
                        if q['turn']!=info['source'] and not (not guest and q['turn']=='silence'):
                            continue
                        notes=['需另核费用']
                        if q['optional_next_step']:
                            notes.append('已传邀联建议')
                        if q['cost_evidence']:
                            notes.append('已传费用项目')
                        call_info.append(' · '.join(notes))
                    if call_info:
                        pieces.append('<small>模型收到　'+escape(' / '.join(dict.fromkeys(call_info)))+'</small>')
                    for e in turn['tool_evidence']:
                        r=e.get('result') or {}
                        if e['name']!='present' or r.get('status')!='success' or r.get('already_presented'):
                            continue
                        if r.get('kind')=='introduction':
                            pieces.append('<small>已展示介绍包，图文见分组复盘</small>')
                        for card in r.get('cards',[]):
                            if card.get('reason'):
                                pieces.append('<p>'+escape(card['reason'])+'</p>')
                    msg=turn.get('output') or ('等待' if info['action']=='wait' else turn.get('job_status',''))
                    pieces.append('<p>'+escape(msg)+'</p>')
                    trace=[]
                    if info['current_channel']=='current_platform':
                        trace.append('已记原平台')
                    if info['allow_outreach']=='declined':
                        trace.append('已记拒绝触达')
                    if info['action']=='handoff':
                        trace.append('模拟交接')
                    trace.append('累计邀联记录 '+str(info['committed_invitations']))
                    pieces.append('<footer>'+escape(' · '.join(trace))+'</footer>')
                cases.setdefault(key,[]).append('<article>'+''.join(pieces)+'</article>')
    sections=[]
    for key,items in sorted(cases.items(),key=lambda pair:(-len(pair[1]),pair[0])):
        label='历史客户输入' if int(key.split('-')[0])<900000 else '设计对话'
        sections.append(f'<details><summary>{label}　{escape(key)}　·　{len(items)} 份记录</summary>'
                        '<section>'+''.join(items)+'</section></details>')
    html="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>顾问接待复核 · 12 月 14 日</title>
    <style>body{font:16px/1.65 system-ui;color:#16394a;background:#f2f6f7;max-width:1540px;margin:auto;padding:3vw}
    h1{font-size:clamp(23px,3vw,36px);margin:0}header{max-width:58em}nav{display:flex;gap:10px;flex-wrap:wrap;margin:20px 0}
    a{background:#115e59;border-radius:7px;padding:7px 14px;color:white;text-decoration:none}
    details{padding:14px;background:white;border-radius:12px;margin:12px 0}
    section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr));gap:16px}
    article{overflow-wrap:anywhere}summary{cursor:pointer;font-weight:600}
    small,footer{font-size:13px;color:#45677a}aside{padding:10px;background:#fef4da;border-radius:6px}
    p{background:#f2f5f8;padding:11px;white-space:pre-line;border-radius:12px;margin:8px 0}
    .guest{margin:20px 0 10px 12%;background:#d5f4e7}footer{border-bottom:1px solid #ddd;padding-bottom:8px}
    </style><h1>顾问接待复核 · 12 月 14 日</h1>
    <header>先看客人说了什么，再看回复有没有依据、是否值得继续聊。相同编号的多次演练并排展示，同一组内保留原始次序。
    绿色为客户消息或模拟时钟事件。邀联次数按工具回执统计，自由文字须另看。工具建议只表示有这个选择。
    历史后续输入沿用旧对话。所有演练都未向客户发送消息。内部复核资料，仅供本机查看。</header>"""
    (WORK/'顾问接待对照-20261214.html').write_text(
        html+'<nav>'+''.join(links)+'</nav>'+''.join(sections)+'</html>',encoding='utf8')


if __name__=='__main__':
    index()
