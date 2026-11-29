"""Paid paired diagnostic of an existing trial; cannot qualify a release for approval."""
import argparse
import asyncio
import json
import hashlib
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from sqlalchemy import select
from beta.db import Record,Job,uid
from beta.annotation_replay import annotated_case
from scripts.rehearsal_environment import environment
import beta.evaluation as evaluation


async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--candidate',required=True)
    parser.add_argument('--run',action='store_true')
    args=parser.parse_args()
    if not args.run:
        print('No paid calls. Use --run to compare the existing baseline and trial.')
        return
    sessions=environment()
    with sessions() as db:
        if db.scalar(select(Job.id).where(Job.kind=='evaluation',Job.status=='running').limit(1)):
            raise ValueError('Another evaluation is running; inspect it before starting paid work')
        candidate=db.get(Record,args.candidate)
        if not candidate or candidate.kind!='candidate':raise ValueError('Candidate not found')
        trial_id=candidate.payload.get('trial_release_id')
        if not trial_id:raise ValueError('Candidate has no executable trial; resolve its review first')
        annotation=db.get(Record,candidate.owner)
        base_id=annotation.payload['snapshot']['release']['id']
        trial=db.get(Record,trial_id)
        if trial.payload.get('candidate_id')!=candidate.id or not trial.payload.get('trial_only'):
            raise ValueError('Trial provenance mismatch')
        cases=[annotated_case(annotation.payload)]
        for i,variant in enumerate(candidate.payload['proposal']['validation_variants']):
            cases.append({'id':f'diagnostic-{variant["kind"]}-{i}',
                'mode':annotation.payload['snapshot']['session']['data']['mode'],
                'turns':variant['turns'],'rubric':variant['rubric'],'critical':False,'held_out':False})
        cases[0]['critical']=False
        before=db.get(Record,'model-budget').payload['reserved_cny']
        synthetic=bool(annotation.payload.get('synthetic'))
    run_id=uid()
    path=ROOT/'private'/('learning-paired-'+run_id+'.json')
    report={'diagnostic_only':True,'candidate_id':args.candidate,'synthetic_annotations':synthetic,
            'scope':'Original annotated context and model-generated variants; not held-out or full-suite acceptance',
            'runtime_sha256':{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in
                ['beta/catalog_runtime.py','beta/catalog_service.py','beta/evaluation.py','beta/evaluation_coverage.py']},
            'runs':[],'complete':False}
    def save():
        with sessions() as db:
            report['cost_including_reservations_cny']=db.get(Record,'model-budget').payload['reserved_cny']-before
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    evaluation.load_suite=lambda:cases
    save()
    for label,rid in [('baseline',base_id),('candidate',trial_id)]:
        with sessions() as db:
            release=db.get(Record,rid)
            job=Job(kind='evaluation',owner='paired-learning-diagnostic',dedup_key=uid(),status='running',
                payload={'release_id':rid,'critical_repeats':1,'diagnostic_only':True,
                    'diagnostic_candidate_id':args.candidate,'judge_provider':release.payload['config']['provider'],
                    'business_time':'2026-11-29T14:00:00+08:00'})
            db.add(job);db.commit();jid=job.id
        row={'label':label,'job_id':jid,'release_id':rid};report['runs'].append(row);save()
        print(label,jid,flush=True)
        try:
            await evaluation.evaluate(sessions,jid)
        except Exception as exc:
            with sessions() as db:
                job=db.get(Job,jid)
                job.status='failed';job.error=type(exc).__name__+': '+str(exc)[:300]
                db.commit()
        with sessions() as db:
            job=db.get(Job,jid);row['status']=job.status
            row['cases']=[r.payload for r in db.scalars(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid))]
        save()
        if row['status']!='completed':break
    report['complete']=len(report['runs'])==2 and all(r.get('status')=='completed' for r in report['runs'])
    save();print(path,flush=True)


if __name__=='__main__':asyncio.run(main())
