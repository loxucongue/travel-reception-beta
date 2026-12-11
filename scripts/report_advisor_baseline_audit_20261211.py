"""Source-labelled comparison; old replies are evidence, never answer keys.

Offline only. Deliberately publish selected, reviewed public messages rather
than entire timelines, internal notes or provider requests.
"""
import hashlib
import html
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'private/advisor-history-20261211/lifecycles/manifest.json'
EXPERIMENT = ROOT / 'private/advisor-calculation-binding-20261211'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def public_message(event):
    if event.get('private') is not False:
        raise ValueError('Internal or unknown-visibility event cannot be published')
    actor = event.get('attribution')
    if actor not in ('customer', 'ai', 'inferred_human'):
        raise ValueError('Unreviewed actor')
    return {k: event.get(k) for k in
            ('source_event', 'timestamp', 'attribution', 'text', 'attachment_count')}


def selected(case, ids):
    if case.get('held_out'):
        raise ValueError('Do not expose held-out cases in a development report')
    index = {event['source_event']: event for event in case['timeline']}
    return [public_message(index[event_id]) for event_id in ids]


def build():
    manifest = read(SOURCE)
    cases = {c['id']: c for c in manifest['cases']}
    notes = [
        {'case': '1495', 'classification': '1.0与2.0共有的日期含义错误',
         'events': selected(cases['1495'], [47788, 47800, 47801, 47802, 50368, 51425]),
         'finding': '原客户明确说出发窗口。1.0曾把这段窗口当作六天假期；客户再说4月15日左右出发后，后续追单仍沿用六天假期。2.0也发生类似混淆。这不是2.0独有退化，更不能用旧回复验证新回复正确。',
         'lesson': '可以学习旧版先接住客户目标、说明可提供什么帮助再邀请联系的方法；不能继承错误假期、旧产品日期或未核实的返程承诺。',
         'beta_evidence': 'advisor-timing-check-20261211.html'},
        {'case': '1674', 'classification': '原接待以顾问为主，不能作旧AI质量基线',
         'events': selected(cases['1674'], [53858, 53920, 53922]),
         'finding': '原会话先出现自动回复异常的内部记录，后续选取回复归因为 inferred_human。这是来源推断，不是确认的AI输出。交通衔接和可游玩天数必须另有依据；顾问说过不等于事实正确。',
         'lesson': '新版应保留北京抵达、入藏交通、当地五天和离藏日期的独立含义；不以未经查询的火车耗时否决客户计划。',
         'beta_evidence': 'advisor-timing-memory-20261211.html'},
        {'case': '1813', 'classification': '可提炼的接待方法＋需保持范围的产品条件',
         'events': selected(cases['1813'], [57768, 57770, 57773]),
         'finding': '旧版直接承接四位以上独立成团诉求，再介绍可讨论的调整方向。方法值得保留；人数门槛和服务条件仍须当前资料支持。新版已从本次HTML关联中文导游四位以上选项，而非恢复旧目录。',
         'lesson': '已补联系人提供后的实际交接方法，三次重复回放有交接记录；明确希望继续当前平台咨询的反例仍保留AI。仅这些样本通过，不能推算整体通过率。',
         'beta_evidence': 'advisor-contact-completion-20261211.html'},
        {'case': '1535', 'classification': '资料版本与团型范围差异，不能只比较话术',
         'events': [],
         'finding': '旧版的中文拼团权益、价格不能作为新版英文私人团事实的替代。已将本次HTML中的24条小费条件关联到12个适用英文私人团产品；中文拼团未知项保持未知。',
         'lesson': '比较时分开评估有无依据、适用产品与接待表达。资料不足时看是否说明具体待确认项并继续提供帮助，不能为模仿旧版果断而编造金额。',
         'beta_evidence': 'advisor-data-repairs-20261211.html'},
    ]
    diagnostic = []
    for p in sorted((EXPERIMENT / 'results').glob('*.json')):
        if p.name.endswith('-request.json'):
            continue
        d = read(p)
        diagnostic.append({k: d.get(k) for k in ('arm', 'repeat', 'status', 'output', 'elapsed_seconds')})
    integration_path = ROOT / 'private/advisor-integrated-candidate-20261211/manifest.json'
    integration = read(integration_path) if integration_path.exists() else None
    tool_review_path = integration_path.parent / 'read-tool-review.json'
    return {
        'status': 'not_accepted_not_deployed',
        'source': str(SOURCE.relative_to(ROOT)),
        'source_sha256': hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        'inventory': [{
            'case': c['id'], 'held_out': c.get('held_out', False),
            'public_actor_counts': dict(Counter(e.get('attribution', 'unknown') for e in c['timeline'] if e.get('private') is False)),
            'excluded_private_or_unknown_visibility': sum(e.get('private') is not False for e in c['timeline']),
            'attachments_in_public_events': sum(e.get('attachment_count', 0) for e in c['timeline'] if e.get('private') is False),
        } for c in manifest['cases']],
        'cases': notes,
        'integration': ({k: integration[k] for k in ('status', 'digest', 'included', 'excluded', 'counts')}
                        if integration else None),
        'integrated_tool_review': read(tool_review_path) if tool_review_path.exists() else None,
        'rejected_experiment': {
            'review': read(EXPERIMENT / 'review.json'),
            'settlement': {k: read(EXPERIMENT / 'settlement.json')[k] for k in
                           ('known_cost_cny', 'unresolved_request_count', 'status')},
            'outputs': diagnostic,
        },
        'budget': {'calibration_cap_cny': 50, 'used_cny': 49.308974,
                   'remaining_cny': 0.691026, 'unallocated_expansion_cny': 150,
                   'unresolved_requests_in_latest_batch': 0},
        'next_steps': [
            '保持当前主循环；停止在同一失败例句上叠加提醒。已失败的计算语境候选不合入。',
            '下一轮先固定真实节点，分别列出客户已说什么、当前资料知道什么、工具算出什么及最终回答越过了哪一步。从本轮首次模型调用开始，允许工具继续执行；只改最后一轮输入不能验证首次理解或选择工具。不要给模型预置正确答案。',
            '如果要继续付费修复，需要调整首批50元评审门槛后的额度用途；不能把未通过校准说成通过并扩量。建议最多10元从既有未分配150元中转作小批修复，得到独立多轮证据后再评审。',
            '先做减法验证：在保留同一资料、历史和工具权限的情况下，只精简接待方法中的重复说明，与现有输入对照。它仍是假设，没有证明有效；若无改善不继续集成或扩大。',
            '基础资料恢复需要解决与12月6日清空要求的冲突。六条旧基础线路仍是离线候选；未经确认不加入有效知识。',
            '有效变化需回到完整生命周期与反例，不用下一步响应实验代替验收。最终合并候选还须多语言、界面、30分钟并发及部署验收。',
        ],
        'limits': ['四个开发案例，不是保留集成绩。未检视保留集正文，仅统计已有来源元数据。',
                   '原1.0资料不是当前事实；历史客户后续发言不是对新版回复的真实反馈。',
                   'inferred_human表示来源推断，内部通知不计作顾问公开解答。',
                   '当前新增实验已撤回；88项程序检查仅属于被拒绝候选，不代表当前回复改善。'],
    }


