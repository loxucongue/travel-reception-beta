"""Offline evidence index. Never runs an LLM or connects to a channel."""
from collections import Counter
from math import ceil, isfinite
from pathlib import Path
import json
from shutil import copyfile

from scripts.advisor_quality_cycle import read, hashed, require
from scripts.advisor_validation_ledger import CAPS, WORK, PROTECTED
from scripts.advisor_validation_review import reviews_for
from scripts.advisor_validation_phone import REPORT, NAMES, ROOT_OUT, mask
from scripts.advisor_validation import BASELINE

DIMENSIONS=('顾虑与推进','自然邀联','沉默跟进','标准报价')
SOAK_FIELDS=('seconds','first')
NEUTRAL='不可比'
OK=('可用','可润色')
TITLES={'baseline':'改造前','facts':'定点修订','repair':'原问题复核',
        'sales':'服务验证','full':'完整回归'}


def quantiles(values):
    # Nearest rank. Never insert a zero for an unavailable first answer.
    data=sorted(v for v in values if v is not None)
    require(all(isfinite(v) and v>=0 for v in data),'Bad timing data')
    return {'n':len(data),**{key:round(data[ceil(len(data)*p)-1],2) if data else None
                              for key,p in [('p50',.5),('p95',.95)]}}


def comparison(notes, allowed):
    require(set(notes)=={str(cid) for cid in allowed}, 'Missing or extra customer review')
    detail=[]
    for position,title in enumerate(DIMENSIONS):
        counts=Counter()
        for values in notes.values():
            require(len(values)==len(DIMENSIONS), 'Missing dimension')
            label,why=values[position]
            require(label in ('更好','相当','较差',NEUTRAL)
                    and isinstance(why,str) and why.strip(), 'Unexplained comparison')
            counts[label]+=1
        total=len(notes)-counts[NEUTRAL]
        verdict='样本不足' if total<3 else (
            '小样本接近' if (counts['更好']+counts['相当'])*5>=4*total else '未达到')
        detail.append({'name':title,'counts':dict(counts),'comparable':total,'conclusion':verdict})
    return detail


def soak_report(directory, digest, runtime):
    source=read(directory/'source.json')
    require(source=={'digest':digest,'runtime':runtime},'Wrong simulation input')
    path,=directory.glob('soak-*.json')
    sim=read(path)
    require(sim['paid_calls']==0 and sim['requested_seconds']>=1800
            and sim['elapsed_seconds']>=1800, 'Not a full local run')
    attempts=sim['results']
    statuses=Counter(q['status'] for q in attempts)
    states={(kind,s):n for kind,s,n in sim['final_jobs']}
    unresolved=sum(count for (kind,s),count in states.items() if s not in ('completed','cancelled','scheduled'))
    def queued(sample):
        return sum(count for kind,status,count in sample['jobs']
                   if status not in ('completed','cancelled','scheduled','running'))
    samples=sim['samples']
    require(samples and attempts,'Missing worker observations')
    return {'minutes':round(sim['elapsed_seconds']/60,2),'source':hashed(path),
            'jobs':sim['final_jobs'],'unresolved':unresolved,'counts':dict(statuses),
            'scheduled':sum(n for (k,s),n in states.items() if s=='scheduled'),
            'completed':states.get(('reception','completed'),0),
            'correct':not sim['error'] and unresolved==0 and statuses['completed']==len(attempts)
                and states.get(('reception','completed'))==len(attempts)
                and sim['successes']==sim['tool_calls'],
            'sample_count':len(samples),
            'rss_mib':quantiles([s['rss_bytes']/2**20 for s in samples]),
            'peak_mib':round(max(s['rss_bytes'] for s in samples)/2**20,1),
            'cpu_percent':quantiles([s['cpu_percent'] for s in samples]),
            'queue':[queued(s) for s in samples],
            'delay':{key:quantiles([v[key] for v in attempts]) for key in SOAK_FIELDS}}


def phase_cost(stage):
    s=read(WORK/stage/'settlement.json')
    used=s['cost_and_reservations_cny']
    require(0 <= s['known_cost_cny']<=used+1e-6 and used <= CAPS[stage]+1e-6,
            'Unsettled or overspent')
    return {'stage':TITLES[stage],'cap':CAPS[stage],'used':used,
            'known':s['known_cost_cny'], 'unknown':s['unresolved_request_count']}

def route_links(original, output):
    # Link to the exact route by opaque ID; the frozen original stays intact.
    page=original.read_text('utf8')
    start=';show(0,0);'
    require(page.count(start)==1, 'Check route viewer first')
    jump=""";function openRoute(){
 const dest=location.hash.slice(1);
 show(Math.max(0,list.findIndex(route=>route.id===dest)),0);
}
window.addEventListener('hashchange',openRoute);openRoute();"""
    output.write_text(page.replace(start,jump),encoding='utf8')


def trial_row(r):
    path=r['path']
    tape=read(path)
    shown=set()
    for pair in tape['dialogue']:
        for t in pair.get('tool_evidence',[]):
            v=t.get('result') or {}
            if (t.get('name')=='present' and v.get('kind')=='introduction'
                    and v.get('status')=='success' and v.get('complete') and v.get('items')):
                shown.add(v['product_id'])
    return dict(id=r['cid'],title=NAMES.get(r['cid'],mask(tape['case']['review_focus'])),
                real=r['historical'],version=r['key'].split('/')[0].upper(),
                actual=r['observed'],grade=r['grade'],summary=mask(r['summary']),
                important=r['critical'],turns=r['metrics'].get('guest',0),calls=r['metrics'].get('requests',0),
                tools=r['metrics'].get('tools',0),timers=r['metrics'].get('evaluated',0),
                invites=r['metrics'].get('invites',0),complete_introductions=sorted(shown))


