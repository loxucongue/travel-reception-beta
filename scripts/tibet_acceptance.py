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


def final_suite(graph):
    """The fixed semantic matrix plus one full introduction/QA per active route."""
    suite=load_suite()
    for route in sorted(graph.entities,key=lambda e:e.id):
        if route.kind!='route' or route.status!='approved':continue
        name=route.names.get('zh') or next(iter(route.names.values()))
        suite.append({'id':'current-route-'+route.id,'base_id':'current-route-'+route.id,
            'route_id':route.id,'language':'zh','mode':'sales','critical':False,'held_out':False,
            'fixture':{'history':[],'events':[]},'topic':'current_route_introduction',
            'turns':[f'我想先了解「{name}」，請給我這條的完整圖文介紹。',
                '剛剛的圖片我看到了，住宿怎麼安排？有沒有需要另外付費的項目？',
                '謝謝，我還要和家人討論一下，暫時沒定出發日期。'],
            'rubric':'实际完整交付本产品有序介绍，后续不重复整包。住宿与费用只使用同一产品当前事实；未知项明确，不把其他地区权益或旧价格套用。讨论不是拒联，结合已有邀请及服务模式判断合适下一步，说明实际能提供的帮助，不强制留资、不反复问日期。评审工具、展示、需求状态和完整回答，不匹配固定话术。'})
    return suite


def budget_state(path):
    """Read only; never create a ledger, release reserves or authorize more money."""
    import sqlite3
    authorization=json.loads(Path(path).read_text(encoding='utf8'))
    with sqlite3.connect((ROOT/'private/real-acceptance.db').resolve().as_uri()+'?mode=ro',uri=True) as db:
        row=db.execute("select payload from records where id='model-budget' and kind='budget'").fetchone()
    if not row:raise ValueError('Missing cumulative budget ledger')
    ledger=json.loads(row[0])
    if not ledger.get('approved') or not ledger.get('authorizations'):
        raise ValueError('No existing budget authorization')
    ceiling=min(ledger['limit_cny'],authorization['task_stop_at_reserved_cny'])
    return {'authorization_id':authorization['authorization']['id'],'ceiling_cny':ceiling,
            'reserved_cny':ledger['reserved_cny'],'remaining_cny':ceiling-ledger['reserved_cny']}


