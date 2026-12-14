"""Isolated Flash trials with a new incremental ledger and explicit phase gates."""
import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from sqlalchemy import text
from beta.db import Base,Record,factory,put
from beta.catalog_release import compile_catalog_release
from scripts.advisor_continuity_trial import existing,read,write,ROOT,WORK
from scripts.advisor_replay_check import freeze_trial
from scripts.rehearsal_environment import environment
from scripts.settle_lifecycle_20261211 import settle

MASTER=ROOT/'private/real-acceptance.db'
AUTH=MASTER.parent/'advisor-budget-20261213.json'
BASE=MASTER.parent/'advisor-flash-20261213'
ID='advisor-flash-20261213-50'
PRIOR=WORK/'offline-checks/fde4422d88abdb21'
STAGES={'calibration':5,'validation':45}


def authorize():
    if not MASTER.is_file():
        raise ValueError('Missing cumulative ledger')
    with factory('sqlite:///'+MASTER.as_posix())[1]() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        ledger=db.get(Record,'model-budget')
        b=ledger.payload
        matches=[r for r in b['authorizations'] if r.get('id')==ID]
        if not matches:
            if AUTH.exists() or not b['approved'] or abs(b['reserved_cny']-544.22196744)>1e-7:
                raise ValueError('Reconcile cumulative ledger first')
            entry=dict(id=ID,additional_cny=50,task_cap_cny=50,spent_at_start=b['reserved_cny'],
                previous_limit_cny=b['limit_cny'],authorized_at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
                scope='New CNY50 for isolated reviewed Flash sales consultations. No external delivery.',
                phases=STAGES)
            ledger.payload={**b,'limit_cny':b['limit_cny']+50,'authorizations':[*b['authorizations'],entry]}
            db.commit()
        else:
            entry,=matches
        if AUTH.exists() and read(AUTH)!=entry:
            raise ValueError('Authorization mismatch')
        if not AUTH.exists():
            write(AUTH,entry)
        print(ID,entry['additional_cny'],entry['spent_at_start'])


def check_credentials():
    sessions=environment()
    if hashlib.sha256(os.environ['BETA_TEST_MODEL_KEY'].encode()).hexdigest()!=read(existing.AUTH)['key_sha256']:
        raise ValueError('Unrecognized credential')
    entry=read(AUTH)
    with sessions() as db:
        b=db.get(Record,'model-budget').payload
        if (entry not in b['authorizations'] or entry['id']!=ID or entry['additional_cny']!=50
                or entry['phases']!=STAGES or sum(STAGES.values())>entry['task_cap_cny']):
            raise ValueError('Unknown authorization')
    return sessions


def prepare(phase):
    sessions=check_credentials()
    path=BASE/phase
    if path.exists():
        raise ValueError('Existing phase, preserve its allocation')
    if phase!='calibration':
        prev=BASE/'calibration'
        if not (prev/'settlement.json').exists() or not read(prev/'review.json')['expand']:
            raise ValueError('Review calibration before expanding')
        from scripts.advisor_validation_20261213 import inputs
        snap,cases=inputs()
    else:
        snap,cases=freeze_trial(WORK/'media-candidate')
        if snap!=read(PRIOR/'snapshot.json'):
            raise ValueError('Check against pinned preflight')
    path.mkdir(parents=True)
    with sessions() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        master=db.get(Record,'model-budget')
        b=master.payload
        previous=read(AUTH)['spent_at_start']
        if phase!='calibration':
            previous+=read(BASE/'calibration/settlement.json')['cost_and_reservations_cny']
        if abs(b['reserved_cny']-previous)>1e-7 or b['limit_cny']<previous+STAGES[phase]:
            raise ValueError('Check prior allocation')
        reservation=put(db,'cost',{'reserved_cny':STAGES[phase],'model':ID,'status':'reserved','phase':phase})
        master.payload={**b,'reserved_cny':previous+STAGES[phase]}
        db.commit()
        allocation=dict(master_reservation_id=reservation.id,master_start_cny=previous,amount_cny=STAGES[phase],
                        authorization=AUTH.name,scope=read(AUTH)['scope'])
    write(path/'allocation.json',allocation)
    engine,child=factory('sqlite:///'+(path/'replays.db').as_posix())
    Base.metadata.create_all(engine)
    with child() as db:
        put(db,'budget',dict(approved=True,limit_cny=STAGES[phase],reserved_cny=0,authorizations=[allocation]),id='model-budget')
        db.commit()
    freeze(phase,'initial',cases,snap)


