"""Read-only evaluation status; optionally export raw evidence and reviewable HTML."""
import argparse
import html
import json
from pathlib import Path
import sqlite3

ROOT=Path(__file__).resolve().parents[1]


def read_status(job_id):
    with sqlite3.connect('file:'+str(ROOT/'private/real-acceptance.db')+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        job=dict(db.execute('select id,status,payload,result,error from jobs where id=?',(job_id,)).fetchone())
        for key in ('payload','result'):job[key]=json.loads(job[key])
        cases=[json.loads(r[0]) for r in db.execute("select payload from records where kind='evaluation_case' and owner=? order by created_at",(job_id,))]
        budget=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
        auth=next(a for a in budget['authorizations'] if a['id']=='catalog-v2-20261128-additional-30')
        release=json.loads(db.execute('select payload from records where id=?',(job['payload']['release_id'],)).fetchone()[0])
    summary={'job_id':job_id,'status':job['status'],'completed_runs':len(cases),
             'technical_failures':sum(bool(c['failure']) for c in cases),
             'model_acceptable':sum(bool(c['model_assessment'] and c['model_assessment']['acceptable']) for c in cases),
             'model_critical_failures':sum(bool(c['model_assessment'] and c['model_assessment']['critical_failure']) for c in cases),
             'stage_spent_or_reserved_cny':budget['reserved_cny']-auth['spent_at_start'],
             'stage_remaining_cny':budget['limit_cny']-budget['reserved_cny'],
             'stage_authorized_cny':budget['limit_cny']-auth['spent_at_start'],
             'latest_authorization_id':budget['authorizations'][-1]['id'],
             'business_approved':False,'last_case':cases[-1]['case_id'] if cases else None}
    return {'summary':summary,'job':job,'manifest':release['engineering_manifest'],
            'release_digest':release['digest'],'model_spec':release['model_spec'],'cases':cases}


def export(report):
    out=ROOT/'docs/tibet-stage1'
    stem='full-rehearsal-'+report['summary']['job_id']
    (out/(stem+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    def pre(value):return '<pre>'+html.escape(json.dumps(value,ensure_ascii=False,indent=2) if not isinstance(value,str) else value)+'</pre>'
    sections=[]
    for case in report['cases']:
        turns=''.join('<h3>'+html.escape(t.get('input','定时事件'))+'</h3>'+pre(t.get('output',''))+
                      '<details><summary>状态、工具及耗时</summary>'+pre(t)+'</details>' for t in case['dialogue'])
        sections.append('<details><summary>'+html.escape(case['case_id'])+' · 重复 '+str(case['repeat']+1)+'</summary>'+
                        pre({'technical_failure':case['failure'],'model_assessment':case['model_assessment']})+turns+'</details>')
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>西藏全场景演练记录</title>
<style>body{max-width:1100px;margin:32px auto;padding:20px;font:16px/1.7 system-ui}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f5f7;padding:14px}details{padding:12px;border:1px solid #ddd;margin:10px 0}summary{cursor:pointer}</style>
<h1>西藏全场景工程演练</h1><p>以下为实际运行快照。模型评分不是业务批准；资料、价格及素材限制见清单。未完成和失败不计为通过。</p>'''+pre(report['summary'])+'<details><summary>范围与限制</summary>'+pre(report['manifest'])+'</details>'+''.join(sections)+'</html>'
    target=out/(stem+'.html');target.write_text(page,encoding='utf8');return target


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--job');parser.add_argument('--export',action='store_true')
    args=parser.parse_args();job=args.job or json.loads((ROOT/'private/tibet-full-rehearsal.json').read_text())['job_id']
    report=read_status(job)
    if args.export:print(str(export(report)))
    print(json.dumps(report['summary'],ensure_ascii=True))
