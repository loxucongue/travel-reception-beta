"""Offline scope and receipt audit. No LLM judge or replays; actual prompts stay private."""
import hashlib
import json
from math import ceil
from pathlib import Path

from scripts.tibet_compare_20261216 import BASE, CASES, WORK, ROOT, branch, new_files, load, read_trial


def inspect(path, source, materials):
    tape, media = read_trial(path, materials)
    rendered = branch(tape, source, media, {}, ROOT/'data/blobs')
    rows = tape['dialogue']
    measured = [r['metrics'] for r in rows if r.get('input') and r.get('job_status')=='completed']
    times = {}
    for key in ('first_effective_seconds', 'total_seconds'):
        values = [r.get(key) for r in measured if isinstance(r.get(key),(float,int))]
        times[key]=values
    prompt = {'total':0,'method':0,'photo_options':0,'method_outside_active':0}
    traces = path.parent / 'requests' / tape['label']
    for f in sorted(traces.glob('*.json')):
        messages = load(f)['body']['messages']
        system = messages[0]['content']
        active = system.split('Active configured methods',1)[-1].split('Runtime context',1)[0]
        enabled = '"method_id": "tibet-sales-advisor"' in active
        prompt['total']+=1
        prompt['method']+=int(enabled)
        prompt['photo_options']+=int('"additional_pictures":' in system)
        prompt['method_outside_active']+=int(not enabled and any('# 西藏顾问' in str(m['content']) for m in messages if m['role'] in ('system','tool')))
    return {'tape':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'release':tape['digest'],'status':rendered['kind'],'inputs':rendered['count'],
            'evidence':rendered['stats'],'requests':prompt,'latency':times}


def summary(records):
    full=[v for v in records.values() if v['status']=='full']
    result={'cases':len(records),'full':len(full),'inputs':sum(v['inputs'] for v in full)}
    for name in ('intro','invite','images','follow','wait'):
        result[name]=sum(v['evidence'].get(name,0) for v in full)
    for key in ('first_effective_seconds', 'total_seconds'):
        times=sorted(v for record in full for v in record['latency'][key])
        result[key]={str(q):round(times[ceil(len(times)*q/100)-1],2) for q in (50,95)} if times else {}
        result[key]['n']=len(times)
    return result


def audit():
    revisions=['trial','revision','isolation']
    by_stage = {s:{} for s in ['previous',*revisions,'latest_by_case']}
    ids = {cid for _,cid,*_ in CASES}
    runs = {s:new_files(WORK/'flash'/s/'D',ids) for s in revisions}
    materials = {}
    for stage,cid,*_ in CASES:
        old=BASE/stage/f'trial/D/{cid}-B-1.json'
        source=load(old)['case']
        for s in revisions:
            path=runs[s].get(cid)
            if not path:
                continue
            by_stage[s][cid]=inspect(path,source,materials)
            by_stage['latest_by_case'][cid]=by_stage[s][cid]
        if cid in by_stage['latest_by_case']:
            by_stage['previous'][cid]=inspect(old,source,materials)
    totals={s:summary(v) for s,v in by_stage.items()}
    print(json.dumps(totals,ensure_ascii=False,indent=2))
    (WORK/'evidence.json').write_text(json.dumps({'totals':totals,'runs':by_stage},indent=2),encoding='utf8')


if __name__=='__main__':
    audit()
