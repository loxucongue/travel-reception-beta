"""Bounded execution-state candidate; genuine customer tapes, fixed source facts."""
import argparse
import asyncio
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from scripts.rehearsal_environment import environment
from beta.db import Base, Record, put, factory
from beta.catalog_release import compile_catalog_release

OUT=ROOT/'private/advisor-receipts-20261211'
SOURCE=ROOT/'private/advisor-history-20261211/lifecycles'
URL='sqlite:///'+(OUT/'replays.db').as_posix()
PRIOR_BATCHES=('lifecycle-20261211/calibration','advisor-quality-20261211','advisor-history-20261211')
ALLOCATION_CNY=6


def freeze(configuration_transform=None, catalog_transform=None):
    if OUT.exists():raise ValueError('Preserve prior evidence')
    master=environment();auth=trial.read(ROOT/'private/lifecycle-budget-20261211.json')
    prior=[trial.read(ROOT/f'private/{folder}/settlement.json') for folder in PRIOR_BATCHES]
    if any(r['unresolved_request_count'] for r in prior):raise ValueError('Prior reservation unsettled')
    expected=auth['authorization']['spent_at_start']+sum(r['known_cost_cny'] for r in prior)
    with master() as db:spent=db.get(Record,'model-budget').payload['reserved_cny']
    if abs(spent-expected)>1e-6:raise ValueError('Master ledger changed; reconcile allocations')
    amount=ALLOCATION_CNY
    from beta.budget import reserve
    rid=reserve({'model':'deepseek-flash-receipts-allocation',
        'cumulative_task_ceiling_cny':auth['authorization']['spent_at_start']+50},amount)
    OUT.mkdir()
    allocation={'master_reservation_id':rid,'amount_cny':amount,'master_start_cny':spent,
        'authorization':'lifecycle-budget-20261211.json','scope':'Existing first CNY50 only; dates and actual invitation receipts'}
    trial.write(OUT/'allocation.json',allocation)
    profiles=trial.read(SOURCE/'profiles.json')
    for p in profiles.values():p['cumulative_task_ceiling_cny']=amount
    trial.write(OUT/'profiles.json',profiles)
    trial.OUT=OUT;trial.URL=URL;sessions=trial.configure(amount)
    Base.metadata.create_all(factory(URL)[0])
    cfg=trial.read(SOURCE/'configuration.json');graph=trial.read(SOURCE/'catalog.json')
    if configuration_transform is not None:
        cfg=configuration_transform(cfg)
    if catalog_transform is not None:
        graph=catalog_transform(graph)
    trial.write(OUT/'configuration.json',cfg);trial.write(OUT/'catalog.json',graph)
    snap=compile_catalog_release(cfg,graph,trial=True)
    with sessions() as db:
        put(db,'budget',{'approved':True,'limit_cny':amount,'reserved_cny':0,'authorizations':[allocation]},id='model-budget')
        r=put(db,'release',snap,owner='receipts-trial');db.commit();release_id=r.id
    manifest=trial.read(SOURCE/'manifest.json')
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/causal_replay_20261209.py',
        OUT/'configuration.json',OUT/'catalog.json',OUT/'profiles.json']
    manifest.update(release_id=release_id,digest=snap['digest'],model_spec=snap['model_spec'],
        files={str(p.relative_to(ROOT)):trial.hash_file(p) for p in files},
        candidate='Typed date meaning/precision and atomic rehearsal invitation receipts. Same original advisor method and same current-source catalogue as prior continuous trial.',
        budget=f'New bounded allocation CNY{amount} from remaining first CNY50 calibration. No new authorization.',
        scope='Original customer-only tape and new assistant outputs; no old assistant text. Review references after each step; not real customer reaction or conversion evidence.')
    trial.write(OUT/'manifest.json',manifest)
    print(f'Frozen CNY{amount} candidate; no default release changed')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);p.add_argument('--case',type=int)
    p.add_argument('--turns',type=int,default=1);args=p.parse_args()
    if args.action=='freeze':freeze()
    else:
        replay.OUT=OUT;replay.URL=URL;args.arm='B';args.repeat=1
        asyncio.run(replay.run(args))
