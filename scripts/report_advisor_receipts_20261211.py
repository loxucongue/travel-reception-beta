"""Full customer and proactive evidence; no model self-score or omitted failures."""
import html
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/advisor-receipts-20261211'
def read(p):return json.loads(p.read_text('utf8'))


def main():
    receipt=read(OUT/'settlement.json');life=read(OUT/'1495-B-1.json')
    prior=sum(read(ROOT/f'private/{p}/settlement.json')['known_cost_cny'] for p in (
        'lifecycle-20261211/calibration','advisor-quality-20261211','advisor-history-20261211'))
    total=prior+receipt['known_cost_cny']
    outputs=[{'kind':'customer_turn' if 'input' in t else 'background',
        'input':t.get('input'),'output':t.get('output'), 'source_turn':t.get('source_turn'),
        'action':t.get('terminal_action'),'job_status':t['job_status'],
        'dates':t.get('trip',{}).get('dates'),
        'invitation_count':len(t.get('invitation_history',{}).get('recorded_contact_invitations',[]))} for t in life['dialogue']]
    data={'candidate':'communication-receipts-v7','deployed':False,'quality_gate':'not_passed',
        'tests':{'full_suite_passed':1108,'warnings':2},
        'model':'deepseek-flash','reasoning':'low','source_case':1495,
        'cost':{'this_batch_cny':receipt['known_cost_cny'],'dec11_calibration_cny':total,
            'first_50_remaining_cny':50-total,'unresolved':receipt['unresolved_request_count']},
        'developer_review':{
            'state':'Departure window and approximate anchor recorded with sources, no inferred return deadline in persisted state.',
            'invitations':'One committed invitation, later three customer turns and proactive turn did not repeat it. This one tape does not establish general effectiveness.',
            'failure':'Final answer still claims April20 was the customer return deadline. Earlier closest-departure claim April9 also omitted available reference April10. Proactive suggestion makes unsupported leave implications.',
            'scope':'5 real customer turns plus 1 autonomous background turn; new replies, not actual customer reactions. No English acceptance, no operator blind review.'},
        'dialogue':outputs}
    (ROOT/'docs/advisor-receipts-20261211.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    turns=''.join('<details><summary>'+html.escape(('客户第'+str(t['source_turn'])+'轮：'+t['input']) if t['kind']=='customer_turn' else '后台主动跟进')+'</summary><pre>'+html.escape(t['output'] or '')+'</pre></details>' for t in outputs)
    page=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>日期含义与邀联执行记录 · 候选验证</title>
<style>body{{font:16px/1.7 system-ui;max-width:1000px;margin:40px auto;padding:0 24px;background:#f5f7fa;color:#243145}}section{{background:white;padding:24px;margin:18px 0;border-radius:12px}}pre{{white-space:pre-wrap;font:inherit}}summary{{cursor:pointer;padding:12px}}table{{width:100%;border-collapse:collapse}}td,th{{padding:12px;border-bottom:1px solid #ddd;text-align:left}}</style>
<h1>日期含义与邀联执行记录：实现通过，效果未通过</h1><p>2026-12-11 · 独立候选 · 未部署、未发送真实消息</p>
<section><h2>为什么这样改</h2><p>模型此前缺少日期含义与实际邀请的明确记录。本候选让模型自行标明日期用途和精度，并把邀请与真实提交的演练回复原子保存；程序不判断客户措辞，不按关键词决定选线或邀联。</p>
<table><tr><th>部分</th><th>实现与边界</th></tr><tr><td>日期</td><td>出发／回程／假期／未说明；备选／范围／近似。约15日只保存一个锚点，不虚构14至17日。保存日期不会修改客户可用天数。</td></tr><tr><td>邀请</td><td>扩展通用present工具，模型可提交完整答复与邀请；同事务保存消息和记录，结束本轮，避免生成第二份重复回复。记录不代表客户同意或外部渠道送达。</td></tr><tr><td>执行保护</td><td>模式权限、已明确拒联、已留资、人工接管、新消息版本、幂等校验。没有“每轮必须邀请”或固定话术检查；普通回复仍走原路径。</td></tr><tr><td>后续上下文</td><td>单独读取已提交邀请；较旧普通文字可能未标记，因此不能据空记录断言从未邀请。记录内容限额加载，保留原消息引用。</td></tr><tr><td>版本</td><td>执行契约升级为communication-receipts-v7，新候选重新编译；未修改线上运行版本，不加入旧契约运行兼容。</td></tr></table></section>
<section><h2>实际效果</h2><p>#1495的5轮真实客户原话及1轮后台主动跟进完整保留如下。日期记录和邀请次数改善，但最终仍把客户的出发范围误述为回程期限；不能因此宣称完成修复。模型也曾自行说4月9日最近，后来查询才发现4月10日可作为参考。</p><p>当前结论：实际执行记录已补齐；输出依据使用仍未达标。继续检查输入重复、来源呈现和计算结果使用，不采用机械删句或追加个案禁令。缺失基础资料仍未启用旧数据静默补齐。</p>{turns}</section>
<section><h2>验证与费用</h2><p>完整程序回归1108项通过，两项Paramiko依赖弃用警告。真实模型为Flash低推理；本次开发复核不是业务验收。未进行本候选的中英文完整覆盖、浏览器和30分钟运行验收。</p><p>本批结算¥{receipt['known_cost_cny']:.4f}，12月11日首批校准累计¥{total:.4f}，首批50元剩余¥{50-total:.4f}。未知用量{receipt['unresolved_request_count']}，6元分配余款已归还，剩余150元未扩大。</p><p>上一阶段见<a href="advisor-continuation-20261211.html">回放修复与连续案例报告</a>。资料恢复、最终回答可靠性和保留集仍待完成。</p></section></html>'''
    (ROOT/'docs/advisor-receipts-20261211.html').write_text(page,'utf8')
    print(json.dumps(data['cost']))

if __name__=='__main__':main()
