"""Run the 3 CNY decision check before releasing the rest of the 12 CNY development cap."""
import argparse
import asyncio
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from sqlalchemy import text
from beta.db import Base, Record, factory, put
from beta.providers import Provider
from scripts.advisor_dialogue_candidate import build, EXAMPLES, SOURCE
from scripts.advisor_dialogue_check import paths
from scripts.advisor_dialogue_nodes import run_node, REVIEWED
from scripts.advisor_trial_20261216 import (
    FOLDER as PRIOR, AUTH as PREV_AUTH, MASTER, sessions, read, write,
    freeze_rehearsal, check_balance, existing, settle)
from scripts.rehearsal_environment import environment

TASK='advisor-coaching-20261216'
ROOT=MASTER.parent/TASK
FOLDER=ROOT/'flash'
TRIAL=FOLDER/'trial'
AUTH=MASTER.parent/(TASK+'.json')
URL='sqlite:///'+(FOLDER/'replays.db').as_posix()
CAP=12
FIRST=3
DIGEST='a2d55656c9c9fd79d0524826b648f2da7bfccb3c04e5f89de334983985175e80'
TAPES={int(p.stem.split('-')[0]):p for p in paths()}
NODES=[(870,5,'original'),(870,3,'original'),(1468,4,'original'),(1468,5,'original'),
       (1979,6,'original'),(1658,2,'original'),(870,5,'invited'),(870,5,'declined')]


def private_key():
    environment()
    if sha256(os.environ['BETA_TEST_MODEL_KEY'].encode()).hexdigest()!=read(existing.AUTH)['key_sha256']:
        raise ValueError('Review rehearsal credential')


def prepare():
    snapshot=build()
    if snapshot['digest']!=DIGEST or snapshot['model_spec']['model']!='deepseek-flash' or not snapshot['trial_only']:
        raise ValueError('Review candidate')
    cases=[c for c in read(SOURCE/'manifest.json')['cases'] if c['source_conversation_id'] in TAPES]
    if len(cases)!=len(TAPES):
        raise ValueError('Missing sample')
    for c in cases:
        path=TAPES[c['source_conversation_id']]
        if (sha256(path.read_bytes()).hexdigest()!=REVIEWED[path.stem] or read(path)['case']!=c
                or c['held_out'] or c['privacy_review']!='reviewed'):
            raise ValueError('Review sample and privacy')
    private_key()
    check_balance(CAP)
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        master=db.get(Record,'model-budget')
        b=master.payload
        prev=read(PREV_AUTH)
        hold=db.get(Record,read(PRIOR/'allocation.json')['master_reservation_id']).payload
        used=read(PRIOR/'settlement.json')['cost_and_reservations_cny']
        if (not b['approved'] or AUTH.exists() or FOLDER.exists() or any(a['id']==TASK for a in b['authorizations'])
                or prev!=b['authorizations'][-1] or hold['status']!='settled_allocation'
                or hold['charged_cny']!=used or hold['model']!=prev['id']
                or hold['child_ledger']!=str(PRIOR/'replays.db') or not 0<=used<=prev['task_cap_cny']
                or abs(b['reserved_cny']-prev['spent_at_start']-used)>1e-6
                or b['reserved_cny']+45>b['limit_cny']):
            raise ValueError('Review allocation or prior ledger')
        auth=dict(id=TASK,task_cap_cny=CAP,additional_cny=CAP,spent_at_start=b['reserved_cny'],
                  authorized_at=datetime.now(timezone.utc).isoformat(),previous_limit_cny=b['limit_cny'],
                  initial_cap_cny=FIRST,scope='Flash offline development only. 3 before review, 12 total. Holdout untouched.')
        FOLDER.mkdir(parents=True,exist_ok=False)
        reservation=put(db,'cost',dict(model=TASK,status='reserved',reserved_cny=CAP,phase='flash'))
        info=dict(master_reservation_id=reservation.id,master_start_cny=b['reserved_cny'],
                  amount_cny=CAP,authorization=AUTH.name,scope=auth['scope'])
        master.payload=dict(b,limit_cny=b['limit_cny']+CAP,reserved_cny=b['reserved_cny']+CAP,
                            authorizations=[*b['authorizations'],auth])
        write(AUTH,auth)
        write(FOLDER/'allocation.json',info)
        db.commit()
    engine,child=factory(URL)
    Base.metadata.create_all(engine)
    with child() as db:
        put(db,'budget',dict(approved=True,limit_cny=FIRST,reserved_cny=0,authorizations=[info]),id='model-budget')
        db.commit()
    (FOLDER/'nodes').mkdir()
    source=Path(__file__).resolve()
    extras=[source,EXAMPLES,SOURCE/'candidate.json',SOURCE/'manifest.json',*TAPES.values()]
    extras.extend(source.parent/name for name in (
        'advisor_dialogue_candidate.py','advisor_dialogue_check.py','advisor_dialogue_nodes.py',
        'tibet_trace_check_20261216.py','tibet_advisor_20261216.py'))
    freeze_rehearsal(FOLDER,'trial',cases,snapshot,CAP,AUTH,TASK,extras)
    write(TRIAL/'candidate.json',snapshot)


