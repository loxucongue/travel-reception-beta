"""Budget-capped population replay. Every customer sequence stays intact.

The manifest contains all text-eligible production conversations; a budget stop
does not turn the remaining population into passed or excluded cases.
"""
import argparse,asyncio,hashlib,json,os,sys
from pathlib import Path
from sqlalchemy import select
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.rehearsal_environment import environment
from scripts.lifecycle_catalog import lifecycle_catalog
from beta.catalog_release import default_configuration,compile_catalog_release
from beta.db import Job,Record,put,uid
import beta.evaluation as evaluation
from scripts.population_evidence import full_source_recordings

ROOT=Path('private/lifecycle-20261202')


def recorded_source_prefix(case,result):
    """Count exact source inputs, not equal-length diagnostic rewrites."""
    actual=[turn['input'] for turn in result.get('dialogue',[]) if 'input' in turn]
    matched=0
    for got,expected in zip(actual,case['turns']):
        if got!=expected:break
        matched+=1
    return matched


def recorded_all_source_inputs(case,result):
    actual=[turn['input'] for turn in result.get('dialogue',[]) if 'input' in turn]
    return bool(case['turns']) and actual==case['turns']


def runtime_fingerprint():
    paths=sorted(Path('beta').glob('*.py'))+[Path(__file__),Path('scripts/population_evidence.py'),
        Path('scripts/lifecycle_catalog.py'), Path('scripts/lifecycle_knowledge.py'),Path('scripts/lifecycle_schedule.py'),
        Path('scripts/development_catalog.py'), Path('scripts/rehearsal_environment.py'),Path('scripts/lifecycle_price_rules.py'),
        Path('scripts/lifecycle_activity_review.py'),Path('docs/flash-hardening-20261205/activity-review.json'),
        Path('scripts/lifecycle_reference_review.py'),Path('docs/flash-hardening-20261205/reference-price-review.json'),
        Path('scripts/lifecycle_prerequisite_review.py'),Path('docs/flash-hardening-20261205/price-prerequisite-review.json'),
        Path('scripts/lifecycle_itinerary_review.py'),Path('docs/flash-hardening-20261205/itinerary-review.json'),
        Path('docs/flash-hardening-20261205/contact-method-review.json'),
        Path('scripts/lifecycle_claim_review.py'),Path('docs/flash-hardening-20261205/claim-review.json'),
          Path('scripts/lifecycle_bundle_review.py'),Path('docs/flash-hardening-20261205/bundle-review.json'),
        Path('docs/lifecycle-20261204/knowledge-additions.json'),
        Path('docs/lifecycle-20261204/content-review.json')]
    files={str(p).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    return {'files':files,'sha256':hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()}


def population(source):
    buckets=[[],[],[]]
    for case in sorted(source['cases'],key=lambda c:c['id']):
        size=len(case['turns'])
        buckets[0 if size>=10 else 1 if size>=3 else 2].append(case)
    ordered=[]
    while any(buckets):
        for bucket in buckets:
            if bucket:ordered.append(bucket.pop(0))
    result=[]
    for c in ordered:
        result.append({'id':c['id'],'source_conversation_id':c['source_conversation_id'],
            'turns':c['turns'],'turn_times':c['turn_times'],
            'end_time':c['timeline'][-1]['timestamp'],'run_background':True,
            'mode':'sales','language':'from_customer','fixture':{},'critical':False,
            'held_out':c['source_conversation_id'] not in (1248,1270),
            'rubric':'Review the complete customer sequence and actual tool/state evidence. Ground facts in the applicable product, keep prices conditional when inputs are unsettled, and preserve needs/corrections without treating advertising as customer facts. In sales mode answer usefully, complete a configured introduction when appropriate, and offer continued advisor contact naturally; do not condition answers on sharing contacts or repeat after refusal. Respect customer language changes. Elapsed days and inclusive days are different. Questions seeking confirmation are not assertions. Distinguish unavailable data from lack of service. Only claims supported at that step are valid; later fixes do not erase earlier errors. This is a historical customer tape, not an adaptive customer: short answers or gift premises may depend on old replies. An honest clarification/correction is appropriate; do not penalize the new advisor for not knowing omitted old answers or attachments. Report those source limitations separately from actual hallucination.',
            'replay_scope':{'kind':'historical_customer_sequence_with_beta_background',
                'production_tasks_imported':False,'original_assistant_injected':False,
                'attachment_content_replayed':False,'human_control_events_replayed':False,
                'source_completeness':'local_event_store_only_remote_not_verified',
                'privacy':'source sender profiles omitted; emails/phones/wxid/URLs redacted; freeform names/IDs require further review before sharing reports',
                'source_turn_dependency_review':'pending; no adaptive customer or conversion claim'}})
    return result


async def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run',action='store_true')
    parser.add_argument('--resume');parser.add_argument('--limit',type=int,default=0)
    parser.add_argument('--skip-recorded',action='store_true',help='Exclude customer sequences already fully recorded in earlier population runs; never count them as passed.')
    parser.add_argument('--only',type=int,nargs='+',help='Source conversation IDs for explicitly exposed regression cases')
    parser.add_argument('--thinking',choices=['disabled','low','high'],default='disabled')
    parser.add_argument('--temperature',type=float,default=None)
    parser.add_argument('--judge-thinking',choices=['disabled','low'],default='disabled')
    parser.add_argument('--max-output-tokens',type=int)
    parser.add_argument('--turn-timeout',type=int)
    parser.add_argument('--budget-closing-response',action='store_true',help='Evaluate the existing bounded tool-free closing option; not a default-policy change')
    parser.add_argument('--provider',choices=['flash'],default='flash')
    parser.add_argument('--budget-file',default='private/lifecycle-budget-20261204.json')
    parser.add_argument('--critical-repeats',type=int,choices=[1,3],default=1)
    args=parser.parse_args()
    source=json.loads((ROOT/'replay-candidates-private.json').read_text(encoding='utf8'))
    suite=population(source)
    sessions=environment();profiles=json.loads(os.environ['MODEL_PROFILES'])
    ceiling=json.loads(Path(args.budget_file).read_text())['task_stop_at_reserved_cny']
    for p in profiles.values():p['cumulative_task_ceiling_cny']=ceiling
    profiles['judge']={**profiles['flash'],'thinking':'disabled'}
    if args.judge_thinking=='low':profiles['judge'].update(thinking='enabled',reasoning_effort='low')
    if args.temperature is not None:
        from beta.providers import sampling_temperature
        sampling_temperature({'temperature':args.temperature})
        profiles[args.provider]['temperature']=args.temperature
        profiles['judge']['temperature']=args.temperature
    profiles[args.provider]['thinking']='disabled' if args.thinking=='disabled' else 'enabled'
    if args.thinking!='disabled':profiles[args.provider]['reasoning_effort']=args.thinking
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    cfg=default_configuration('production-lifecycle-trial');cfg['provider']=args.provider
    from beta.config import Policy
    policy=dict(cfg['policy'])
    if args.max_output_tokens is not None:policy['max_output_tokens']=args.max_output_tokens
    if args.turn_timeout is not None:policy['timeout_seconds']=args.turn_timeout
    if args.budget_closing_response:policy['budget_closing_response']=True
    cfg['policy']=Policy.model_validate(policy).model_dump(mode='json')
    if args.only:
        suite=[case for case in suite if case['source_conversation_id'] in args.only]
        if {case['source_conversation_id'] for case in suite}!=set(args.only):raise ValueError('Unknown source conversation')
        for case in suite:case['held_out']=False
    if args.critical_repeats==3:
        if not args.only:raise ValueError('Select explicit regression cases before repeated paid runs')
        for case in suite:case['critical']=True
    excluded=[];excluded_evidence={};exposed=set()
    with sessions() as db:
        for session in db.scalars(select(Record).where(Record.kind=='session')):
            if session.payload.get('case_id'):exposed.add(session.payload['case_id'])
    for case in suite:
        if case['id'] in exposed:case['held_out']=False
    if args.skip_recorded:
        with sessions() as db:
            # Diagnostic and acceptance runners store the same immutable case
            # evidence. Receipt location is not a reliable coverage boundary.
            results=db.scalars(select(Record).where(Record.kind=='evaluation_case')
                .execution_options(yield_per=25))
            excluded_evidence=full_source_recordings(suite,((r.id,r.payload) for r in results))
            excluded=sorted(excluded_evidence)
        suite=[case for case in suite if case['id'] not in excluded]
    if args.limit:suite=suite[:args.limit]
    manifest={'population':source['inventory'],'selected_cases':len(suite),
              'selected_turns':sum(len(c['turns']) for c in suite),'task_ceiling':ceiling,
              'case_ids':[c['id'] for c in suite],'excluded_previously_recorded':sorted(set(excluded)),
              'excluded_recording_evidence':excluded_evidence,
              'recording_scope':'Exact full source inputs across all evaluation runners and versions; not quality acceptance on this candidate. Use without --skip-recorded for release regression.',
              'runtime':runtime_fingerprint(),'execution_policy':cfg['policy'],'provider':args.provider,'thinking':args.thinking,'judge_thinking':args.judge_thinking,'temperature':args.temperature,'critical_repeats':args.critical_repeats,'status':'prepared_not_run'}
    if not args.run and not args.resume:
        (ROOT/'population-plan.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
        print(json.dumps(manifest|{'case_ids':'see private manifest'}));return
    if args.resume:
        if len(args.resume)!=32 or any(c not in '0123456789abcdef' for c in args.resume):
            raise ValueError('Invalid evaluation ID')
        receipt=json.loads((ROOT/('population-'+args.resume+'.json')).read_text(encoding='utf8'))
        if receipt.get('runtime',{}).get('sha256')!=runtime_fingerprint()['sha256']:
            raise ValueError('Runtime changed; freeze a new evaluation instead of mixing versions')
        if any(receipt.get(key)!=manifest[key] for key in ('provider','thinking','judge_thinking','temperature','critical_repeats','execution_policy')):
            raise ValueError('Model or repeat settings changed; create a new evaluation')
        suite_path=(ROOT/receipt['suite_file']).resolve()
        if not suite_path.is_relative_to(ROOT.resolve()):raise ValueError('Invalid suite path')
        raw=suite_path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=receipt['suite_sha256']:
            raise ValueError('Frozen customer sequence changed; create a new evaluation')
        suite=json.loads(raw)
        jid=args.resume
        with sessions() as db:
            job=db.get(Job,jid)
            if not job or job.status!='paused':raise ValueError('Only an explicitly paused evaluation may resume')
            if db.scalar(select(Job.id).where(Job.kind=='evaluation',Job.status=='running').limit(1)):
                raise ValueError('Another evaluation is running')
            release=db.get(Record,job.payload['release_id'])
            from beta.providers import public_profile
            if (release.payload.get('model_spec')!=public_profile(args.provider) or
                    receipt.get('judge_model_spec')!=public_profile('judge')):
                raise ValueError('Model settings changed; create a new evaluation')
            if (release.payload['digest']!=receipt.get('release_digest') or
                    not job.payload.get('stop_on_critical_failure')):
                raise ValueError('Stored candidate or acceptance policy changed; create a new evaluation')
            job.status='running';db.commit()
    else:
        graph,decisions=lifecycle_catalog()
        snapshot=compile_catalog_release(cfg,graph.model_dump(mode='json'),trial=True)
        with sessions() as db:
            if db.scalar(select(Job.id).where(Job.kind=='evaluation',Job.status=='running').limit(1)):
                raise ValueError('Another evaluation is running')
            release=put(db,'release',snapshot,owner='real-lifecycle-population')
            job=Job(kind='evaluation',status='running',owner=release.id,dedup_key=uid(),
                    payload={'release_id':release.id,'critical_repeats':args.critical_repeats,'judge_provider':'judge',
                             'stop_on_critical_failure':True})
            db.add(job);db.commit();jid=job.id
        suite_file='suite-'+jid+'.json'
        (ROOT/suite_file).write_text(json.dumps(suite,ensure_ascii=False),encoding='utf8')
        receipt={**manifest,'job_id':jid,'release_id':release.id,'suite_file':suite_file,
                 'release_digest':snapshot['digest'],
                 'suite_sha256':hashlib.sha256((ROOT/suite_file).read_bytes()).hexdigest(),
                 'catalogue_decisions':decisions,'status':'running'}
        from beta.providers import public_profile
        receipt['judge_model_spec']=public_profile('judge')
        (ROOT/('population-'+jid+'.json')).write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'job_id':jid,'cases':len(suite),'customer_turns':sum(len(c['turns']) for c in suite)}),flush=True)
    original=evaluation.load_suite
    try:
        evaluation.load_suite=lambda:suite
        await evaluation.evaluate(sessions,jid)
    finally:evaluation.load_suite=original
    with sessions() as db:
        job=db.get(Job,jid)
        receipt.update(status=job.status,result=job.result,error=job.error)
    (ROOT/('population-'+jid+'.json')).write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'status':receipt['status'],'result':receipt['result'],'error':receipt['error']}),flush=True)


if __name__=='__main__':asyncio.run(main())
