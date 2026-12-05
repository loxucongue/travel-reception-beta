"""Freeze a reviewed method on the current runtime; no publishing or customer sends."""
import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from sqlalchemy import select
from beta.db import Job,Record,put,uid
from beta.config import digest
from beta.catalog_release import default_configuration,compile_catalog_release
from beta.learning import Improvement,compile_improvement
from scripts.lifecycle_catalog import lifecycle_catalog
from scripts.run_lifecycle_population import population,runtime_fingerprint
from scripts.tibet_acceptance import budget_state,final_suite
import beta.evaluation as evaluation


async def main(args):
    import sqlite3
    budget=budget_state(args.budget_file)
    with sqlite3.connect((ROOT/'private/real-acceptance.db').resolve().as_uri()+'?mode=ro',uri=True) as db:
        row=db.execute('select owner,payload from records where id=? and kind=?',(args.candidate,'candidate')).fetchone()
    if not row:raise ValueError('Existing reviewed candidate required')
    annotation_id,raw=row
    candidate=json.loads(raw)
    proposal=Improvement.model_validate(candidate['proposal'])
    if proposal.change_type!='skill' or proposal.replaces_methods!=['contact'] or proposal.route_ids:
        raise ValueError('This trial accepts only the reviewed sales contact replacement')
    graph,sources=lifecycle_catalog()
    source=json.loads((ROOT/'private/lifecycle-20261202/replay-candidates-private.json').read_text(encoding='utf8'))
    real=[c for c in population(source) if c['source_conversation_id']==1270]
    cases=final_suite(graph)
    wanted={'current-route-ali_15d','tibet-en-17','tibet-en-16','tibet-zh-17'}
    # Discover the actual Ali identifier from the current catalogue, not a stale test alias.
    ali=[c for c in cases if c.get('route_id') and 'ali' in c['route_id'] and '15' in c['route_id']]
    if len(ali)!=1 or len(real)!=1:raise ValueError('Required complete source and product case missing')
    suite=real+ali+[c for c in cases if c['id'] in wanted and not c.get('route_id')]
    manifest={'scope':'targeted complete-dialogue learning trial; not full acceptance',
        'single_source_contact':args.single_source_contact,
        'candidate_id':args.candidate,'candidate_digest':digest(candidate),'source_annotation':annotation_id,
        'catalogue_digest':digest(graph.model_dump(mode='json')),'suite_digest':digest(suite),
        'runtime':runtime_fingerprint(),'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'budget_before':budget,'cases':[{'id':c['id'],'mode':c['mode'],'turns':len(c['turns']),
            'actual_source':c.get('source_conversation_id')} for c in suite],
        'source_manifest':sources,'published':False,'business_approved':False}
    print(json.dumps({k:manifest[k] for k in ('scope','budget_before','cases')},ensure_ascii=False),flush=True)
    if not args.run:return
    if budget['remaining_cny']<1:raise ValueError('Insufficient authorized reservation')
    from scripts.rehearsal_environment import environment
    sessions=environment()
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    profiles['flash'].update(thinking='disabled',temperature=.2,cumulative_task_ceiling_cny=budget['ceiling_cny'])
    profiles['judge']={**profiles['flash']}
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    cfg=default_configuration('current-contact-lifecycle-trial');cfg['provider']='flash'
    if args.single_source_contact:
        # Remove duplicate method text from identity/goal. The reviewed contact
        # method remains the sole timing instruction; permissions stay intact.
        cfg['identity']=cfg['identity'].replace(
            'In sales mode, earn permission for continued advisor contact through concrete value; in platform mode, help them here. ', '')
        cfg['modes']['sales']['goal']='Help the guest make an informed travel decision and earn permission for continued advisor contact. The active contact method governs how to pursue that outcome; this is a conversation-level goal, not a requirement for every answer.'
        cfg['skills']['consultation']['instructions']=cfg['skills']['consultation']['instructions'].replace(
            'Reuse shown material; consult previous invitations and preferences before making another offer.',
            'Reuse shown material and follow the active contact method for contact-related decisions.')
    base=compile_catalog_release(cfg,graph,trial=True)
    snapshot=compile_improvement(base,proposal,annotation_id,args.candidate,mode='sales')
    if snapshot['config']['modes']['platform']!=base['config']['modes']['platform']:
        raise ValueError('Contact trial changed platform service mode')
    with sessions() as db:
        if db.scalar(select(Job.id).where(Job.kind.in_(['evaluation','learning']),Job.status=='running').limit(1)):
            raise ValueError('Another paid job is running')
        release=put(db,'release',snapshot,owner='contact-complete-dialogue-trial')
        job=Job(kind='evaluation',status='running',dedup_key=uid(),owner=release.id,
            payload={'release_id':release.id,'critical_repeats':1,'judge_provider':'judge',
                'stop_on_critical_failure':True,'business_time':'2026-11-28T12:00:00+08:00'})
        db.add(job);db.commit();jid=job.id
    path=ROOT/'private'/('contact-lifecycle-'+jid+'.json')
    manifest.update(job_id=jid,release_id=release.id,release_digest=snapshot['digest'],model_spec=snapshot['model_spec'],suite=suite)
    path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'job_id':jid,'status':'running'}),flush=True)
    original=evaluation.load_suite
    try:
        evaluation.load_suite=lambda:suite
        await evaluation.evaluate(sessions,jid)
    finally:evaluation.load_suite=original
    with sessions() as db:
        job=db.get(Job,jid);manifest.update(status=job.status,result=job.result,error=job.error)
    manifest['budget_after']=budget_state(args.budget_file)
    path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:manifest[k] for k in ('job_id','status','result','budget_after')},ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--candidate',required=True)
    parser.add_argument('--single-source-contact',action='store_true')
    parser.add_argument('--budget-file',default='private/lifecycle-budget-20261205.json')
    asyncio.run(main(parser.parse_args()))
