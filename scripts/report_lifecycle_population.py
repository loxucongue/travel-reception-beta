"""Public aggregate report; original customer transcripts remain private."""
import html,json,sqlite3,statistics
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path('private/lifecycle-20261202')
OUT=Path('docs/lifecycle-20261202');OUT.mkdir(exist_ok=True)


def main():
    source=json.loads((ROOT/'replay-candidates-private.json').read_text(encoding='utf8'))
    corpus={c['id']:c for c in source['cases']}
    calibration_ids=['8cbc35e518a34d28ad01ff7d02318eef','92708c617dbd42b7acb20b43e57a686a']
    calibration_ids += [json.loads(p.read_text(encoding='utf8'))['job_id'] for p in ROOT.glob('run-*.json')]
    population_ids=[v['job_id'] for p in ROOT.glob('population-*.json')
                    if (v:=json.loads(p.read_text(encoding='utf8'))).get('job_id')]
    rows=[];started=set();completed=set();long_completed=set();replies=0;customer_steps=0;waiting=0;background=0;durations=[]
    versions=[]
    with sqlite3.connect('file:private/real-acceptance.db?mode=ro',uri=True) as db:
        budget=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
        for jid in dict.fromkeys(calibration_ids+population_ids):
            job=db.execute('select status,payload from jobs where id=?',(jid,)).fetchone()
            if not job:continue
            payload=json.loads(job[1]);release=json.loads(db.execute('select payload from records where id=?',(payload['release_id'],)).fetchone()[0])
            versions.append({'job_id':jid,'release_digest':release['digest'],'model_spec':release.get('model_spec'),
                'job_status':job[0],'critical_repeats':payload.get('critical_repeats')})
            cases=[json.loads(r[0]) for r in db.execute("select payload from records where kind='evaluation_case' and owner=?",(jid,))]
            final_sessions={c['session_id'] for c in cases}
            for payload, in db.execute("select payload from records where kind='evaluation_checkpoint' and owner=?",(jid,)):
                c=json.loads(payload)
                if c['session_id'] in final_sessions:continue
                session=json.loads(db.execute('select payload from records where id=?',(c['session_id'],)).fetchone()[0])
                caseid=session.get('case_id')
                if not caseid:continue
                cases.append({**c,'case_id':caseid,'model_assessment':None,'in_progress':True})
            for c in cases:
                cid=c['case_id'];original=corpus[cid];turns=[t for t in c['dialogue'] if 'input' in t]
                actual=sum(bool(t.get('output')) for t in turns)
                held=sum(t.get('terminal_action')=='awaiting_human' for t in turns)
                count=len(turns);expected=len(original['turns']);started.add(cid)
                if count==expected:
                    completed.add(cid)
                    if expected>=10:long_completed.add(cid)
                replies+=actual;customer_steps+=count;waiting+=held
                background+=sum('background_task' in t for t in c['dialogue'])
                durations += [t['metrics']['total_seconds'] for t in turns if t.get('metrics',{}).get('total_seconds')]
                verdict=c.get('model_assessment')
                rows.append({'job':jid,'group':'校准' if jid in calibration_ids else '总体回放',
                    'conversation':original['source_conversation_id'],'expected':expected,'recorded':count,
                    'answers':actual,'awaiting_human':held,'status':job[0] if c.get('in_progress') else 'finished',
                    'model_acceptable':verdict.get('acceptable') if verdict else None,
                    'critical_flag':verdict.get('critical_failure') if verdict else None,
                    'failure':c.get('failure'),'human_review':'未完成逐例复核'})
    authorization=json.loads(Path('private/lifecycle-budget.json').read_text(encoding='utf8'))
    start=authorization['task_stop_at_reserved_cny']-50
    summary={'generated_at':datetime.now(timezone.utc).isoformat(),
        'source_inventory':source['inventory'],'unique_started':len(started),
        'unique_full_customer_sequence_recorded':len(completed),'unstarted':len(corpus)-len(started),
        'long_customer_sequences_recorded':len(long_completed),
        'all_run_customer_steps_including_retests':customer_steps,'generated_replies':replies,
        'awaiting_human_steps':waiting,'background_steps':background,
        'task_spend_and_reservations_cny':round(budget['reserved_cny']-start,4),
        'task_remaining_cny':round(authorization['task_stop_at_reserved_cny']-budget['reserved_cny'],4),
        'median_reply_seconds':round(statistics.median(durations),2) if durations else None,
        'p95_reply_seconds':round(sorted(durations)[min(len(durations)-1,int(len(durations)*.95))],2) if durations else None,
        'full_population_tested':len(started)==len(corpus) and len(completed)==len(corpus),
        'effect_acceptance':'not_passed','deployed':False,'versions':versions,'rows':rows}
    (OUT/'status.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
    body=''.join('<tr>'+''.join('<td>'+html.escape(str(r[k]))+'</td>' for k in
        ('group','conversation','recorded','expected','answers','awaiting_human','model_acceptable','failure'))+'</tr>' for r in rows)
    page='''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>真实客户生命周期回放进度</title><style>body{max-width:1150px;margin:32px auto;padding:0 16px;font:16px/1.7 system-ui}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:8px}pre{white-space:pre-wrap}</style><h1>2.0真实客户生命周期回放</h1><p>这是过程证据，不是发布通过报告。自动评分有误判，不能等同业务认可。原始客户对话保存在受限本地资料中，本文只列统计和会话编号。</p><h2>统计</h2><pre>'''+html.escape(json.dumps({k:v for k,v in summary.items() if k!='rows'},ensure_ascii=False,indent=2))+'''</pre><h2>逐会话进度</h2><p>“已记录”包括等待人工的客户消息；“AI答复”另计。整条客户消息序列已记录，不代表整个客户生命周期已被自动接待完成。重复测同一客户不增加独立覆盖人数。原会话手动操作、附件内容和渠道送达尚未重放。</p><table><tr><th>批次</th><th>会话</th><th>已记录</th><th>原回合数</th><th>AI答复</th><th>等人工</th><th>自动评分可接受</th><th>运行缺口</th></tr>'''+body+'''</table><h2>已定位并修改</h2><ul><li>销售邀联与演练执行边界分开，允许演练联系邀请但不声称真实发送。</li><li>日期工具同时给出相差天数和含首尾天数。</li><li>未定日期可返回有条件的对客参考价格，不生成客户选定日期，不使用过期/内部/未知儿童价格。</li><li>工具证据去重压缩，原始结果完整保存。</li><li>按真实消息时间运行模型创建的跟进与后台摘要，任务存储统一UTC。</li><li>交顾问后的消息记录为等待人工，不能强行抢回AI，也不当作技术故障。</li></ul><h2>仍须解决与验证</h2><p>早期校准存在过度展开、无依据车程和服务承诺、含糊指代误记、介绍包未完整交付。评审模型也漏看过已有工具依据，必须对照实际记录复核。当前9条线路为工程测试候选，部分素材与业务条件仍未完成验证；不能据此发布正式接待。全量覆盖须在50元上限内推进，不足部分明确保留。</p>'''
    review=json.loads((OUT/'review.json').read_text(encoding='utf8'))
    page += '<h2>开发复核与分层修正</h2><p>以下是开发方对证据的复核，不代表业务签收。不同版本结果不合并成验收通过率。</p><table><tr><th>层面</th><th>观察</th><th>处理</th><th>验证状态</th></tr>'
    page += ''.join('<tr>'+''.join('<td>'+html.escape(item[key])+'</td>' for key in ('layer','evidence','action','verification'))+'</tr>' for item in review['findings'])+'</table>'
    (OUT/'index.html').write_text(page,encoding='utf8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ('rows','source_inventory','versions')},ensure_ascii=False))


if __name__=='__main__':main()