def freeze(phase,label,cases,snap):
    extras = []
    if phase=='validation':
        extras.extend([ROOT/'scripts'/name for name in ('advisor_validation_20261213.py',
                      'advisor_sales_methods_20261213.py','advisor_scoped_20261213.py')])
        extras.append(BASE/'calibration/review.json')
    freeze_rehearsal(BASE/phase,label,cases,snap,STAGES[phase],AUTH,ID,extras)


def freeze_rehearsal(path,label,cases,snap,cap,authorization,owner,extras):
    folder=path/label
    target=folder/'D'
    target.mkdir(parents=True,exist_ok=False)
    profile=read(existing.SOURCE/'profiles.json')['flash_quality']
    if (profile['model'],profile['key_env'],profile['base_url'])!=('deepseek-flash','BETA_TEST_MODEL_KEY','https://api.deepseek.com'):
        raise ValueError('Unapproved provider')
    profile['cumulative_task_ceiling_cny']=cap
    profiles={'flash_quality':profile}
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    rebuilt=compile_catalog_release(snap['config'],snap['catalog'],trial=True)
    if snap!=rebuilt:
        raise ValueError('Configuration drift')
    with factory('sqlite:///'+(path/'replays.db').as_posix())[1]() as db:
        if not db.get(Record,'model-budget').payload['approved']:
            raise ValueError('Closed')
        release=put(db,'release',snap,owner=owner)
        db.commit()
    for place in (folder,target):
        write(place/'profiles.json',profiles)
    write(folder/'cases.json',cases)
    write(target/'configuration.json',snap['config'])
    write(target/'catalog.json',snap['catalog'])
    files=[*sorted((ROOT/'beta').rglob('*.py')),Path(__file__).resolve(),Path(existing.__file__),
           Path(existing.trial.__file__),Path(existing.replay.__file__),ROOT/'scripts/replay_integrity.py',
           ROOT/'scripts/rehearsal_environment.py',authorization,path/'allocation.json',folder/'cases.json',
           folder/'profiles.json',*target.glob('*.json')]
    files.extend(extras)
    manifest=dict(cases=cases,release_id=release.id,digest=snap['digest'],model_spec=snap['model_spec'],
                  files={str(f.relative_to(ROOT)):existing.trial.hash_file(f) for f in files})
    for place in (folder,target):
        write(place/'manifest.json',manifest)
    print(label,snap['digest'])


async def run(phase,label,ids,repeat):
    check_credentials()
    path=BASE/phase
    if (path/'settlement.json').exists():
        raise ValueError('Closed')
    existing.CAPS[2]=STAGES[phase]
    args=SimpleNamespace(ids=ids,stage=3,repeat=[repeat],version=label,observe_silence=True)
    await existing.execute(args,path/label,'sqlite:///'+(path/'replays.db').as_posix())


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['authorize','prepare','run','settle'])
    p.add_argument('ids',nargs='*')
    p.add_argument('--phase',choices=STAGES,default='calibration')
    p.add_argument('--label',default='initial')
    p.add_argument('--repeat',type=int,choices=[1,2,3],default=1)
    arg=p.parse_args()
    if not arg.label.isalnum():
        raise ValueError('Bad label')
    if arg.action=='authorize':
        authorize()
    elif arg.action=='prepare':
        prepare(arg.phase)
    elif arg.action=='settle':
        print(settle(BASE/arg.phase,MASTER))
    else:
        asyncio.run(run(arg.phase,arg.label,arg.ids,arg.repeat))
