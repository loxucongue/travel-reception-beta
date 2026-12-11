"""Reviewed offering-context trial; case grades are explicit, not word matching."""
import hashlib
import html
import json
from pathlib import Path
from scripts.report_advisor_breadth_20261211 import public_dialogue, BATCHES

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/advisor-offering-20261211'


def main():
    reviews=[
        ('1908-B-1.json','可用但可润色','选择中文导游小团；误触后没有声称已经报名；明确拒收后保存拒联且没有继续营销。首轮文字邀请未生成专用邀联记录，不能宣称跨场景执行记录已完整。'),
        ('1908-B-2.json','明显影响接待','选中了相应中文服务，但客人说误点之后仍直接继续询问年份、人数与房型，推进过度。明确拒收与随后致谢处理正确。问题是交流节奏，不是回复没有照抄参考句。'),
        ('1908-B-3.json','明显影响接待','仍选中了中文服务；误点后转成操作排查并继续追问出行需求。缺少报价表，却说有年份人数即可算出实际费用，超出了当前工具能力；没有实际报出错误价格。拒收后没有再次营销。'),
        ('35-B-1.json','可用但可润色','明确想自己包团时没有强推默认拼团；解释中文独立包团需确认、英文私人团的条件，并承接4～6位。表达偏长且反复讲团型，可润色；没有确定报价、预订或库存承诺。'),
    ]
    cases=[]; private=[]
    for filename,grade,reason in reviews:
        path=OUT/filename
        item=public_dialogue(path)
        if not item['complete_customer_tape']:raise ValueError('Incomplete tape: '+filename)
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        item.update(file=filename,grade=grade,review=reason,sha256=digest)
        cases.append(item);private.append({'file':filename,'grade':grade,'review':reason,'sha256':digest})
    (OUT/'manual-review.json').write_text(json.dumps({'reviewer':'开发逐例复核，非业务批准','cases':private},ensure_ascii=False,indent=2),'utf8')
    settlements=[json.loads((ROOT/f'private/{b}/settlement.json').read_text('utf8')) for b in (*BATCHES,'advisor-offering-20261211')]
    if any(s['unresolved_request_count'] for s in settlements):raise ValueError('Unknown cost')
    total=sum(s['known_cost_cny'] for s in settlements)
    data={'status':'candidate_not_accepted_or_deployed','cases':cases,
        'change':'只改现有销售模式的goal，说明默认服务产品与客户明确要求的优先关系。未增加地区工具、关键词判定、线路硬过滤或国籍推定。',
        'finding':'业务定位有帮助，但定位不是交流方法。3次默认产品读取一致；其中2次误点后的承接仍明显影响咨询。独立包团反例未被默认定位覆盖。',
        'evidence_limits':['同一客户3次重复不是3条独立客户样本；本批只有2条独立真实客户轨迹。',
            '沿用真实客户文字连续演练；原后续消息不是客人对新回答的实际反馈。',
            'raw catalogue里的import-audit事实经核查audience=internal，现有公开读取已过滤；没有把它误判成泄露并再写一套清洗。',
            '邀联专用回执仍有漏记；实际回答保留在历史中，不能把无回执当成从未邀请。'],
        'next':'调整现有咨询方法中对当前交流意愿、补充信息与能力缺项的承接，再用不同真实会话检验；不把本次失败做成关键词分支。',
        'runtime_validation':{'latest_runtime_commit':'d7b71cd','full_tests_passed':1110,'new_runtime_changes_in_this_batch':False},
        'cost':{'batch_cny':settlements[-1]['known_cost_cny'],'first_50_spent_cny':total,'first_50_remaining_cny':50-total,'unknown_requests':0,'expanded_150_allocated_cny':0}}
    target=ROOT/'docs/advisor-offering-20261211'
    target.with_suffix('.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    sections=''
    for c in cases:
        sections+=f'<section><h2>#{c["case"]} · {html.escape(c["file"])} · {c["grade"]}</h2><p>{html.escape(c["review"])}</p>'
        for t in c['turns']:
            sections+='<details><summary>'+html.escape(t['customer'] or '后台评估')+'</summary><pre>'+html.escape(t['reply'])+'</pre><p>累计专用邀联记录：'+str(t['invitation_receipts'])+'</p></details>'
        sections+='</section>'
    page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>顾问业务定位验证</title><style>body{font:16px/1.7 system-ui;max-width:1050px;margin:32px auto;padding:0 24px;color:#243145;background:#f5f7fa}section{background:white;padding:24px;margin:16px 0;border-radius:12px}pre{white-space:pre-wrap;font:inherit}summary{cursor:pointer;padding:10px}</style><h1>业务定位与接待节奏：分开验收</h1><p>2026-12-11 · 候选，未切换默认版本</p>'
    page+='<section><p>'+html.escape(data['change'])+'</p><p>'+html.escape(data['finding'])+'</p></section>'+sections
    page+='<section><h2>限制与下一步</h2><ul>'+''.join('<li>'+html.escape(s)+'</li>' for s in data['evidence_limits'])+'</ul><p>'+html.escape(data['next'])+'</p>'
    page+=f'<p>本批¥{data["cost"]["batch_cny"]:.4f}，首批累计¥{total:.4f}，剩余¥{50-total:.4f}。未知用量0；未扩大其余150元。</p><p>现有运行时代码1110项回归通过，本批未改运行时代码，未重新用测试数量充当业务通过率。</p><a href="advisor-breadth-20261211.html">上一批完整结果</a></section></html>'
    target.with_suffix('.html').write_text(page,'utf8')
    print(json.dumps(data['cost']))


if __name__=='__main__':main()
