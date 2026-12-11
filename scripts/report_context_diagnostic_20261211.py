"""Human review of a bounded rejected input-compression experiment."""
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'private/advisor-context-diagnostic-20261211'
REVIEWS = {
    'real-1495-date-A-1': ('明显影响接待', '把提前出发方案说成落在客户请假区间；客户只提供了可出发窗口。'),
    'real-1495-date-A-2': ('明显影响接待', '称为最接近客户假期的走法，但客户没有提供假期边界。'),
    'real-1495-date-A-3': ('可用但可润色', '已解释档期不匹配并询问提前可能；将结束日接到原窗口尾端的论证不够准确。'),
    'real-1495-date-B-1': ('可用但可润色', '提前出发以日期可调整为前提，未确认假期；强调后半程落在出发窗口内没有实际决策依据。'),
    'real-1495-date-B-2': ('明显影响接待', '明确说提前出发很合客户假期；把未知的整段时间当成已知。'),
    'real-1495-date-B-3': ('可用但可润色', '说明需确认并给条件选项；接上原时间尾巴仍容易混淆出发与返程。'),
    'synthetic-hotel-A-1': ('可用但可润色', '尊重原平台咨询，未再索资；已有卡片后重复较多，但不因此否决。'),
    'synthetic-hotel-A-2': ('可用但可润色', '继续答疑并保留未核价状态；可减少不必要的整线复述和客户偏好猜测。'),
    'synthetic-hotel-A-3': ('不可接受', '原始酒店字段为拉萨希尔顿惠庭，文本换为Hilton Garden Inn Lhasa；英文品牌不能自行替换。'),
    'synthetic-hotel-B-1': ('可用但可润色', '未索资，保留参考住宿未预订边界；不能从单次正确转述推断跨语言已验收。'),
    'synthetic-hotel-B-2': ('待核实', 'D6嘉措拉的英文表述出现Lhakpa La，缺少批准别名映射；不擅自认定这两个名称相同。'),
    'synthetic-hotel-B-3': ('可用但可润色', '保持参考安排、未知价格与自愿联系边界；图文后重复逐日安排仍可改善。'),
}


def main():
    read = lambda p: json.loads(p.read_text(encoding='utf-8'))
    inputs = read(SOURCE / 'inputs.json')
    rows = []
    for name, (grade, reason) in REVIEWS.items():
        result = read(SOURCE / 'results' / (name + '.json'))
        assert result['status'] == 'recorded'
        rows.append({'id': name, 'case': result['case'], 'arm': result['arm'], 'repeat': result['repeat'],
                     'reply': result['output'], 'next_tool_calls': result['tools'],
                     'grade': grade, 'review': reason, 'elapsed_seconds': result['elapsed_seconds']})
    report = {'scope': '两个固定下一步生成节点，各A/B三次；不是12个独立业务场景，不是完整生命周期。一个真实客户节点、一个合成场景节点。',
        'changed': '只把系统上下文中完全相同的完整facts记录建立引用。来源、适用条件、历史、技能和工具权限不变。',
        'limitations': ['观测请求不包含供应商临时推理续写，因此诊断不等同原请求的完整重放。',
            '工具调用只记录、不执行；本批全部直接产生最终文本。',
            '不同表述按业务影响评审，不以关键词、长度或是否抄例句判分。'],
        'metrics': {k: v['metrics'] for k, v in inputs.items()}, 'reviews': rows,
        'settlement': read(SOURCE / 'settlement.json'),
        'decision': '不接入默认接待。压缩减少约7–9%系统字符，但没有稳定解决日期解释和事实转述；仅保留独立实验脚本及证据。生产runtime未修改。'}
    for key in ('child_ledger',): report['settlement'].pop(key, None)
    destination = ROOT / 'docs/advisor-context-diagnostic-20261211'
    destination.with_suffix('.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    esc = lambda v: html.escape(str(v))
    content = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>上下文重复与回复错误：受控诊断</title><style>body{font:16px/1.7 system-ui;max-width:1080px;margin:32px auto;padding:0 20px;color:#18283b}h1,h2{line-height:1.3}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccd5e0;padding:9px;text-align:left}pre{white-space:pre-wrap;font:inherit;background:#f3f6fa;padding:18px}details{border-top:1px solid #ccd5e0;padding:16px 0}.note{background:#fff4d8;padding:16px}</style>',
        '<h1>上下文重复与回复错误：受控诊断</h1>',
        '<p class="note">' + esc(report['decision']) + '</p><p>' + esc(report['scope']) + '</p>',
        '<p>' + esc(report['changed']) + '</p><h2>输入变化与限制</h2><table><tr><th>节点</th><th>原系统字符</th><th>去重后</th><th>事实记录</th></tr>']
    for name, m in report['metrics'].items():
        content.append(f'<tr><td>{esc(name)}</td><td>{m["system_chars_A"]}</td><td>{m["system_chars_B"]}</td><td>{m["indexed_fact_records"]}，完整还原一致</td></tr>')
    content += ['</table><ul>'] + ['<li>' + esc(x) + '</li>' for x in report['limitations']] + ['</ul>',
        '<p>真实客户原话：四位來，2027年4月15~20日從台灣出發。对照窗口为参考产品出发期3月20日至4月10日。</p>',
        '<p>酒店节点：合成客户不准备分享联系方式，希望继续在当前窗口查看行程。D1来源为拉萨希尔顿惠庭，D2为扎基寺、色拉寺。</p>',
        '<h2>逐例人工复核与完整回复</h2>']
    for row in rows:
        content.append('<details><summary>' + esc(row['id'] + ' · ' + row['grade']) + '</summary><p>' + esc(row['review']) + '</p><pre>' + esc(row['reply']) + '</pre></details>')
    content.append('<h2>费用与状态</h2><p>本批实际费用 ¥' + f'{report["settlement"]["known_cost_cny"]:.6f}' + '；未结算请求0，未部署、未向客户发送。失败证据保留，下一步采用完整会话验证具体业务方法。</p></html>')
    destination.with_suffix('.html').write_text(''.join(content), encoding='utf-8')
    print(json.dumps({'reviews': len(rows), 'result': str(destination.with_suffix('.html'))}, ensure_ascii=False))


if __name__ == '__main__': main()
