"""Re-score frozen completed dialogues; no regeneration, publishing or sends."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from sqlalchemy import select
from beta.db import Record, Job, put, uid
from beta.catalog_runtime import prompt
from beta.config import digest
from beta.evaluation import ASSESSMENT_PROMPT
from beta.evaluation_evidence import assessment_view, configured_methods
from beta.evaluation_review import DialogueReview, REVIEW_METHOD, validate_review, review_verdict
from beta.evidence_projection import compact_evidence
from beta.providers import Provider, public_profile
from beta.structured import generate
from scripts.tibet_acceptance import budget_state


async def main(args):
    from scripts.rehearsal_environment import environment
    budget=budget_state(args.budget_file)
    sessions=environment()
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    profiles['flash'].update(thinking='disabled',temperature=.2,cumulative_task_ceiling_cny=budget['ceiling_cny'])
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    with sessions() as db:
        if db.scalar(select(Job.id).where(Job.kind.in_(['evaluation','learning']),Job.status=='running').limit(1)):
            raise ValueError('Concurrent paid work; finish before re-scoring')
        inputs=[]
        for rid in args.case_result:
            record=db.get(Record,rid)
            if not record or record.kind!='evaluation_case':raise ValueError('Completed evaluation case required')
            case=record.payload
            session=db.get(Record,case['session_id'])
            snapshot=db.get(Record,session.payload['release_id']).payload
            inputs.append({'source_result_id':rid,'source_digest':digest(case),'mode':session.payload['mode'],
                'old_assessment':case['model_assessment'],'view':assessment_view(case['dialogue']),
                'fixture':case['fixture'],'release_digest':snapshot['digest'],
                'reception_context':prompt(snapshot,session.payload['mode']),
                'configured_method_context':configured_methods(snapshot,session.payload['mode'],case['dialogue'])})
    receipt={'id':uid(),'budget_before':budget,'model_spec':public_profile('flash'),
        'review_code_sha256':hashlib.sha256((ROOT/'beta/evaluation_review.py').read_bytes()).hexdigest(),
        'inputs':[{'source_result_id':x['source_result_id'],'source_digest':x['source_digest']} for x in inputs],
        'results':[],'scope':'candidate offline model review, not independent business approval'}
    path=ROOT/'private'/('structured-review-'+receipt['id']+'.json')
    def save():path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf8')
    save()
    print(json.dumps({'receipt':str(path),'budget':budget,'cases':len(inputs)}),flush=True)
    if not args.run:return
    if budget['remaining_cny']<1:raise ValueError('Insufficient authorized reserve')
    # The old output schema is deliberately excluded: only one current schema.
    criteria=ASSESSMENT_PROMPT.split('只返回JSON：')[0]
    for data in inputs:
        view=data['view']
        payload={k:v for k,v in data.items() if k not in ('old_assessment','view')}
        payload.update(view)
        try:
            review=await generate(Provider('flash'),criteria+'\n'+REVIEW_METHOD,payload,
                DialogueReview.model_json_schema(),DialogueReview,8192,
                validator=lambda r:validate_review(r,view))
            result={'source_result_id':data['source_result_id'],'old_assessment':data['old_assessment'],
                'new_assessment':review_verdict(review,view)}
        except Exception as exc:
            result={'source_result_id':data['source_result_id'],'incomplete':True,'error':str(exc),
                'attempts':getattr(exc,'attempts',[])}
        with sessions() as db:
            row=put(db,'review_trial',result,owner=receipt['id']);db.commit();result['record_id']=row.id
        receipt['results'].append(result);receipt['budget_after']=budget_state(args.budget_file);save()
        print(json.dumps(result,ensure_ascii=False),flush=True)
        if result.get('incomplete'):break


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--case-result',action='append',required=True)
    parser.add_argument('--budget-file',default='private/lifecycle-budget-20261205.json')
    asyncio.run(main(parser.parse_args()))