def generate():
    d = build()
    base = ROOT / 'docs/advisor-baseline-audit-20261211'
    base.with_suffix('.json').write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')
    esc = lambda s: html.escape(str(s))
    parts = ['<h1>1.0真实基线复核与2.0改造取舍</h1>',
             '<p>结论：1.0总体接待经验值得学习，但不能把每条旧回复当作正确答案。#1495的日期错误两版都存在；#1674主要是顾问接待。本报告保留原话与来源，重新区分共同问题、可迁移方法及资料差异。</p>',
             '<p><strong>当前仍未达到整阶段验收门槛，未部署或切换默认Beta。</strong></p>']
    for c in d['cases']:
        parts.append('<section><h2>#'+esc(c['case'])+'：'+esc(c['classification'])+'</h2><p>'+esc(c['finding'])+'</p>')
        for event in c['events']:
            actor = {'ai': '原AI', 'customer': '客户', 'inferred_human': '推定顾问'}[event['attribution']]
            parts.append('<h3>'+actor+' · 消息'+esc(event['source_event'])+'</h3><small>'+esc(event['timestamp'])+'</small><blockquote>'+esc(event['text'])+'</blockquote>')
        parts.append('<p>'+esc(c['lesson'])+'</p><a href="'+esc(c['beta_evidence'])+'">查看2.0对应证据</a></section>')
    parts.append('<section><h2>本轮实验：不采用无效改动</h2><p>固定真实失败节点，A为原输入；B仅给三条日历计算结果添加已存客户日期含义及原话来源。两组各重复三次，六条回复均继续混淆或重复询问明确的出发含义。没有证据表明此改动改善效果，已从运行代码撤回。</p><p>这是下一步回复诊断，未执行后续工具，不是六个独立案例或完整生命周期。费用¥0.06634024，未知用量0。</p>')
    for output in d['rejected_experiment']['outputs']:
        parts.append('<details><summary>'+esc(output['arm'])+' / '+esc(output['repeat'])+'</summary><blockquote>'+esc(output['output'])+'</blockquote></details>')
    parts.append('</section>')
    if d['integration']:
        parts.append('<section><h2>已完成的集成准备</h2><p>留资交接方法、中文包团选项、英文私人团小费与日期工具已合并为可复现的离线候选。52项相关检查通过，重复生成指纹一致。没有新增模型调用、激活数据版本或部署；旧基础资料仍未恢复。</p><p>候选指纹：<code>'+esc(d['integration']['digest'])+'</code></p><p>401个资料对象、26条费用条款、3条参考价格、1个介绍包、505个素材记录；记录数量不代表全部可用或完成审核。具体包括与排除范围见JSON清单。</p><p>组件分别测试不等于合并效果通过。日期诊断之前沿用旧方法控制变量，因此不得用其测试结果宣称此集成候选已完成质量验收。</p></section>')
    if d['integrated_tool_review']:
        review = d['integrated_tool_review']
        parts.append('<section><h2>集成后实际工具检查</h2><p>以冻结资料和2026年12月11日业务时间，经过实际read_catalog、quote和load_skill入口检查，不调用模型。检查数量：'+esc(json.dumps(review['counts'], ensure_ascii=False))+'。</p><p>四种模式中，六条中文西藏线可读到四位以上服务选项；十二条英文私人团各自保留两项小费，中文产品未串用。42条FAQ的对客答案保留私人团来源限定。江南自身的旧条款未被替换。</p><p>第一组报价检查统一以4人、2027年4月1日为条件，英文私人团选择private，其余选择shared。因此这80次资料不足也包含江南不匹配的拼团询价，不能解释为江南参考价不可用。另对江南三档独立团、四种模式共12次正向检查，均返回正确参考金额及年份未确认的条件，确定报价列表保持空。</p><p>西藏缺价仍返回资料不足；没有生成确定报价。能正确返回未知项不代表已具备完整销售资料，也不证明模型会准确转述。原平台模式的主动邀联权限仍关闭。</p><details><summary>逐产品、逐模式结果</summary><pre>'+esc(json.dumps(review['rows'], ensure_ascii=False, indent=2))+'</pre></details><details><summary>江南参考价格正向检查</summary><pre>'+esc(json.dumps(review.get('reference_price_probes', []), ensure_ascii=False, indent=2))+'</pre></details></section>')
    parts.append('<section><h2>下一步与未完成项</h2><ol>'+''.join('<li>'+esc(s)+'</li>' for s in d['next_steps'])+'</ol><p>首批¥50已用¥49.308974，余额¥0.691026；其余¥150未分配。原授权总额不变，不重复登记。调整其中最多10元作定向修复的确认待回复。</p></section>')
    parts.append('<section><h2>来源口径及报告边界</h2><ul>'+''.join('<li>'+esc(s)+'</li>' for s in d['limits'])+'</ul></section>')
    base.with_suffix('.html').write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>真实基线复核</title><style>body{max-width:1050px;margin:32px auto;padding:0 20px;font:16px/1.8 system-ui;background:#f4f7fa;color:#17263c}section{background:white;padding:24px;border:1px solid #ccd8e3;border-radius:10px;margin:20px 0}blockquote{white-space:pre-wrap;overflow-wrap:anywhere;margin:12px 0;padding:16px;background:#edf3f8}li{margin:10px 0}a{color:#0751a0}summary{cursor:pointer}</style><main>'+''.join(parts)+'</main></html>', encoding='utf-8')
    print(base.with_suffix('.html'))


if __name__ == '__main__':
    generate()
