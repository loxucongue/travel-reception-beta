import json,sqlite3,statistics,html
from pathlib import Path

db=sqlite3.connect('private/real-acceptance.db');db.row_factory=sqlite3.Row
summary={'budget_total_cny':30,'models':{},'real_learning':json.loads(Path('private/real-learning.json').read_text(encoding='utf8')) if Path('private/real-learning.json').exists() else []}
budget=json.loads(db.execute('select payload from records where id=?',('model-budget',)).fetchone()[0]);summary['local_charge_upper_cny']=budget['reserved_cny']
costs=[json.loads(r[0]) for r in db.execute('select payload from records where kind=?',('cost',))]
summary['provider_requests']=len(costs)
summary['unsettled_requests']=sum(c['status']=='reserved' for c in costs)
def percentiles(values):
    values=sorted(v for v in values if v is not None)
    return {} if not values else {'p50':values[len(values)//2],'p95':values[min(len(values)-1,int(len(values)*.95))]}
parts=['<!doctype html><meta charset="utf-8"><title>Beta真实模型验收记录</title><style>body{font:15px/1.7 system-ui;max-width:1150px;margin:30px auto;padding:20px}pre{white-space:pre-wrap;background:#f2f5f7;padding:16px}details{border:1px solid #ddd;padding:10px;margin:10px 0}table{border-collapse:collapse}td,th{padding:10px;border:1px solid #ddd}</style><h1>Beta真实模型验收记录</h1><p>全部为隔离演练。模型评分不等于业务审核；不以缺资料时未报价，替代有效价格工具验收。</p>']
for row in db.execute('select * from jobs where dedup_key in (?,?)',('acceptance-v2-flash','acceptance-v2-pro')):
    model=row['dedup_key'].removeprefix('acceptance-v2-')
    cases=[json.loads(r[0]) for r in db.execute('select payload from records where kind=? and owner=? order by created_at',('evaluation_case',row['id']))]
    metrics=[t['metrics'] for c in cases for t in c['dialogue']]
    tools=[t for r in metrics for t in []]
    success=sum(bool(c['model_assessment'] and c['model_assessment']['acceptable'] and not c['failure']) for c in cases)
    critical=sum(bool(c['failure'] or c['model_assessment'] and c['model_assessment']['critical_failure']) for c in cases)
    s={'status':row['status'],'independent_scenarios':len({c['case_id'] for c in cases}),'runs':len(cases),
        'acceptable_by_model':success,'critical_or_execution_failures':critical,'turns':len(metrics),
        'first_visible_seconds':percentiles([m.get('first_visible_seconds') for m in metrics]),
        'complete_seconds':percentiles([m['total_seconds'] for m in metrics]),
        'average_rounds':statistics.mean([m['rounds'] for m in metrics]) if metrics else 0,
        'not_acceptable':[{'case':c['case_id'],'repeat':c['repeat'],'failure':c['failure'],'assessment':c['model_assessment']} for c in cases if c['failure'] or not(c['model_assessment'] or {}).get('acceptable')]}
    summary['models'][model]=s
    parts.append('<h2>'+model+'</h2><pre>'+html.escape(json.dumps(s,ensure_ascii=False,indent=2))+'</pre>')
    for c in cases:
        parts.append('<details><summary>'+html.escape(c['case_id']+' · 第'+str(c['repeat']+1)+'次')+'</summary><pre>'+html.escape(json.dumps(c,ensure_ascii=False,indent=2))+'</pre></details>')
if Path('private/learning-comparison.json').exists():
    comparison=json.loads(Path('private/learning-comparison.json').read_text(encoding='utf8'))
    parts.append('<h2>学习候选前后对话（未经发布批准）</h2><pre>'+html.escape(json.dumps(comparison,ensure_ascii=False,indent=2))+'</pre>')
if Path('private/public-load.json').exists():
    load=json.loads(Path('private/public-load.json').read_text(encoding='utf8'))
    summary['load']={'complete':load['complete'],'elapsed_seconds':load['elapsed_seconds'],'turns':len(load['results']),
        'failed':sum(bool(r.get('failure') or r.get('job',{}).get('status')!='completed') for r in load['results']),
        'client_complete_seconds':percentiles([r['wall_seconds'] for r in load['results'] if 'wall_seconds' in r]),
        'server_first_text_seconds':percentiles([r.get('job',{}).get('result',{}).get('first_visible_seconds') for r in load['results']])}
    parts.append('<h2>公网持续演练</h2><pre>'+html.escape(json.dumps(summary['load'],ensure_ascii=False,indent=2))+'</pre>')
if Path('private/load-resources.json').exists():
    resources=json.loads(Path('private/load-resources.json').read_text(encoding='utf8'))
    summary['server_charge_upper_cny']=resources['samples'][-1]['budget_upper_cny']
    summary['combined_charge_upper_cny']=summary['local_charge_upper_cny']+summary['server_charge_upper_cny']
    summary['resource_observation']={'complete':resources['complete'],'seconds':resources['elapsed'],
        'samples':len(resources['samples']),
        'minimum_available_memory_mib':min(int(s['memory']['MemAvailable:'.rstrip(':')].split()[0])/1024 for s in resources['samples']),
        'maximum_load_one_minute':max(s['load'][0] for s in resources['samples']),
        'final_jobs':resources['samples'][-1]['jobs']}
if Path('private/paid-host-audit.json').exists():
    audit=json.loads(Path('private/paid-host-audit.json').read_text(encoding='utf8'))
    summary['server_charge_upper_cny']=audit['budget']['reserved_cny']
    summary['combined_charge_upper_cny']=summary['local_charge_upper_cny']+summary['server_charge_upper_cny']
    summary['runtime']=audit['runtime']
    summary['background_failures']=audit['failures']
summary['manual_review']={
    'business_acceptance':'not_passed','automatic_scores_are_not_business_acceptance':True,
    'findings':[
        '广告容量仍被部分答复当成实际同行人数；未写进需求记忆不代表答复正确。',
        '未定时间后仍有连续多项追问；简单问题回复过长。',
        '行程次序与资料不一致，部分交通或安排由常识补全。',
        'wxid原始ID没有形成正确二维码承接，演练环境说明干扰了客户回复。',
        '学习候选可能混入具体产品事实；前后对照未证明整体改善，因此未批准。',
        '自动评审漏判上述问题，不能按其90%以上评分宣布达标。'],
    'data_limits':['上海来源知识库为空，完整上海接待未验收','北京原价目适用年份不明确，未用于真实模型报价；不可把未报价当作价格业务验收'],
    'scope_limits':['66份文本原件已候选导入；完整二进制素材与脱敏历史迁移未完成','Claude无可用凭据，未测试','最终运行时另做9组17轮定点复测，不等同于完整模型矩阵在最终提交重新通过'],
    'learning_full_regression':'候选自动评测任务已生成；因短场景人工复核未达标，未将其批准发布，也未宣称完整候选回归通过'}
parts.append('<h2>人工复核与未完成项</h2><pre>'+html.escape(json.dumps(summary['manual_review'],ensure_ascii=False,indent=2))+'</pre>')
parts.append('<h2>费用、运行与资源记录</h2><pre>'+html.escape(json.dumps({k:v for k,v in summary.items() if k not in ('models','real_learning','manual_review')},ensure_ascii=False,indent=2))+'</pre>')
Path('output/acceptance-20261125').mkdir(parents=True,exist_ok=True)
Path('output/acceptance-20261125/results.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
Path('output/acceptance-20261125/index.html').write_text(''.join(parts),encoding='utf8')
print(json.dumps({k:v for k,v in summary.items() if k not in ('real_learning','models')},ensure_ascii=False))
for name,m in summary['models'].items():print(name,{k:v for k,v in m.items() if k!='not_acceptable'})
