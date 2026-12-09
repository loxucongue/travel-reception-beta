"""Generate a local, evidence-linked report without treating execution as acceptance."""
import hashlib
import html
import json
import sqlite3
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'private/quality-evidence-20261209'
START=330.84261087999994


def esc(value):
    return html.escape(str(value))


def main():
    runs=[];sections=[]
    for path in sorted(BASE.glob('candidate-*/*.json')):
        result=json.loads(path.read_text('utf8'))
        if not isinstance(result,dict) or 'dialogues' not in result:continue
        inherited=set(result.get('inherited_job_ids',[]))
        turns=[t for d in result['dialogues'] for t in d['turns'] if t['job_id'] not in inherited]
        run={'file':str(path.relative_to(ROOT)).replace('\\','/'),
             'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
             'sessions':len(result['dialogues']), 'turns':len(turns),
             'completed':result.get('completed',False), 'incomplete':result.get('incomplete'),
             'job_statuses':{status:sum(t['job_status']==status for t in turns) for status in {t['job_status'] for t in turns}},
             'case_ids':[d['case_id'] for d in result['dialogues']],
             'session_ids':[d['session_id'] for d in result['dialogues']],
             'turn_ids':[t['job_id'] for t in turns],
             'runtime_fingerprint':result['runtime_fingerprint']['sha256'],
             'model_spec':result['model_spec']}
        runs.append(run)
        body=[]
        for d in result['dialogues']:
            parts=[]
            for i,t in enumerate(d['turns'],1):
                state={key:value for key,value in t.get('trip',{}).items()
                    if isinstance(value,dict) and value.get('state') not in ('unknown',None)}
                trace={'tools':[{'record_id':e['record_id'],'name':e['name'],'arguments':e['arguments'],
                    'status':e.get('result',{}).get('status')} for e in t.get('tool_evidence',[])],
                    'recorded_needs':state,'communication':t.get('communication'),
                    'timing':{k:v for k,v in t.get('metrics',{}).items() if k not in ('usage','model_calls')}}
                parts.append(f'<h4>第{i}轮 · {esc(t["job_status"])}</h4><p class="customer">{esc(t["input"])}</p><pre>{esc(t["output"])}</pre>'
                    f'<details><summary>本轮工具、已记需求和耗时</summary><p>这是便于阅读的索引，完整工具事实、未知字段和费用用量在原始JSON中保留。</p><pre>{esc(json.dumps(trace,ensure_ascii=False,indent=2))}</pre></details>')
            body.append(f'<details><summary>{esc(d["case_id"])} · {len(d["turns"])}轮</summary>{"".join(parts)}</details>')
        sections.append(f'<section><h2>{esc(path.parent.name+" / "+path.name)}</h2><p>执行完成：{run["completed"]}；任务成功不代表质量通过。<a href="{esc(path.relative_to(BASE).as_posix())}">完整原始记录</a></p>{"".join(body)}</section>')
    with sqlite3.connect((ROOT/'private/real-acceptance.db').resolve().as_uri()+'?mode=ro',uri=True) as db:
        ledger=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
    auth=json.loads((ROOT/'private/quality-budget-20261208.json').read_text('utf8'))
    snapshot={'runs':runs,'sessions':len({id for r in runs for id in r['session_ids']}),'turns':len({id for r in runs for id in r['turn_ids']}),
        'unique_case_ids':len({id for r in runs for id in r['case_ids']}),
        'this_turn_spent_and_reserved_cny':ledger['reserved_cny']-START,
        'authorization_spent_and_reserved_cny':ledger['reserved_cny']-auth['authorization']['spent_at_start'],
        'authorization_remaining_cny':auth['task_stop_at_reserved_cny']-ledger['reserved_cny'],
        'cost_scope':'Conservative configured-rate settlement plus unknown/in-flight reserves, not provider invoice. Shared concurrent run deltas are not per-run cost.',
        'acceptance':'Separate source/state review required. No automatic pass rate. Do not deploy on completed=True.',
        'excluded':'Six single-generation context diagnostics are separate from dialogue counts; older-turn runs are excluded.'}
    (BASE/'run-summary.json').write_text(json.dumps(snapshot,ensure_ascii=False,indent=2),'utf8')
    style='body{font:16px/1.65 system-ui;max-width:1100px;margin:35px auto;padding:0 20px;color:#18232c}h1,h2{color:#164e63}section{margin:30px 0}details{border:1px solid #cad5df;padding:12px;margin:12px 0;border-radius:8px}summary{cursor:pointer;font-weight:650}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:15px/1.65 system-ui;background:#f4f7fa;padding:16px}.customer{background:#eaf2f8;padding:12px}'
    page=f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>12月9日回答质量逐轮证据</title><style>{style}</style><h1>回答质量：逐轮对话与来源记录</h1><p>测试基于真实业务资料，客户话术为冻结测试脚本，并非向真实客户发送。这里记录完整回复、工具及状态，不展示模型内部思考。执行成功与质量验收分开。</p><pre>{esc(json.dumps(snapshot,ensure_ascii=False,indent=2))}</pre>{"".join(sections)}</html>'
    (BASE/'dialogue-review.html').write_text(page,'utf8')
    print(json.dumps({k:v for k,v in snapshot.items() if k!='runs'},ensure_ascii=False))


if __name__=='__main__':main()
