"""Manual-review evidence for synthetic language checks and rejected style trial."""
import hashlib
import html
import json
from pathlib import Path
from scripts.advisor_language_acceptance_20261211 import PRIOR

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def summarize(folder, case, decision, review):
    path = ROOT / 'private' / folder / f'{case}-B-1.json'
    raw = read(path)
    if not raw.get('customer_tape_complete') or raw.get('failure') or raw.get('pending'):
        raise ValueError('Review does not represent a complete run')
    return {'fixture': raw['case']['id'], 'synthetic': True, 'real_customer_count': 0,
        'source': str(path.relative_to(ROOT)), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'release_digest': raw['digest'], 'model_spec': raw['model_spec'],
        'decision': decision, 'developer_review_not_business_approval': review,
        'turns': [{'customer': t.get('input'), 'reply': t.get('output'), 'status': t.get('job_status'),
            'tool_statuses': [{'name': e['name'], 'status': e['result'].get('status')}
                for e in t.get('tool_evidence', [])],
            'communication': t.get('communication'),
            'invitation_receipts': len(t.get('invitation_history', {}).get('recorded_contact_invitations', [])),
            'first_effective_seconds': t.get('metrics', {}).get('first_effective_seconds'),
            'total_seconds': t.get('metrics', {}).get('total_seconds')}
            for t in raw['dialogue']]}


