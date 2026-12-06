"""Read-only incremental cost and independent review; never grants model credit."""
import json
import sqlite3
from pathlib import Path
from datetime import datetime, timezone, timedelta
from html import escape
import subprocess

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs/flash-hardening-20261206'


def report():
    receipt=json.loads((ROOT/'private/lifecycle-budget-20261206-batch2.json').read_text(encoding='utf8'))
    with sqlite3.connect((ROOT/'private/real-acceptance.db').as_uri()+'?mode=ro',uri=True) as db:
        ledger=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
        reviews=json.loads((OUT/'batch2-independent-review.json').read_text(encoding='utf8'))
        for experiment in reviews['experiments']:
            row=db.execute('select status,result,error from jobs where id=?',(experiment['job_id'],)).fetchone()
            experiment['job_status']=row[0]
            experiment['case_results']=[]
            for id,raw in db.execute("select id,payload from records where kind='evaluation_case' and owner=? order by created_at,id",(experiment['job_id'],)):
                case=json.loads(raw)
                metrics=[t.get('metrics',{}) for t in case['dialogue']]
                experiment['case_results'].append({'result_id':id,'case_id':case['case_id'],
                    'expected_turns':case['customer_turns_expected'],'recorded_turns':case['customer_turns_recorded'],
                    'execution_failure':case['failure'],
                    'automatic_assessment':case['model_assessment'],
                    'total_seconds':[m.get('total_seconds') for m in metrics],
                    'first_effective_seconds':[m.get('first_effective_seconds') for m in metrics],
                    'tool_calls':[m.get('tool_calls') for m in metrics]})
    used=ledger['reserved_cny']-receipt['authorization']['spent_at_start']
    budget={'authorization_id':receipt['authorization']['id'],'incremental_limit_cny':50,
        'baseline_used_and_reserved_cny':receipt['authorization']['spent_at_start'],
        'incremental_used_and_reserved_cny':used,'incremental_remaining_cny':max(0,50-used),
        'cumulative_used_and_reserved_cny':ledger['reserved_cny'],
        'ceiling_cny':receipt['task_stop_at_reserved_cny'],
        'note':'Read-only ledger delta; includes outstanding reservations. Historical costs and reservations retained. No new authorization registered.'}
    reviews['checked_at']=datetime.now(timezone(timedelta(hours=8))).isoformat()
    reviews['local_commit']=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    reviews['budget']=budget
    (OUT/'batch2-progress.json').write_text(json.dumps(reviews,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    (OUT/'batch2-budget.json').write_text(json.dumps(budget,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    parts=[]
    for experiment in reviews['experiments']:
        review=experiment['review']
        cases=experiment['case_results']
        turns=sum(c['recorded_turns'] for c in cases)
        findings=''.join('<li>'+escape(s)+'</li>' for s in review.get('findings',[]))
        rows=''.join('<tr><td>'+escape(c['case_id'])+'</td><td>'+str(c['recorded_turns'])+'/'+str(c['expected_turns'])+
            '</td><td>'+escape(str((c['automatic_assessment'] or {}).get('acceptable','未完成')))+
            '</td><td>'+escape(str(c['execution_failure'] or '无'))+'</td></tr>' for c in cases)
        parts.append(f'<section><h2>{escape(experiment["hypothesis"])}</h2><p>任务 {escape(experiment["job_id"])} · {escape(experiment["job_status"])} · 已记录 {len(cases)} 个场景、{turns} 轮。</p><ul>{findings}</ul><details><summary>执行记录与自动评分（不代表验收通过）</summary><table><tr><th>场景</th><th>记录／预期轮数</th><th>自动可接受</th><th>执行错误</th></tr>{rows}</table></details></section>')
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,"><title>Flash 第二批修复与验收记录</title><style>body{font:16px/1.7 system-ui,sans-serif;color:#193342;background:#f2f5f6;max-width:1100px;margin:32px auto;padding:0 20px}section,header{background:white;border:1px solid #ccd9df;border-radius:12px;padding:20px;margin:18px 0}h1{font-size:26px}h2{font-size:19px}table{border-collapse:collapse;width:100%;overflow-wrap:anywhere}th,td{padding:8px;border:1px solid #ddd;text-align:left}a{color:#086887}.status{border-left:5px solid #bb780e;padding:12px;background:#fff7e7}li{margin:8px 0}code{overflow-wrap:anywhere}</style><header><h1>Flash 第二批修复与验收记录</h1>'''
    page+=f'<p>核对时间：{escape(reviews["checked_at"])}；本地提交：<code>{escape(reviews["local_commit"])}</code></p>'
    page+=f'<p class="status">回复质量门槛：{"通过" if reviews["release_gate_passed"] else "未通过"}；人工验收版本：{"已准备" if reviews["manual_test_ready"] else "尚未准备完成"}；本批部署：{"已部署" if reviews["deployed"] else "未部署"}。三项分别记录，程序测试不代替回复效果。</p>'
    page+=f'<p>本次新增上限 ¥50；累计已计费及预留 ¥{used:.4f}，本批余额 ¥{max(0,50-used):.4f}。保留旧账本及未知用量预留。</p><p><a href="batch2-progress.json">逐案数据与自动评分</a> · <a href="local-browser-verification.json">本地页面核验</a> · <a href="../flash-hardening-20261205/current-operation.html">当前默认架构、工具与提示词</a></p></header>'
    page+='''<section><h2>距离人工测试还差什么</h2><p>目标是能连续完成咨询、图文交付和自然邀联的版本。当前已完成下列程序与资料工作，但固定完整对话门槛尚未通过。没有把已知失败候选部署给业务验收，也没有要求业务重新整理全部资料。</p>
<table><tr><th>板块</th><th>本批实际结果</th><th>验收边界</th></tr>
<tr><td>方法与上下文</td><td>报价展示不再误激活整套介绍；日期计算不误激活规划。产品范围方法从冻结规则进入当前模型上下文。</td><td>模型仍解释适用条件；程序不以客户关键词决定选线。</td></tr>
<tr><td>资料与计算</td><td>九条线路补入有来源的简短检索摘要；人数范围保留；优惠计算集中到核对后的价表。</td><td>开发试验取舍，不代表生产业务批准。住宿结构化另作候选对照，不自动采用。</td></tr>
<tr><td>原图内容提取</td><td>目视核对桃花9/11日、林芝8日和阿里15日共4张原海报，补录38晚住宿到候选资料，保留图片哈希和DAY位置。</td><td>桃花18晚已经模型复测，其余20晚仅免费结构校验。此前“原资料未提供逐晚酒店”的说法不准确；文件及引用校验不能代替图片内容提取验收。阿里第9晚酒店名称未确认，保留缺项。</td></tr>
<tr><td>完整接待</td><td>真实原始序列已验证能完成林芝、桃花11日、9日等有序介绍，人数更正和条件报价能接续。</td><td>仍有重复索取人数/日期、重复邀联和最终答复条件失真，不能称整体成熟。</td></tr>
<tr><td>页面与标注</td><td>本地登录、33项介绍、20张图片及标注快照验证；手机页面无横向溢出。</td><td>使用合成提供方；不是实际Flash流式性能或测试服务器验收。</td></tr>
<tr><td>效果与交付</td><td>失败与评分误报保留，按完整对话、实际展示和资料独立复核。</td><td>固定53场景/103次、学习前后效果、实际Flash并发观察及新候选发布未完成。</td></tr></table>
<p><a href="manual-test-guide.html">人工验收指南（待版本就绪）</a>列出连续试聊、改口、比较、拒联和标注的方法。并非要求逐字匹配参考答案。原始1640条会话的全量覆盖仍单独保留，不能用本批重复诊断次数替代。</p></section>'''
    page+=''.join(parts)+'</html>'
    (OUT/'batch2-report.html').write_text(page,encoding='utf8')
    print(json.dumps({'experiments':len(reviews['experiments']),'budget':budget,'release_gate_passed':reviews['release_gate_passed']},ensure_ascii=False))


if __name__=='__main__':report()
