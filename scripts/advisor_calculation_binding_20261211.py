"""Controlled next-response experiment for source-bound calendar operands."""
import argparse
import asyncio
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from beta.catalog_actions import CONTRACTS
from beta.db import factory
from beta.db import Record
from beta.domain import TripNeeds, TravelDateChoices
from datetime import date
from beta.providers import Provider
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from scripts.advisor_language_acceptance_20261211 import PRIOR
from scripts.settle_lifecycle_20261211 import settle
import json

OUT=ROOT/'private/advisor-calculation-binding-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()
SOURCE=ROOT/'private/advisor-invitation-projection-20261211'


# Rejected experiment kept outside the reception runtime.
def verified_customer_claim(db, session, claim):
    if not claim.evidence:return False
    for evidence in claim.evidence:
        source=db.get(Record,evidence.source_id)
        if (evidence.source_kind!='customer_event' or not source or source.kind!='message'
            or source.owner!=session.id or source.payload.get('role')!='user'
            or not evidence.quote or evidence.quote not in source.payload.get('content','')):
            return False
    return True


def calculation_customer_context(db,session,trip,arguments):
    """Link exact input operands, not the derived endpoint or inferred intent.

    Multiple events may share a date. Keep every matching current record and
    its state; equality alone does not identify the model's intended event.
    """
    operands={key:arguments[key] for key in ('start','end') if arguments.get(key) is not None}
    records=[]
    for topic,claim in TripNeeds.model_validate(trip.payload).dates.items():
        if claim.state not in ('known','undecided','inferred') or not verified_customer_claim(db,session,claim):continue
        value=TravelDateChoices.model_validate(claim.value)
        matches=[]
        for index,option in enumerate(value.alternatives):
            if option.year is None or option.day is None:continue
            exact=date(option.year,option.month,option.day)
            matches.extend({'operand':key,'stated_date_index':index,'date':exact.isoformat()}
                           for key,day in operands.items() if day==exact)
        if matches:
            records.append({'topic':topic,'claim_state':claim.state,
                'customer_timing':value.model_dump(mode='json'),'matching_operands':matches,
                'evidence':[e.model_dump(mode='json') for e in claim.evidence]})
    return {'matching_records':records,
        'scope':'Exact input-date equality with current sourced customer notes, not an interpretation or confirmation of the requested calculation. Each record keeps its event meaning and precision. The elapsed span between departure options is not a holiday allowance. Derived endpoints are not customer requirements. Other dates and connections remain unverified.'}



def prepare():
    request=SOURCE/'requests/1495-B-1/008.json';body=trial.read(request)['body']
    lifecycle=trial.read(SOURCE/'1495-B-1.json')
    turn=next(t for t in lifecycle['dialogue'] if t.get('source_turn')==2)
    messages=body['messages'][1:];changed=deepcopy(messages);calls={};count=0
    sessions=factory('sqlite:///'+(SOURCE/'replays.db').as_posix())[1]
    with sessions() as db:
        session=SimpleNamespace(id=lifecycle['session_id']);trip=SimpleNamespace(payload=turn['trip'])
        for message in changed:
            for call in message.get('tool_calls',[]):calls[call['id']]=call['function']
            if message['role']!='tool':continue
            call=calls[message['tool_call_id']]
            if call['name']!='calculate_dates':continue
            args=CONTRACTS['calculate_dates'][0].model_validate_json(call['arguments']).model_dump()
            result=json.loads(message['content'])
            assert result['data']['status']=='success' and 'tool_values_by_ref' in result
            result['data']['operand_customer_context']=calculation_customer_context(db,session,trip,args)
            assert result['data']['operand_customer_context']['matching_records']
            message['content']=json.dumps(result,ensure_ascii=False);count+=1
    assert count==3
    return {'source':str(request.relative_to(ROOT)),'source_sha256':trial.hash_file(request),
        'system':body['messages'][0]['content'],'messages':{'A':messages,'B':changed},
        'tools':body['tools'],'max_tokens':body['max_tokens'],'model':body['model'],
        'changed_tool_results':count,'scope':'Same actual failure-node input. Only append exact source-bound customer operand records to three calendar results. No expected reply, changed product fact, extra model or semantic interceptor. Requested future tools are recorded, not executed. Not lifecycle acceptance.'}