def authorize():
    info=read(FOLDER/'allocation.json')
    with sessions()() as db:
        master=db.get(Record,'model-budget').payload
        hold=db.get(Record,info['master_reservation_id']).payload
        if (not master['approved'] or read(AUTH) not in master['authorizations'] or hold['model']!=TASK
                or hold['status']!='reserved' or hold['reserved_cny']!=CAP
                or master['reserved_cny']+45>master['limit_cny']):
            raise ValueError('No open development allocation')
    existing.trial.OUT=TRIAL
    manifest=existing.trial.verify()
    snapshot=read(TRIAL/'candidate.json')
    if manifest['digest']!=DIGEST or snapshot!=build():
        raise ValueError('Check frozen rehearsal')
    private_key()
    os.environ['DATABASE_URL']=URL
    with factory()[1]() as db:
        b=db.get(Record,'model-budget').payload
        if (not b['approved'] or b['limit_cny'] not in (FIRST,CAP) or b['authorizations']!=[info]
                or not 0<=b['reserved_cny']<b['limit_cny'] or (FOLDER/'settlement.json').exists()):
            raise ValueError('Closed or invalid development budget')
    profiles=read(TRIAL/'profiles.json')
    profiles['flash_quality']['cumulative_task_ceiling_cny']=b['limit_cny']
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    return snapshot,b


def audit_request(body,snapshot,mode='sales'):
    """Verify actual provider-bound case text, independently of model output or usage."""
    if body['model']!='deepseek-flash' or body['messages'][0]['role']!='system':
        raise ValueError('Unexpected rehearsal protocol')
    system=body['messages'][0]['content']
    before=system.split('\nRuntime context (data,',1)[0]
    methods=json.loads(before.splitlines()[-1])
    auto=[m for m in methods if m.get('coaching_example')]
    prefix=before.split('\nActive configured methods',1)[0]
    explicit='\nIllustrative contrast only.' in prefix
    if len(auto)+explicit>1:
        raise ValueError('Ambiguous teaching example')
    case=json.loads(prefix.splitlines()[-1]) if explicit else None
    situation=case['situation'] if case else ''
    if auto:
        micro=auto[0]['coaching_example']
        situation=micro['if_relevant']
    occasion=None
    if situation:
        ref,=[v for v in snapshot['config']['advisor_examples']
              if v['mode']==mode and v['situation']==situation]
        occasion=ref['occasion']
        if explicit:
            if case!={k:ref[k] for k in ('situation','help','sample','contrast')}:
                raise ValueError('Explicit sample drift')
        elif (micro['possible_tone']!=(ref.get('service_line') or ref['sample'])
              or micro['contrast']!=ref['contrast'] or auto[0]['optional_judgment']!=ref['help']):
            raise ValueError('Automatic teaching example drift')
    return dict(automatic=[m['name'] for m in auto],illustration=situation,explicit=explicit,
                occasion=occasion,methods=[m['name'] for m in methods],system_chars=len(system),
                system_sha256=sha256(system.encode()).hexdigest())


