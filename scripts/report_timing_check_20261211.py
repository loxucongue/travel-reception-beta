"""Publish observed dialogue and review boundaries; never model reasoning."""
import html
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def read(path):return json.loads(path.read_text(encoding='utf-8'))


def generate():
    names=['advisor-timing-check-20261211','advisor-invitation-projection-20261211']
    batches=[]
    for name in names:
        folder=ROOT/'private'/name
        if not (folder/'manifest.json').exists():continue
        manifest=read(folder/'manifest.json');cases=[]
        for p in sorted(folder.glob('*-B-*.json')):
            d=read(p)
            cases.append({'label':d['label'],'customer_tape_complete':d.get('customer_tape_complete',False),
                'planned_turns':len(d['case']['turns']),'completed_turns':sum('input' in t for t in d['dialogue']),
                'stopped_after_review':d.get('stopped_after_review'),
                'turns':[{'source_turn':t.get('source_turn'),'kind':'customer' if 'input' in t else 'background',
                    'input':t.get('input'),'output':t['output'],'job_status':t['job_status'],
                    'tools':[{'name':x['name'],'status':x.get('result',{}).get('status')} for x in t['tool_evidence']],
                    'timing_checks':[x for x in t['tool_evidence'] if x['name']=='check_timing']} for t in d['dialogue']]})
        batches.append({'name':name,'digest':manifest['digest'],'candidate':manifest['candidate'],
            'settlement':read(folder/'settlement.json') if (folder/'settlement.json').exists() else None,'cases':cases})
    diag=[];folder=ROOT/'private/advisor-timing-check-20261211/history-diagnostic'
    for p in sorted(folder.glob('*.json')):
        if p.name=='inputs.json' or 'request' in p.name:continue
        diag.append(read(p))
    report={'status':'candidate_not_released','program_checks':{
        'date_tool_and_previous_runtime_full_suite':'1176 passed; 2 existing Paramiko deprecation warnings',
        'subsequent_invitation_projection_and_related_tests':'48 passed; full suite not repeated for this projection'},
        'observations':[
            'The date-check tool passed deterministic tests but was not selected in the failed five-turn #1495 replay. No demonstrated response-quality gain can be attributed to it.',
            '#1495 turn 2 and turn 4 inferred a return-to-Taiwan date without flight evidence; turn 5 again treated the departure-window end as a return deadline.',
            '#1674 stopped after 3 of 14 customer turns: unverified train timing used to infer insufficient local days and an already stated local five-day request was questioned again. Eleven turns remain untested in this candidate.',
            'History diagnostic A kept old assistant messages; B removed them only from conversation messages. The system invitation record still duplicated an old full reply in both arms, so this experiment does not isolate all historical assistant influence.',
            'The subsequent projection retains invitation IDs, timestamps and execution status in system state; original reply text stays in conversation and audit records. No semantic parser, automatic reply rewrite or forced date-tool call was added.'
        ],'batches':batches,'history_diagnostic':diag,
        'limits':['Development cases, not held-out acceptance. Historical customer tapes are not reactions to new replies.',
                  'The first CNY50 calibration gate has not passed. The remaining CNY150 expansion is unallocated.',
                  'No production configuration, customer messages, default Beta release or inherited legacy-source approvals changed.']}
    review=ROOT/'private/advisor-invitation-projection-20261211/review.json'
    if review.exists():report['latest_review']=read(review)
    out=ROOT/'docs/advisor-timing-check-20261211'
    out.with_suffix('.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    esc=lambda s:html.escape(str(s))
    body=['<h1>日期条件与邀请记录：改造、回放和未通过项</h1>',
        '<p>状态：开发候选；未切换默认Beta、未部署。程序测试与接待效果分别报告。</p>',
        '<p><strong>结论：客户日期在记忆中是正确的，最终回复仍可能说错。</strong>两轮各五步的真实客户回放，都没有稳定保留“出发日期”的含义。新增日期核对工具未被模型调用；去掉系统上下文中重复的邀请回复后也未解决。因此，这两项工程改进不能被报告为日期问题已经修复。</p>',
        '<p>已补齐可追溯的日期比较能力，并让邀请执行凭据与旧回复中的事实判断分开。原始历史完整保留。下一步需要用具体假设继续区分业务资料、输入组织和模型决策的影响；不能只扩大样本、增加禁止句或反复重跑相同候选。</p>',
        '<h2>实现及判断</h2><ul>'+''.join('<li>'+esc(s)+'</li>' for s in report['observations'])+'</ul>',
        '<h2>程序验证</h2><pre>'+esc(json.dumps(report['program_checks'],ensure_ascii=False,indent=2))+'</pre>']
    if report.get('latest_review'):body.append('<h2>最后一轮复核</h2><pre>'+esc(json.dumps(report['latest_review'],ensure_ascii=False,indent=2))+'</pre>')
    for b in batches:
        body.append('<h2>'+esc(b['name'])+'</h2><p>'+esc(b['candidate'])+'</p><p>版本指纹：'+esc(b['digest'])+'</p>')
        if b['settlement']:body.append('<p>已结费用：¥'+esc(round(b['settlement']['known_cost_cny'],6))+'；未结请求：'+esc(b['settlement']['unresolved_request_count'])+'</p>')
        for case in b['cases']:
            body.append('<h3>'+esc(case['label'])+'：'+esc(case['completed_turns'])+'/'+esc(case['planned_turns'])+' 客户回合</h3>')
            if case['stopped_after_review']:body.append('<p>'+esc(case['stopped_after_review'])+'</p>')
            for t in case['turns']:
                body.append('<section><h4>'+('客户回合 '+esc(t['source_turn']) if t['kind']=='customer' else '后台定时评估')+'</h4>')
                if t['input'] is not None:body.append('<blockquote>'+esc(t['input'])+'</blockquote>')
                body.append('<div class="reply">'+esc(t['output'] or '无客户回复输出')+'</div><p class="meta">工具：'+esc(', '.join(x['name']+' ('+str(x['status'])+')' for x in t['tools']))+'</p></section>')
    body.append('<h2>历史副本对照（定位实验，不是生命周期验收）</h2>')
    for d in diag:body.append('<section><h3>'+esc(d['arm'])+' / '+esc(d['repeat'])+'</h3><div class="reply">'+esc(d['output'])+'</div><pre>'+esc(json.dumps(d['tools'],ensure_ascii=False,indent=2))+'</pre></section>')
    body.append('<h2>边界</h2><ul>'+''.join('<li>'+esc(s)+'</li>' for s in report['limits'])+'</ul>')
    page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>日期条件改造与真实回放</title><style>body{max-width:1100px;margin:32px auto;padding:0 20px;font:16px/1.75 system-ui;color:#17263c;background:#f6f8fb}section{background:white;padding:20px;border:1px solid #d6e0eb;border-radius:10px;margin:16px 0}blockquote{margin:0 0 15px;padding:12px;background:#eaf1f9;white-space:pre-wrap}.reply,pre{white-space:pre-wrap;overflow-wrap:anywhere}pre{font-size:13px}.meta{font-size:13px;color:#46576c}h2{border-top:1px solid #b8c9d9;padding-top:24px}</style><main>'+''.join(body)+'</main></html>'
    out.with_suffix('.html').write_text(page,encoding='utf-8')
    print(out.with_suffix('.html'))


if __name__=='__main__':generate()