def freeze():
    inputs=prepare()
    batch.OUT=OUT;batch.URL=URL;batch.SOURCE=SOURCE
    batch.PRIOR_BATCHES=(*PRIOR,'advisor-language-acceptance-20261211','advisor-delivery-trial-20261211',
        'advisor-context-diagnostic-20261211','advisor-constraint-trial-20261211','advisor-timing-memory-20261211',
        'advisor-direct-evidence-20261211','advisor-breadth-v8-20261211','advisor-contact-completion-20261211',
        'advisor-mandarin-options-trial-20261211','advisor-tip-terms-trial-20261211','advisor-timing-check-20261211',
        'advisor-invitation-projection-20261211')
    batch.ALLOCATION_CNY=.7;batch.freeze()
    trial.write(OUT/'inputs.json',inputs)
    manifest=trial.read(OUT/'manifest.json')
    manifest.update(candidate='Next-response A/B: calendar operand provenance only; same actual customer, product facts, methods, prior conversation, tools and Flash settings.',
        scope=inputs['scope'],acceptance_scope='One real development node, three paired repetitions; not six independent cases or a complete lifecycle.')
    for path in (Path(__file__),OUT/'inputs.json'):manifest['files'][str(path.relative_to(ROOT))]=trial.hash_file(path)
    trial.write(OUT/'manifest.json',manifest)
    # Keep exact tested code, not just a hash of a mutable worktree.
    for relative,digest in manifest['files'].items():
        if relative.replace('\\','/').startswith('private/'):continue
        p=ROOT/relative;assert trial.hash_file(p)==digest
        target=OUT/'frozen-source'/relative;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(p.read_bytes())


async def run():
    manifest=trial.read(OUT/'manifest.json')
    for relative,digest in manifest['files'].items():
        if trial.hash_file(ROOT/relative)!=digest:raise ValueError('Frozen source changed: '+relative)
    replay.OUT=OUT;replay.URL=URL;replay.configure()
    inputs=trial.read(OUT/'inputs.json');profile=trial.read(OUT/'configuration.json')['provider']
    target=OUT/'results';target.mkdir(exist_ok=True)
    for repeat in (1,2,3):
        for arm in ('A','B') if repeat%2 else ('B','A'):
            path=target/f'{arm}-{repeat}.json'
            if path.exists():
                if trial.read(path)['status']!='recorded':raise ValueError('Inspect incomplete attempt')
                continue
            result={'arm':arm,'repeat':repeat,'status':'pending','output':'','tools':[],'usage':[]}
            trial.write(path,result);started=time.monotonic()
            def observe(body):trial.write(target/f'{arm}-{repeat}-request.json',{'body':body})
            try:
                async for event in Provider(profile,request_observer=observe).stream(inputs['system'],inputs['messages'][arm],inputs['tools'],inputs['max_tokens'],120):
                    if event['type']=='text':result['output']+=event['text']
                    elif event['type']=='tool':result['tools'].append({k:v for k,v in event.items() if k!='reasoning_content'})
                    elif event['type']=='usage':result['usage'].append(event['usage'])
                result['status']='recorded'
            except Exception as exc:result.update(status='failed',error=type(exc).__name__+': '+str(exc)[:180])
            result['elapsed_seconds']=round(time.monotonic()-started,3);trial.write(path,result)
            print(json.dumps({k:result[k] for k in ('arm','repeat','status','elapsed_seconds')}),flush=True)
            if result['status']!='recorded':return


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run','settle']);a=p.parse_args()
    if a.action=='freeze':freeze()
    elif a.action=='settle':print(settle(OUT,ROOT/'private/real-acceptance.db'))
    else:asyncio.run(run())
