"""Publish observable replies and execution receipts, never private reasoning."""
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / 'private/advisor-contact-completion-20261211'


def build():
    cases = []
    for path in sorted(FOLDER.glob('*-B-*.json')):
        raw = json.loads(path.read_text('utf8'))
        turns = []
        for turn in raw['dialogue']:
            turns.append({
                'turn': turn.get('source_turn'), 'customer': turn.get('input', '（定时评估，无客户新消息）'),
                'reply': turn['output'], 'job_status': turn['job_status'],
                'terminal_action': turn.get('terminal_action'),
                'communication': turn.get('communication', {}),
                'actions': [{k: record[k] for k in ('name', 'arguments', 'result')}
                            for record in turn.get('tool_evidence', [])
                            if record['name'] in ('handoff', 'update_communication')],
            })
        cases.append({'label': raw['label'], 'synthetic': bool(raw['case'].get('synthetic')),
                      'complete': raw['customer_tape_complete'], 'turns': turns})
    receipt = json.loads((FOLDER / 'settlement.json').read_text('utf8'))
    result = {
        'status': 'isolated_method_candidate_not_released', 'cases': cases,
        'change': 'Replace only contact method; identity, source facts, tools and permissions unchanged.',
        'review': 'Development review of whole replies and actual execution; not independent business acceptance.',
        'limits': ['Repeated #1813 runs are one real customer tape, not independent customers.',
                   'Historical follow-up customer words are not reactions to the new assistant.',
                   'Synthetic keep-chatting example is not a real English customer.',
                   'This evaluates rehearsal handoff, not external contact or advisor response.'],
        'remaining': ['Fee applicability error in #1535', 'Date/transport reasoning failures',
                      'Complete product/language/long-lifecycle acceptance and deployment'],
        'method_review': 'Three runs complete the accepted-contact handoff; explicit keep-chatting synthetic case does not hand off. This is only an execution-method result. Run 2 proactive hotel/meal explanation and later handoff recap use private-tour terms for a not-yet-confirmed guide/product arrangement; source applicability remains a content review gap. Length alone does not fail the method.',
        'settlement': receipt,
    }
    out = ROOT / 'docs/advisor-contact-completion-20261211'
    out.with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf8')
    esc = html.escape
    page = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>留资后的顾问承接验证</title><style>body{max-width:1000px;margin:36px auto;padding:0 20px;font:17px/1.7 system-ui}section{background:#f4f7fb;padding:22px;border-radius:12px;margin:20px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}summary{cursor:pointer}</style><h1>留资后的顾问承接验证</h1><section><p>原样例在客户提供LINE后继续问卷式追问，没有交接。候选仅替换联系方式技能：客户接受顾问接续后，保存来源并完成交接；客户明确只留作备用、继续AI咨询时尊重其选择。没有关键词裁决、强制问卷或新的主循环。</p><p>下列是可核对的回复、联系状态及交接记录。重复运行同一客户不增加独立场景数；英文反例是开发合成。交接后的Ok被停止处理属于预期，不能把cancelled一律当故障。</p></section>'''
    for case in cases:
        page += f'<section><h2>{esc(case["label"])} · {"合成反例" if case["synthetic"] else "真实客户原话回放"}</h2>'
        page += f'<p>客户原话序列完整：{case["complete"]}</p>'
        for turn in case['turns']:
                label = f'第{turn["turn"]}轮' if turn['turn'] else '定时评估'
                page += f'<details><summary>{label}：{esc(turn["customer"])}</summary><pre>{esc(turn["reply"])}</pre><p>执行：{esc(str(turn["terminal_action"]))} / {esc(turn["job_status"])}</p><details><summary>实际状态与动作</summary><pre>{esc(json.dumps({"communication":turn["communication"],"actions":turn["actions"]},ensure_ascii=False,indent=2))}</pre></details></details>'
        page += '</section>'
    page += f'<section><h2>费用及未完成范围</h2><p>本批费用及预留{receipt["cost_and_reservations_cny"]:.8f}元；未结算请求{receipt["unresolved_request_count"]}。未切换默认版本、未部署、未向客户发送消息。</p><p>三次留资交接和明确暂不交接反例的状态结果符合预期；不代表每句业务内容都已通过。第二次回放的定时补充及交接摘要，仍把私人团的酒店、餐食条件用于尚未确定导游／产品安排的客户，资料范围需要继续核对。所有定时评估已一并列出，没有只展示客户发言后的回复。</p><p>日期与交通推断、费用条件适用范围、完整产品与语言覆盖仍未通过。本报告只验证留资承接方法，不宣称总体接待已成熟。</p></section></html>'
    out.with_suffix('.html').write_text(page, 'utf8')
    print(json.dumps({'runs': len(cases), 'customer_turns': sum(bool(t['turn']) for c in cases for t in c['turns']),
                      'all_tapes_complete': all(c['complete'] for c in cases)}, ensure_ascii=False))


if __name__ == '__main__':
    build()