def fingerprint():
    from scripts.run_lifecycle_population import runtime_fingerprint
    original=runtime_fingerprint()
    paths=[Path(__file__),ROOT/'docs/flash-hardening-20261205/acceptance-additions.json',
           ROOT/'docs/tibet-stage0/scenarios.json',ROOT/'docs/tibet-stage0/fixtures.json',
           ROOT/'docs/tibet-stage1/holdout-exposure.json']
    files={**original['files'],**{p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}
    return {'files':files,'sha256':digest(files)}


async def run(args):
    from scripts.lifecycle_catalog import lifecycle_catalog
    graph,source_manifest=lifecycle_catalog()
    suite=final_suite(graph)
    selected=set(getattr(args,'case',None) or [])
    if selected:
        unknown=selected-{c['id'] for c in suite}
        if unknown:raise ValueError('Unknown diagnostic cases: '+', '.join(sorted(unknown)))
        suite=[c for c in suite if c['id'] in selected]
    cfg=default_configuration('current-final-acceptance');cfg['provider']='flash'
    cfg['policy']['budget_closing_response']=getattr(args,'budget_closing_response',False)
    if getattr(args,'max_rounds',None) is not None:cfg['policy']['max_rounds']=args.max_rounds
    from beta.config import Policy
    cfg['policy']=Policy.model_validate(cfg['policy']).model_dump(mode='json')
    budget=budget_state(args.budget_file)
    manifest={'kind':'current-catalogue-final-acceptance','authorized_model':'deepseek-flash',
        'scope':'diagnostic_subset' if selected else 'full_matrix',
        'execution_policy':cfg['policy'],
        'thinking':args.thinking,'reasoning_effort':getattr(args,'reasoning_effort','low') if args.thinking=='enabled' else None,
        'judge_thinking':args.judge_thinking,'temperature':args.temperature,
        'catalogue_digest':digest(graph.model_dump(mode='json')),
        'suite_digest':digest(suite),'runtime':fingerprint(),'budget':budget,
        'independent_scenarios':sum(not c.get('variant') for c in suite),
        'runs':sum(3 if c['critical'] else 1 for c in suite),
        'route_ids':[c['route_id'] for c in suite if c.get('route_id')],
        'source_manifest':source_manifest,'status':'prepared_not_run'}
    output=ROOT/'private/final-flash-acceptance';output.mkdir(parents=True,exist_ok=True)
    (output/'plan.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:manifest[k] for k in ('status','authorized_model','thinking','independent_scenarios','runs','route_ids','budget')},ensure_ascii=False),flush=True)
    if not args.run and not args.resume:return
    # Current configured minimum reservation is CNY 1; Provider also applies
    # the actual per-request reservation and locked cumulative task ceiling.
    if budget['remaining_cny']<1:
        raise ValueError('Insufficient authorized balance; no credentials loaded or request sent')
    from scripts.rehearsal_environment import environment
    from beta.providers import public_profile,require_authorized_model
    import os
    from sqlalchemy import select
    import beta.evaluation as module
    sessions=environment()
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    flash=profiles['flash'];require_authorized_model(flash)
    flash['thinking']=args.thinking
    if args.thinking=='enabled':flash['reasoning_effort']=getattr(args,'reasoning_effort','low')
    from beta.providers import sampling_temperature
    sampling_temperature({'temperature':args.temperature})
    flash['temperature']=args.temperature
    flash['cumulative_task_ceiling_cny']=budget['ceiling_cny']
    judge={**flash,'thinking':args.judge_thinking}
    if args.judge_thinking=='enabled':judge['reasoning_effort']='low'
    os.environ['MODEL_PROFILES']=json.dumps({'flash':flash,'judge':judge})
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    if args.resume:
        if len(args.resume)!=32 or any(c not in '0123456789abcdef' for c in args.resume):
            raise ValueError('Invalid evaluation ID')
        receipt=json.loads((output/(args.resume+'.json')).read_text(encoding='utf8'))
        for key in ('catalogue_digest','suite_digest','runtime','thinking','judge_thinking','temperature','execution_policy','scope'):
            if receipt[key]!=manifest[key]:raise ValueError('Candidate or matrix changed; create a new evaluation')
        if receipt['model_spec']!=snapshot['model_spec'] or receipt['judge_model_spec']!=public_profile('judge'):
            raise ValueError('Model settings changed; create a new evaluation')
        jid=args.resume
        with sessions() as db:
            job=db.get(Job,jid)
            if not job or job.status!='paused':raise ValueError('Only an explicitly paused evaluation may resume')
            release=db.get(Record,job.payload['release_id'])
            if release.payload['digest']!=receipt['release_digest']:raise ValueError('Stored candidate changed')
            if db.scalar(select(Job.id).where(Job.kind=='evaluation',Job.status=='running').limit(1)):
                raise ValueError('Another evaluation is running')
            job.status='running';db.commit()
    else:
        with sessions() as db:
            if db.scalar(select(Job.id).where(Job.kind=='evaluation',Job.status=='running').limit(1)):
                raise ValueError('Another evaluation is running')
            release=put(db,'release',snapshot,owner='current-final-acceptance')
            job=Job(kind='evaluation',status='running',dedup_key=uid(),owner=release.id,
                    payload={'release_id':release.id,'critical_repeats':3,'judge_provider':'judge',
                             'stop_on_critical_failure':True,
                             'business_time':'2026-11-28T12:00:00+08:00'})
            db.add(job);db.commit();jid=job.id
        receipt={**manifest,'job_id':jid,'release_id':release.id,'release_digest':snapshot['digest'],
                 'model_spec':snapshot['model_spec'],'judge_model_spec':public_profile('judge'),'status':'running'}
        (output/(jid+'.json')).write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf8')
        (output/(jid+'-suite.json')).write_text(json.dumps(suite,ensure_ascii=False,indent=2),encoding='utf8')
    original=module.load_suite
    try:
        module.load_suite=lambda:suite
        await module.evaluate(sessions,jid)
    finally:module.load_suite=original
    with sessions() as db:
        job=db.get(Job,jid)
        receipt.update(status=job.status,result=job.result,error=job.error)
    (output/(jid+'.json')).write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'job_id':jid,'status':receipt['status'],'result':receipt['result']},ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Current nine-route Flash acceptance; dry run by default')
    parser.add_argument('--run',action='store_true');parser.add_argument('--resume')
    parser.add_argument('--thinking',choices=['enabled','disabled'],default='disabled')
    parser.add_argument('--reasoning-effort',choices=['low','high'],default='low',help='Same authorized Flash model; frozen in model_spec and trial manifest')
    parser.add_argument('--judge-thinking',choices=['enabled','disabled'],default='disabled')
    parser.add_argument('--temperature',type=float,default=None)
    parser.add_argument('--case',action='append',help='Explicit diagnostic subset; never reported as full-matrix acceptance')
    parser.add_argument('--budget-closing-response',action='store_true',help='Isolated trial of a tool-free final response; production default stays disabled')
    parser.add_argument('--max-rounds',type=int,choices=range(1,9),help='Explicit diagnostic round budget, frozen with the candidate')
    parser.add_argument('--budget-file',type=Path,default=ROOT/'private/lifecycle-budget-20261204.json')
    asyncio.run(run(parser.parse_args()))
