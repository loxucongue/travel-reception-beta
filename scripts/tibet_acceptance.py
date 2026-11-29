"""Source-checked, test-only full Tibet rehearsal. Does not approve operator data."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from beta.catalog import Catalog
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.config import digest
from beta.db import Record,Job,put,uid
from beta.evaluation import evaluate,load_suite
from scripts.audit_tibet_evidence import verify


def rehearsal_catalog(*, experience_candidates=False):
    path=ROOT/'seed/tibet-v2/catalog.json'
    raw=json.loads(path.read_text(encoding='utf8'))
    conflicts=json.loads((ROOT/'docs/tibet-stage1/business-conflicts.json').read_text(encoding='utf8'))
    excluded={(i['product_id'],i['fact_id']) for i in conflicts['items'] if i['status']!='resolved'}
    price_review=json.loads((ROOT/'docs/tibet-stage1/embedded-price-review.json').read_text(encoding='utf8'))
    present={(e['id'],f['id']) for e in raw['entities'] for f in e['facts']}
    pending={(i['entity_id'],i['fact_id']):i for i in price_review['items'] if i['status']=='pending_semantic_review' and (i['entity_id'],i['fact_id']) in present}
    included=[]
    pending_visual=[]
    for entity in raw['entities']:
        if entity['status'] in ('conflict','retired'):continue
        if any(e.get('pointer','').startswith('image:') for e in entity['evidence']):
            entity['status']='imported'
            pending_visual.append(entity['id'])
            continue
        entity['status']='approved'  # isolated trial snapshot only
        for fact in entity['facts']:
            review=pending.get((entity['id'],fact['id']))
            if review:
                if fact['value']!=review['value'] or fact['evidence']!=review['evidence']:
                    raise ValueError('Stale embedded price review: '+fact['id'])
                fact['status']='imported'
                continue
            if (entity['id'],fact['id']) in excluded or fact['status'] in ('conflict','retired'):
                fact['status']='conflict' if fact['status']!='retired' else 'retired'
                continue
            if not fact['evidence'] or not all(verify(e,ROOT/'seed/legacy',fact['value'])['status']=='source_verified' for e in fact['evidence']):
                raise ValueError('Unverified excerpt: '+fact['id'])
            fact['status']='approved'
            included.append(fact['id'])
    # Neither engineering source checks nor a simulated reply approve a price or image.
    report={'business_approved':False,'trial_only':True,'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
        'fact_ids':included,'excluded_conflicts':[list(x) for x in sorted(excluded)],
        'pending_embedded_price_facts':[list(x) for x in sorted(pending)],
        'pending_visual_entities':pending_visual,
        'limitations':['Price eligibility, financial terms, materials and business approval remain pending',
                      'Source excerpt verification is not semantic or business approval',
                      'Global live knowledge overrides have not been reconciled']}
    graph = Catalog.model_validate(raw)
    if experience_candidates:
        from scripts.build_experience_candidates import build
        selections = json.loads((ROOT/'seed/tibet-v2/experience-selections.json').read_text(encoding='utf8'))['selections']
        routes = {e.id: e for e in graph.entities}
        for selection in selections:
            route = routes[selection['route_id']]
            eligible = {f.id for f in route.facts if f.status == 'approved'}
            if route.status != 'approved' or not set(selection['fact_ids']) <= eligible:
                raise ValueError('Experience references excluded rehearsal evidence')
        graph = build(graph, selections, ROOT/'seed/legacy')
        ids = {s['id'] for s in selections}
        for entity in graph.entities:
            if entity.id in ids:
                entity.status = 'approved'  # Isolated engineering snapshot only.
                for fact in entity.facts:
                    fact.status = 'approved'
        report['experience_trial'] = {'entity_ids': sorted(ids), 'business_approved': False,
                                     'editorial_labels_reviewed': False}
    return graph,report


async def run(args):
    graph,manifest=rehearsal_catalog()
    suite=load_suite()
    manifest.update(suite_digest=digest(suite),independent_scenarios=len([c for c in suite if not c.get('variant')]),
                    event_variants=sum(bool(c.get('variant')) for c in suite),
                    runs=sum(3 if c['critical'] else 1 for c in suite))
    out=ROOT/'docs/tibet-stage1/full-rehearsal-preflight.json'
    out.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in manifest.items() if k!='fact_ids'},ensure_ascii=True),flush=True)
    if not args.run and not args.judge_check:return
    if args.run and manifest['pending_embedded_price_facts']:
        raise ValueError('Embedded financial facts require migration review before the full paid run')
    # Reuse the existing cumulative ledger; no worker or channel integration starts.
    import sqlite3,os
    with sqlite3.connect('file:'+str(ROOT/'private/real-acceptance.db')+'?mode=ro',uri=True) as db:
        budget=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
    auth=next(a for a in budget['authorizations'] if a['id']=='catalog-v2-20261128-additional-30')
    if budget['reserved_cny']+1>auth['spent_at_start']+auth['additional_cny']:
        raise ValueError('This stage budget cannot reserve another request')
    from scripts.rehearsal_environment import environment
    sessions=environment()
    profiles=json.loads(os.environ['MODEL_PROFILES']);profiles['flash']['thinking']=args.thinking
    profiles['judge']={**profiles['flash'],'thinking':'disabled'}
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    if args.judge_check:
        from sqlalchemy import select
        from beta.evaluation import assess_case
        from beta.providers import Provider
        with sessions() as db:
            parent=db.get(Job,args.judge_check)
            release=db.get(Record,parent.payload['release_id'])
            rows=list(db.scalars(select(Record).where(Record.kind=='evaluation_case',Record.owner==parent.id)))
            copied=[r.payload for r in rows]
        verdicts=[]
        for row in copied:
            case=next(c for c in suite if c['id']==row['case_id'])
            verdict=await assess_case(Provider,'judge',case,row['fixture'],row['dialogue'],release.payload)
            verdicts.append({'case_id':row['case_id'],'verdict':verdict})
        target=ROOT/'docs/tibet-stage1/judge-check.json'
        target.write_text(json.dumps({'original_job_id':args.judge_check,'business_approved':False,'verdicts':verdicts},ensure_ascii=False,indent=2),encoding='utf8')
        print(json.dumps({'judge_check_completed':len(verdicts),'report':str(target)}),flush=True)
        return
    # Enforce the stage ceiling in the same locked ledger, preserving all prior costs.
    with sessions() as db:
        from sqlalchemy import select
        if db.scalar(select(Job.id).where(Job.kind=='evaluation',Job.status=='running').limit(1)):
            raise ValueError('Another evaluation is running; do not start competing paid batches')
        row=db.get(Record,'model-budget')
        row.payload={**row.payload,'limit_cny':min(row.payload['limit_cny'],auth['spent_at_start']+auth['additional_cny'])}
        cfg=default_configuration('tibet-engineering-rehearsal');cfg['provider']='flash'
        cfg['policy'].update(max_rounds=5,max_output_tokens=1600)
        snapshot=compile_catalog_release(cfg,graph,trial=True)
        snapshot['engineering_manifest']=manifest
        snapshot['digest']=digest({k:v for k,v in snapshot.items() if k!='digest'})
        release=put(db,'release',snapshot,owner='engineering-rehearsal')
        job=Job(kind='evaluation',status='running',dedup_key=uid(),owner=release.id,
                payload={'release_id':release.id,'critical_repeats':3,'judge_provider':'judge'})
        db.add(job);db.commit();jid=job.id
    (ROOT/'private/tibet-full-rehearsal.json').write_text(json.dumps({'job_id':jid,'release_id':release.id}),encoding='utf8')
    print(json.dumps({'job_id':jid,'release_id':release.id}),flush=True)
    await evaluate(sessions,jid)
    with sessions() as db:
        job=db.get(Job,jid)
        print(json.dumps({'status':job.status,'result':job.result,'error':job.error}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--run',action='store_true');parser.add_argument('--judge-check')
    parser.add_argument('--thinking',choices=['enabled','disabled'],default='enabled',
        help='Native provider mode, frozen into the release; does not alter cases or grading thresholds')
    asyncio.run(run(parser.parse_args()))