def metrics(rows):
    valid=[r for r in rows if r['observed']]
    return dict(observed=len(valid),attempts=len(rows),critical=sum(r['critical'] for r in valid),
                usable=sum(r['grade'] in OK for r in valid),
                calls=sum(r['metrics'].get('requests',0) for r in valid),
                tools=sum(r['metrics'].get('tools',0) for r in valid),
                input_turns=sum(r['metrics'].get('guest',0) for r in valid),
                first=quantiles([s for r in valid for s in r['first']]),
                complete=quantiles([s for r in valid for s in r['finish']]))


def summarize(stages,review):
    require(stages==list(CAPS)[:len(stages)] and stages[-1]=='repair',
            'Deliver this interim review for restricted trials only')
    phases={s:reviews_for(s) for s in stages}
    rows=[r for group in phases.values() for r in group]
    final=rows[-1]
    digest,runtime=final['version'],final['runtime']
    require(review['digest']==digest and review['runtime']==runtime
            and review['notes_sha']==hashed(WORK/stages[-1]/'reviews.json'),
            'Comparison does not refer to the latest observations')
    binding=read(WORK/'repair-exchange-clearance.json')
    require(binding['candidate']['digest']==digest and binding['candidate']['runtime']==runtime,
            'Missing offline checks for current candidate')
    base=WORK/binding['junit']
    for name,sha in binding['evidence'].items():
        require(hashed(WORK/name)==sha,'Changed offline results')
    products=read(base.with_name('线路核验明细.json'))
    require(products['digest']==digest, 'Route version mismatch')
    latest=[r for r in rows if (r['version'],r['runtime'])==(digest,runtime)]
    actual=[r for r in latest if r['historical']]
    from beta.catalog_release import compile_catalog_release
    real=read(final['path'].parents[1]/'candidate.json')
    simdir=WORK/'simulated'/digest[:12]
    require(real['config']==read(simdir/'configuration.json')
            and real['catalog']==read(simdir/'catalog.json'), 'Simulation changed business inputs')
    local=compile_catalog_release({**real['config'],'provider':'deterministic-local'},real['catalog'],trial=True)
    require(read(next(simdir.glob('soak-*.json')))['candidate_digest']==local['digest'],
            'Check local simulation contract')
    matches=comparison(review['comparisons'],[r['cid'] for r in actual if r['observed']])
    require(len({r['cid'] for r in latest if r['observed']})==sum(r['observed'] for r in latest),
            'Review duplicate trials before reporting')
    shown=[trial_row(r) for r in latest]
    for item in shown:
        item['jump']=review.get('jump',{}).get(str(item['id']),1)
    ordered={cid:i for i,cid in enumerate(BASELINE)}
    shown.sort(key=lambda t:(ordered.get(t['id'],len(ordered)),t['id']))
    directory=[]
    for pid,line in products['routes'].items():
        price=line['prices']
        directory.append(dict(id=pid,title=line['name'],pictures=line['images'],texts=line['text'],
                    retail=price.get('calculated_fare',0),reference=price.get('conditional_reference',0),
                    shown=sorted({r['id'] for r in shown if pid in r['complete_introductions']})))

    rollup=Counter(r['grade'] for r in rows)
    costs=[phase_cost(s) for s in stages]
    scoped=read(base.with_name('bindings.json'))
    require(REPORT.exists() and final['runtime'][:10] in REPORT.read_text('utf8'),
            'Render the latest conversation report first')
    data=dict(digest=digest,runtime=runtime,history=metrics(actual),
              counters=metrics([r for r in latest if not r['historical']]),
              prior=dict(attempts=len(rows),interruptions=rollup['中断']),trials=shown,
              ledger=costs,protected=PROTECTED,scope=review['scope'],summary=review['summary'],
              comparisons=review['comparisons'],matches=matches,products=directory,proofs=binding['passed'],
              material=products['material'],price_negative=sum(products['price']['negative_tests'].values()),
              methods={k:scoped[k] for k in ('feedback','binding_count','examples_checked')},
              simulation=soak_report(WORK/'simulated'/digest[:12],digest,runtime),
              conversations=REPORT.name)
    route_links(base.with_name('线路图文预览.html'),ROOT_OUT/'线路图文预览.html')
    copyfile(base.with_name('线路核验明细.json'),ROOT_OUT/'线路核验明细.json')
    return data


def build(*, include_checks=False):
    manual=read(WORK/'comparison.json')
    data=summarize(['baseline','facts','repair'],manual)
    if include_checks:
        from scripts.advisor_offline_summary import overlay
        data['offline']=overlay(data['digest'])
    template=Path(__file__).with_suffix('.html').read_text('utf8')
    require(template.count('__BRIEF_DATA__')==1, 'Invalid index')
    summary=ROOT_OUT/'业务复核入口-20261217.html'
    summary.write_text(template.replace('__BRIEF_DATA__',
                       json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')),
                       encoding='utf8')
    manifest=ROOT_OUT/'报告校验.json'
    manifest.write_text(json.dumps(dict(candidate=data['digest'],runtime=data['runtime'],
        offline=({k:v for k,v in data['offline'].items() if k!='pages'} if include_checks else None),
        report_hashes={p.name:hashed(p) for p in [summary,REPORT,ROOT_OUT/'线路图文预览.html',
                                                ROOT_OUT/'线路核验明细.json']}),
        ensure_ascii=False,indent=2),encoding='utf8')
    print(data['history'],data['counters'],hashed(manifest))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--with-checked-tools',action='store_true')
    build(include_checks=parser.parse_args().with_checked_tools)
