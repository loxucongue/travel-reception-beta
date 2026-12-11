"""Publish reviewed, customer-safe excerpts; never publish frozen model requests."""
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build():
    batch = ROOT / 'private/advisor-timing-memory-20261211'
    settlement = json.loads((batch / 'settlement.json').read_text('utf8'))
    cases = []
    for number in (1495, 1674):
        source = json.loads((batch / f'{number}-B-1.json').read_text('utf8'))
        turns = []
        for step in source['dialogue']:
            if not step.get('source_turn'):
                continue
            turns.append({'turn': step['source_turn'], 'customer': step['input'],
                'reply': step['output'], 'dates': step['trip']['dates'],
                'tools': [item.get('name', item.get('tool', '')) for item in step.get('tool_evidence', [])]})
        cases.append({'conversation': number, 'verdict': source['quality_verdict'],
            'review': source['manual_review'], 'turns': turns})
    result = {'status': 'candidate_not_accepted_not_deployed', 'model': 'deepseek-flash',
        'deterministic_tests': {'passed': 1143, 'warnings': 2, 'seconds': 388.02},
        'settlement': settlement, 'cases': cases,
        'scope': 'Two real customer tapes, eight customer turns; neither lifecycle complete. Extra worker snapshots are not customer turns. No real customer sending.',
        'limitations': [
            'Historical customer continuations are not reactions to the newly generated replies. #1674 turn 6 references eight days, while the new branch discusses a five-day local trip; assess this as a branch ambiguity.',
            'Schema migration tested on isolated fixtures only; existing Beta data and deployed release unchanged.',
            'Planning-example candidate rejected separately: three frozen-node probes, five turns of #1495 and two of #1674; cost 1.35456440 yuan.',
            'Exact repeated-fact indexing reduced input size but did not reliably improve quality; it remains an offline experiment, not runtime.',
            'Correct source-backed memory does not ensure correct final travel advice; no release quality gate passed.']}
    out = ROOT / 'docs/advisor-timing-memory-20261211'
    out.with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf8')
    esc = lambda value: html.escape(str(value))
    body = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>日期记忆改造与真实回放</title><style>body{max-width:1000px;margin:32px auto;padding:0 20px;font:17px/1.7 system-ui;color:#172335;background:#f7f9fc}section{background:white;border:1px solid #dce3ee;border-radius:12px;padding:24px;margin:20px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}summary{cursor:pointer;font-weight:600}h1{font-size:28px}</style><h1>日期记忆改造与真实回放 · 2026-12-11</h1>
    <section><h2>结论：结构修正有效，回答效果尚未通过</h2><p>模型现在可以分别保存到达北京、从北京出发、离开西藏等日期，独立保留客户来源与更正。#1674 已能发现“1月6日到北京，却改成1月5日坐火车”的矛盾。</p><p>但 #1495 仍把出发区间的20日用于解释返程是否合适；#1674 仍把离开西藏的期限解释成必须飞走，并出现无工具依据的农历核对。这些会影响客户决策，不属于单纯文风问题。本候选不切换默认版本。</p></section>
    <section><h2>为什么改，改了什么</h2><p>原结构只有一条日期 Claim，无法完整表达跨城市的多个独立日期。此次将 dates 改为按事项保存的 Claim 集合，增加地点、到达／离开／当地服务等含义，以及最早／最晚边界。沿用 update_trip，不增加 Agent、线路专用工具或关键词裁决。</p><p>工具继续只校验来源、参数、版本及状态；语义解释仍由模型负责。单次迁移脚本保留原始值与证据，更新当前方案绑定，排空任务、备份并核验环境后才能执行。旧执行协议必须重新编译，不静默兼容。</p><p>压缩重复事实和改写规划技能的独立试验没有达到质量门槛，未混入本候选。本轮日期测试仍使用原接待技能及相同资料。</p></section>
    <section><h2>测试与费用边界</h2><p>全量程序测试 1,143 项通过，2 条既有依赖警告；不代表业务效果通过。两个真实客户片段共8轮，剩余11轮未运行。历史客户原话并非针对新回答的真实反馈，尤其 #1674 第6轮须标记分支歧义。</p>'''
    body += f'<p>本日期候选实付 {settlement["known_cost_cny"]:.8f} 元，未结算请求 {settlement["unresolved_request_count"]}；未用额度已退回原账本。没有扩大首批校准额度。</p></section>'
    for case in cases:
        body += f'<section><h2>#{case["conversation"]} · {len(case["turns"])}轮</h2><p>{esc(case["review"]["reason"])}</p>'
        for turn in case['turns']:
            body += f'<details><summary>第{turn["turn"]}轮：{esc(turn["customer"])}</summary><h3>候选实际回复</h3><pre>{esc(turn["reply"])}</pre><h3>当轮日期记录（可追溯原话）</h3><pre>{esc(json.dumps(turn["dates"],ensure_ascii=False,indent=2))}</pre></details>'
        body += '</section>'
    body += '''<section><h2>下一步与未完成项</h2><p>先区分两类剩余失败：一是模型把客户日期重新解释错，二是工具尚未提供足够的行程衔接依据。用当前资料逐项核对可计算的日期与交通、当地服务天数，保留资料未知项，不能用更多禁止句代替依据。修改后先回放上述失败节点及反例，再扩大生命周期。</p><p>完整40场景／中英文各20／至少12多轮、关键风险重复、业务界面及30分钟并发验收尚未全部完成；现有数据库未迁移、服务器未部署。继承1.0基础资料的独立审核仍待处理，未静默恢复旧资料。</p></section></html>'''
    out.with_suffix('.html').write_text(body, 'utf8')
    return result


if __name__ == '__main__':
    report = build()
    print(json.dumps({'cases': len(report['cases']), 'turns': sum(len(c['turns']) for c in report['cases'])}))
