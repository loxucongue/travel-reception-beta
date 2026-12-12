"""One isolated CNY10 repair ledger; frozen candidates and real customer tapes."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from beta.db import Base,Record,put,factory
from beta.budget import reserve
from beta.catalog_release import compile_catalog_release
from scripts.rehearsal_environment import environment
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from scripts.advisor_task_methods_20261212 import task_methods

OUT=ROOT/'private/advisor-repair-20261212'
URL='sqlite:///'+(OUT/'replays.db').as_posix()
SOURCE=ROOT/'private/advisor-integrated-candidate-20261211'


def initialize():
    if OUT.exists():raise ValueError('Batch already exists; do not reallocate')
    auth=trial.read(ROOT/'private/lifecycle-budget-20261212-batch2.json')
    sessions=environment()
    with sessions() as db:spent=db.get(Record,'model-budget').payload['reserved_cny']
    if abs(spent-auth['master_start_cny'])>1e-6:raise ValueError('Master ledger changed; reconcile first')
    OUT.mkdir()
    rid=reserve({'model':'deepseek-flash-repair-allocation','cumulative_task_ceiling_cny':auth['stop_at_reserved_cny']},auth['amount_cny'])
    allocation={'master_reservation_id':rid,'amount_cny':auth['amount_cny'],'master_start_cny':spent,
        'authorization':'lifecycle-budget-20261212-batch2.json','scope':auth['scope']}
    trial.write(OUT/'allocation.json',allocation)
    profiles=trial.read(ROOT/'private/advisor-invitation-projection-20261211/profiles.json')
    for p in profiles.values():
        assert p['model']=='deepseek-flash'
        p['cumulative_task_ceiling_cny']=auth['amount_cny']
    trial.write(OUT/'profiles.json',profiles)
    engine,sessions=factory(URL);Base.metadata.create_all(engine)
    with sessions() as db:
        put(db,'budget',{'approved':True,'reserved_cny':0,'limit_cny':auth['amount_cny'],'authorizations':[allocation]},id='model-budget');db.commit()
    print('Reserved existing CNY10 once; no provider request')


def freeze(name, journey_frame=False, catalog_path=None):
    target=OUT/name
    if target.exists():raise ValueError('Preserve candidate evidence')
    cfg=trial.read(SOURCE/'configuration.json')
    graph=trial.read(ROOT/(catalog_path or 'private/clean-dependencies-20261212-v3/catalog.json'))
    cfg=task_methods(cfg)
    profiles=trial.read(OUT/'profiles.json')
    environment();os.environ['MODEL_PROFILES']=json.dumps(profiles)
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    sessions=factory(URL)[1]
    with sessions() as db:
        release=put(db,'release',snapshot,owner='repair-'+name);db.commit();rid=release.id
    target.mkdir()
    for fn,data in [('profiles.json',profiles),('configuration.json',cfg),('catalog.json',graph)]:trial.write(target/fn,data)
    cases=trial.read(ROOT/'private/advisor-history-20261211/lifecycles/manifest.json')['cases']
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/restore_clean_dependencies_20261212.py',ROOT/'scripts/restore_scoped_peach_prices_20261212.py',ROOT/'scripts/advisor_task_methods_20261212.py',ROOT/'scripts/journey_context_trial_20261212.py',ROOT/'scripts/causal_replay_20261209.py',target/'configuration.json',target/'catalog.json',target/'profiles.json']
    manifest={'release_id':rid,'digest':snapshot['digest'],'model_spec':snapshot['model_spec'],'cases':cases,
        'files':{str(p.relative_to(ROOT)):trial.hash_file(p) for p in files},
        'scope':'Original real-customer tapes, model-generated replies; branch conflicts require review. Clean source dependencies only; no live send or default activation. Shared CNY10 child ledger.',
        'candidate':name,'journey_frame_trial':journey_frame}
    trial.write(target/'manifest.json',manifest)
    for p in files:
        if p.is_relative_to(ROOT/'private'):continue
        dest=target/'frozen-source'/p.relative_to(ROOT);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(p.read_bytes())
    print(json.dumps({'candidate':name,'digest':snapshot['digest'],'cases':len(cases)}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['init','freeze','run']);p.add_argument('--candidate',default='clean-base');p.add_argument('--case',type=int);p.add_argument('--turns',type=int,default=1);p.add_argument('--repeat',type=int,default=1);p.add_argument('--journey-frame',action='store_true');p.add_argument('--catalog');a=p.parse_args()
    if a.action=='init':initialize()
    elif a.action=='freeze':freeze(a.candidate,a.journey_frame,a.catalog)
    else:
        if trial.read(OUT/a.candidate/'manifest.json').get('journey_frame_trial'):
            from scripts.journey_context_trial_20261212 import install
            install()
        replay.OUT=OUT/a.candidate;replay.URL=URL;a.arm='B';asyncio.run(replay.run(a))