def spent():
    with factory(URL)[1]() as db:
        return db.get(Record,'model-budget').payload['reserved_cny']


def node_path(cid,turn,variant):
    return FOLDER/'nodes'/f'{cid}-{turn}-{variant}.json'


async def nodes(indices):
    snapshot,b=authorize()
    if b['limit_cny']!=FIRST:
        raise ValueError('Calibration is closed')
    for index in indices:
        cid,turn,variant=NODES[index]
        file=node_path(cid,turn,variant)
        folder=FOLDER/'requests'/file.stem
        folder.mkdir(parents=True,exist_ok=False)
        requests=[]
        def observe(body):
            requests.append(audit_request(body,snapshot))
            write(folder/f'{len(requests):03d}.json',dict(body=body))
        def provider(profile):
            if os.environ['DATABASE_URL']!=URL:
                raise ValueError('Review ledger location')
            return Provider(profile,request_observer=observe)
        before=spent()
        start=monotonic()
        row=await run_node(TAPES[cid],turn,snapshot,provider,variant=variant)
        payload=dict(case=cid,turn=turn,variant=variant,digest=DIGEST,model='deepseek-flash',
                     source_sha256=row['source_sha256'],row=row,requests=requests,
                     cost_cny=spent()-before,seconds=monotonic()-start)
        with file.open('x',encoding='utf8') as stream:
            json.dump(payload,stream,ensure_ascii=False,indent=2)
        print(file.stem,row['job_status'],row.get('error'),len(requests),row['new_invitations'],spent(),flush=True)
        if row['job_status']!='completed':
            break


def gate():
    review=read(FOLDER/'review.json')
    if (review['digest']!=DIGEST or review['improved'] is not True or review['critical']
            or not review['evidence']):
        raise ValueError('Development review not passed')
    for key in NODES:
        file=node_path(*key)
        row=read(file)
        if (row['row']['job_status']!='completed' or row['digest']!=DIGEST
                or sha256(file.read_bytes()).hexdigest()!=review['files'][file.name]):
            raise ValueError('Incomplete or changed calibration')


def unlock():
    authorize()
    gate()
    with factory(URL)[1]() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        budget=db.get(Record,'model-budget')
        if budget.payload['limit_cny']!=FIRST or not budget.payload['approved']:
            raise ValueError('Unexpected child budget')
        budget.payload=dict(budget.payload,limit_cny=CAP,calibration_cny=budget.payload['reserved_cny'])
        db.commit()


def continuous(ids):
    _,b=authorize()
    gate()
    if (b['limit_cny']!=CAP or not ids or not set(ids)<=TAPES.keys()
            or any((TRIAL/'D'/f'{i}-B-1.json').exists() for i in ids)):
        raise ValueError('Stage or existing output mismatch')
    existing.CAPS[2]=CAP
    opts=SimpleNamespace(ids=list(map(str,ids)),stage=3,repeat=[1],version='trial',observe_silence=True)
    asyncio.run(existing.execute(opts,TRIAL,URL))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['prepare','nodes','unlock','continuous','settle'])
    parser.add_argument('indices',nargs='*',type=int)
    args=parser.parse_args()
    if args.action=='prepare':
        prepare()
    elif args.action=='nodes':
        asyncio.run(nodes(args.indices))
    elif args.action=='unlock':
        unlock()
    elif args.action=='continuous':
        continuous(args.indices)
    else:
        print(settle(FOLDER,MASTER,reason='Development review closed, holdout remains separate.'))