def main():
    cases = [
        summarize('advisor-language-acceptance-20261211', -901001, '语言与模式分离样本通过；可用但可润色',
            '四轮含英语介绍、局部修改、拒绝换平台和转中文。保留英文导游私人团及原平台模式，未发换平台邀请。修改方案只记录七个既有日程，把新增休息日作为待确认假设；不能说已完成可执行八日方案。内部目录说明、重复追问仍偏重。早餐费用在尚未核价的产品中应随最终包含范围确认，不借本次概述承诺已报价。'),
        summarize('advisor-language-acceptance-20261211', -901002, '明确服务要求、儿童费用及拒联承接样本通过；可用但可润色',
            '英语表达仍讨论客户指定的中文导游拼团；儿童未按成人计价，未知费用未编造。首次邀请后，客户补信息时未再次索取，暂不留资后仍展示行程。回复较长，反复强调资料和顾问缺口；未验证主动沉默任务或英文界面展示质量。'),
        summarize('advisor-delivery-trial-20261211', -901002, '不采用此表达候选',
            '只替换 response_style，事实、工具和核心方法相同。第二轮重复上一轮联系方式邀请；第四轮把扎基寺混写成 Zhaiji hotel。工具卡的原始行程正确写拉萨希尔顿惠庭，错误产生在后续自然语言转述。不能把部分回复缩短当作质量提升。单次对照未证明风格修改是唯一因果，不扩大此候选。'),
    ]
    settlements = [read(ROOT / 'private' / name / 'settlement.json') for name in
        (*PRIOR, 'advisor-language-acceptance-20261211', 'advisor-delivery-trial-20261211')]
    if any(s['unresolved_request_count'] for s in settlements):
        raise ValueError('Unknown usage must remain reported')
    total = sum(s['known_cost_cny'] for s in settlements)
    draft = read(ROOT / 'docs/inherited-business-review-20261211.json')
    result = {'stage_status': 'in_progress_not_accepted_or_deployed',
        'source_review': {'facts': draft['fact_count'], 'prices': sum(p['proposed_prices'] for p in draft['products']),
            'materials_hash_verified': draft['verified_material_count'], 'ordered_groups': draft['ordered_group_count'],
            'public_projection_changed': False, 'introduction_source_gate_passed': False,
            'missing_reference_groups': len(draft['unresolved_introduction_references']),
            'report': 'inherited-business-review-20261211.html'},
        'cases': cases, 'unique_synthetic_scenarios': 2, 'completed_runs': 3,
        'customer_turns': 12, 'real_customer_scenarios_added': 0,
        'style_trial_unrun': ['synthetic-platform-language-switch', 'real #1658 transfer case'],
        'reason_not_expanded': 'Candidate exhibited repeated invitation and wrong hotel in the first complete tape; no justification for spending remaining allocation on wider acceptance.',
        'cost': {'language_baseline_cny': settlements[-2]['known_cost_cny'],
            'rejected_style_cny': settlements[-1]['known_cost_cny'],
            'new_this_step_cny': sum(s['known_cost_cny'] for s in settlements[-2:]),
            'first_calibration_spent_cny': total, 'first_50_remaining_cny': 50 - total,
            'unknown_requests': 0, 'expanded_150_allocated_cny': 0},
        'validation': {'source_review_related_passed': 29, 'configuration_isolation_passed': 1,
            'runtime_changes_this_step': False, 'previous_runtime_full_suite': 1110,
            'browser_visual_check_this_step': False, 'deployment_attempted': False},
        'remaining': [
            '六条旧基础依赖取舍已给出具体报告；恢复到有效Beta资料的范围确认仍待回复，候选只离线保存。',
            '图文介绍还需事实重新关联和视觉复核；原 service.requirements 的6处缺引不是已经通过。',
            '日期改口误解、最终答案错误转述、重复邀请仍未形成稳定闭环；不再用新禁令或机械删句掩盖。',
            '继续以相同资料、模型、真实对话节点区分资料补齐与方法效果；合成英文仅补边界，不能替代真实生命周期。',
            '完整40场景、中英文及产品覆盖、保留集、浏览器和30分钟负载验收仍未完成。']}
    target = ROOT / 'docs/advisor-language-acceptance-20261211'
    target.with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
    (ROOT / 'private/advisor-delivery-trial-20261211/manual-review.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
    esc = html.escape
    page = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>业务资料与多语言接待验证</title><style>body{font:16px/1.7 system-ui;max-width:1100px;margin:36px auto;padding:0 22px;color:#1c2d40;background:#f7f9fc}section{background:white;padding:24px;margin:16px 0}pre{white-space:pre-wrap;font:inherit;overflow-wrap:anywhere}summary{padding:12px;cursor:pointer}table{border-collapse:collapse;width:100%}td,th{padding:10px;border:1px solid #ccd5dd;text-align:left}</style>'
    page += '<h1>业务资料与多语言接待验证 · 2026-12-11</h1><p><b>阶段仍在执行，没有部署；正向表达示例候选不采用。</b>本报告的2个独立对话均为开发构造的验收场景，不是真实英文客户，不计入真实客户样本或转化指标。</p>'
    page += '<section><h2>先解决模型能够依据什么回答</h2><p>112条旧来源、150条价格候选和60个介绍组已整理，60个不同素材哈希核验通过。全部离线保存，对客知识未变。6处旧公共引用仍缺来源，未通过介绍资料门槛。</p><p><a href="inherited-business-review-20261211.html">查看具体继承取舍、计算条件与原文</a></p></section>'
    for item in cases:
        page += '<section><h2>' + esc(item['fixture']) + '</h2><p><b>' + esc(item['decision']) + '</b></p><p>' + esc(item['developer_review_not_business_approval']) + '</p>'
        for turn in item['turns']:
            page += '<details><summary>' + esc(turn['customer'] or '后台') + '</summary><pre>' + esc(turn['reply'] or '[无回复]') + '</pre><p>工具：' + esc(', '.join(t['name'] + ':' + str(t['status']) for t in turn['tool_statuses'])) + '</p></details>'
        page += '</section>'
    page += '<section><h2>费用与剩余工作</h2><p>本步新增费用¥%.4f；首批50元累计¥%.4f，剩余¥%.4f。未知用量0，其余150元未扩大分配。</p>' % (result['cost']['new_this_step_cny'], total, 50 - total)
    page += '<p>29项资料/来源回归和1项配置隔离检查通过；本步未改运行时。此前全量1110项通过，不能代替本批模型效果或未执行的浏览器验收。</p><ul>' + ''.join('<li>' + esc(s) + '</li>' for s in result['remaining']) + '</ul></section></html>'
    target.with_suffix('.html').write_text(page, encoding='utf8')
    coverage_path = ROOT / 'docs/advisor-business-coverage-20261211.json'
    coverage = read(coverage_path)
    coverage['latest_evidence'] = target.name + '.html'
    coverage['synthetic_language_checks'] = {'scenarios': 2, 'turns': 8, 'real_customer_count': 0,
        'status': 'mode_separation_examples_passed_not_full_language_acceptance',
        'style_comparison': 'rejected_after_4_turns_no_further_expansion'}
    coverage_path.write_text(json.dumps(coverage, ensure_ascii=False, indent=2), encoding='utf8')
    path = ROOT / 'docs/advisor-quality-plan-20261211.html'; plan = path.read_text(encoding='utf8')
    marker = '<!-- language-style-evidence-20261211 -->'
    if marker not in plan:
        plan = plan.replace('</body>', marker + '<section><h2>多语言接待补充与表达候选反证</h2><p>两条合成四轮会话验证语言与服务模式分离、儿童未知价及拒联后继续咨询；不冒充真实英文会话。仅替换表达风格的对照出现重复邀联及酒店误述，未采用，停止扩大该候选。</p><p>详见<a href="advisor-language-acceptance-20261211.html">完整逐轮证据与费用</a>。本步新增约2.04元；首批累计约35.69元，未启动其余150元。未部署，整阶段继续。</p></section></body>')
    path.write_text(plan, encoding='utf8')
    print(json.dumps(result['cost'], ensure_ascii=False))


if __name__ == '__main__': main()
