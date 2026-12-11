"""Keep failed reduced-context diagnostics distinct from lifecycle acceptance."""
import html
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/advisor-calendar-20261211'
def read(p):return json.loads(p.read_text('utf8'))


def main():
    receipt=read(OUT/'settlement.json');life=read(OUT/'1495-B-1.json')
    probes=[read(OUT/'compact-probe'/f'{n}.json') for n in range(1,4)]
    total=sum(read(ROOT/f'private/{p}/settlement.json')['known_cost_cny'] for p in (
        'lifecycle-20261211/calibration','advisor-quality-20261211','advisor-history-20261211',
        'advisor-receipts-20261211','advisor-calendar-20261211'))
    data={'quality_gate':'not_passed','deployed':False,'execution_contract':'communication-receipts-v7',
        'tests':{'previous_full_suite_passed':1108,'final_calendar_related_passed':62},
        'full_lifecycle_completed':False,'stopped_after_customer_turn':2,
        'cost':{'batch_cny':receipt['known_cost_cny'],'dec11_first_calibration_cny':total,
            'first_50_remaining_cny':50-total,'unresolved':receipt['unresolved_request_count']},
        'conclusion':'Removing misleading departure-query derivatives is a valid tool contract correction, but did not resolve invented return-deadline claims. Three compact, no-tool-loop capability probes also showed this tendency. This does not prove which model or input factor is responsible, or that all Flash conversations fail.',
        'review':'Developer review only, not business acceptance. Diagnostic prompts are not full framework tests or same-condition causal comparisons.',
        'dialogue':[{'input':t['input'],'output':t['output']} for t in life['dialogue'] if 'input' in t],
        'diagnostics':[{'status':p['status'],'output':p['output']} for p in probes],
        'next':['Resolve explicit inherited-product dependencies before full product acceptance',
            'Evaluate diverse untouched lifecycles using graded business criteria; do not use one case as a global success/failure rate',
            'Separate customer intent from product availability and proposed alternatives in business methods; test a new hypothesis before any more paid reruns',
            'No default release until original quality and operation gates pass']}
    (ROOT/'docs/advisor-calendar-20261211.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    turns=''.join('<details><summary>客户：'+html.escape(t['input'])+'</summary><pre>'+html.escape(t['output'])+'</pre></details>' for t in data['dialogue'])
    diagnostics=''.join('<details><summary>精简输入诊断 '+str(i+1)+'</summary><pre>'+html.escape(p['output'])+'</pre></details>' for i,p in enumerate(probes))
    page=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>出发日期工具修正与诊断</title><style>body{{font:16px/1.7 system-ui;max-width:960px;margin:40px auto;padding:0 24px;background:#f5f7fa;color:#243145}}section{{background:white;padding:24px;margin:18px 0;border-radius:12px}}pre{{white-space:pre-wrap;font:inherit}}summary{{cursor:pointer;padding:12px}}</style>
<h1>出发日期工具修正与诊断</h1><p>2026-12-11 · 候选未通过质量门槛 · 未部署</p>
<section><h2>修正的具体问题</h2><p>原reference_departures在筛选可出发日期时，还返回“行程是否落在查询窗口内”和“距窗口结束剩余几天”。出发查询的结束日不是客户回程期限；即使这些数字算得正确，也不是这个工具该暗含的业务问题。</p><p>现已删除两项衍生字段，仅保留参考出发日、对应当地行程结束日及明确的departure_search用途。日期、名单与来源计算保持不变，不增加关键词拦截，不改变客户状态或产品承诺。</p></section>
<section><h2>实际测试与局限</h2><p>同一真实客户生命周期复测到第2轮，模型仍将建议日期与“假期尾端”关联，因此提前判定候选未通过，不把剩余未跑的轮次算完成。下面保留实际两轮输出。</p>{turns}<p>另以相同客户原话、首轮回答和精简的产品事实／计算结果做3次小规模诊断，仍出现无依据的假期尾端表达。诊断关闭工具循环，只检查组织答案的能力，不等于架构验收，也不是严格单变量比较；不能据此认定“只要上下文短就好”，或“Flash所有场景都不行”。</p>{diagnostics}</section>
<section><h2>目前能下的结论</h2><ul><li>实际邀联记录和日期含义结构已有程序验证；上一完整五轮只邀联一次，但不足以宣称稳定解决重复邀联。</li><li>日期计算工具的返回边界已经清理；模型把产品建议包装成客户条件的问题仍存在。</li><li>资料继承缺口与回复组织问题需要分别处理，不能继续用缺失的基础报价测试“能否准确报价”。六条恢复草稿仍未启用。</li><li>原有程序回归1108项通过，本次最后的日期／执行相关62项通过；测试计数不代表业务通过率。完整中英文保留集、业务抽审、浏览器与运行观察仍未完成。</li></ul></section>
<section><h2>费用与后续</h2><p>本批¥{receipt['known_cost_cny']:.4f}，12月11日首批累计¥{total:.4f}，首批50元余¥{50-total:.4f}。未知用量0，未使用分配已归还；剩余150元未扩大。</p><p>后续在新假设与资料边界明确后继续真实多轮回放，不再重复原样失败候选。按“可用／可润色／明显影响／不可接受”逐例复核；没有留联系方式不自动失败，错误客户条件和无依据承诺不能靠漂亮措辞通过。</p><p><a href="advisor-receipts-20261211.html">上一候选：日期含义与邀联执行记录</a> · <a href="advisor-continuation-20261211.html">来源回放修复及三条生命周期</a></p></section></html>'''
    (ROOT/'docs/advisor-calendar-20261211.html').write_text(page,'utf8')
    plan=ROOT/'docs/advisor-quality-plan-20261211.html'
    content=plan.read_text('utf8');marker='<!-- calendar-evidence-20261211 -->'
    if marker not in content:
        content=content.replace('</body></html>',f'{marker}<section><h2>执行状态与计算边界更新</h2><p>日期含义／精度、实际邀联记录已实现；完整程序1108项通过，日期工具修正后62项专项通过。新增连续5轮＋1轮主动跟进、后续2轮及3次诊断仍未证明日期表述可靠；未切换默认Beta。</p><p>截至本批，首批累计¥{total:.4f}，剩余¥{50-total:.4f}，未知费用0。见<a href="advisor-calendar-20261211.html">最新证据报告</a>，未完成范围和资料恢复问题继续保留。</p></section></body></html>')
        plan.write_text(content,'utf8')
    print(json.dumps(data['cost']))

if __name__=='__main__':main()
