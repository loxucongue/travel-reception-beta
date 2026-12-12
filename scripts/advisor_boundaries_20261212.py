"""Frozen Flash comparison inside the remaining Dec 12 repair allocation."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace

from beta.budget import reserve
from beta.catalog_release import compile_catalog_release
from beta.consultation_candidate import consultation_candidate
from beta.db import Base, Record, factory, put
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as lifecycle
from scripts.rehearsal_environment import environment
from scripts.settle_lifecycle_20261211 import settle

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'private/advisor-boundaries-20261212'
SOURCE = ROOT / 'private/advisor-repair-20261212/priced-candidate'
URL = 'sqlite:///' + (OUT / 'replays.db').as_posix()
CAP = 3.54
NODES = {870:3, 1495:4, 1674:6}


def prepare(allocate=False):
    master = environment()
    auth = trial.read(ROOT / 'private/lifecycle-budget-20261212-batch2.json')
    previous = trial.read(SOURCE.parent / 'settlement.json')
    with master() as db:
        start = db.get(Record,'model-budget').payload['reserved_cny']
    if (OUT.exists() or previous['status'] != 'settled_allocation'
            or abs(start - auth['master_start_cny'] - previous['cost_and_reservations_cny'])>1e-6
            or CAP > previous['unused_calibration_cny'] or start + CAP > auth['stop_at_reserved_cny']):
        raise ValueError('Reconcile authorization and prior allocation before proceeding')
    prior = trial.read(SOURCE / 'manifest.json')
    for name in ['configuration.json','catalog.json','profiles.json']:
        path = SOURCE / name
        if trial.hash_file(path) != prior['files'][str(path.relative_to(ROOT))]:
            raise ValueError('Frozen input changed')
    profiles = trial.read(SOURCE/'profiles.json')
    for p in profiles.values():
        if p['model'] != 'deepseek-flash':
            raise ValueError('Only Flash is authorized')
        p['cumulative_task_ceiling_cny'] = CAP
    os.environ['MODEL_PROFILES'] = json.dumps(profiles)
    cfg = trial.read(SOURCE/'configuration.json')
    catalog = trial.read(SOURCE/'catalog.json')
    configs = {'C':cfg, 'D':consultation_candidate(cfg)}
    releases = {k:compile_catalog_release(v,catalog,trial=True) for k,v in configs.items()}
    if any(s['model_spec'] != prior['model_spec'] for s in releases.values()):
        raise ValueError('Provider settings changed')
    cases = [c for c in prior['cases'] if c['source_conversation_id'] in NODES]
    if len(cases)!=len(NODES):
        raise ValueError('Missing or duplicate source cases')
    for c in cases:
        i = NODES[c['source_conversation_id']]-1
        history,_ = trial.historical_prefix(c,c['turn_times'][i],c['turns'][i])
        if not history or 'mention://' in str(history):
            raise ValueError('Review source prefix')
    print('Checked releases, original prefixes and budget',round(start,6),CAP,flush=True)
    if not allocate:
        return
    OUT.mkdir()
    rid = reserve({'model':'deepseek-flash-boundary-allocation',
                   'cumulative_task_ceiling_cny':auth['stop_at_reserved_cny']}, CAP)
    allocation = {'master_reservation_id':rid,'master_start_cny':start,'amount_cny':CAP,
                  'authorization':previous['authorization'],'scope':auth['scope']}
    trial.write(OUT/'allocation.json',allocation)
    engine,sessions = factory(URL)
    Base.metadata.create_all(engine)
    files = [*sorted((ROOT/'beta').glob('*.py')), Path(__file__),Path(trial.__file__),
             Path(lifecycle.__file__), ROOT/'scripts/replay_integrity.py', SOURCE/'catalog.json',
             SOURCE/'manifest.json', OUT/'profiles.json']
    trial.write(OUT/'profiles.json',profiles)
    manifests = {}
    with sessions() as db:
        put(db,'budget',{'approved':True,'reserved_cny':0,'limit_cny':CAP,
                         'authorizations':[allocation]},id='model-budget')
        for arm,snapshot in releases.items():
            folder = OUT/arm
            folder.mkdir()
            release = put(db,'release',snapshot,owner='boundaries-'+arm)
            db.flush()
            for name,data in [('configuration',configs[arm]),('profiles',profiles)]:
                trial.write(folder/(name+'.json'),data)
                files.append(folder/(name+'.json'))
            manifests[arm] = {'release_id':release.id,'digest':snapshot['digest'],
                              'model_spec':snapshot['model_spec']}
        db.commit()
    manifest = {'nodes':NODES,'cases':cases,
                'files':{str(p.relative_to(ROOT)):trial.hash_file(p) for p in files},
                'scope':'Same runtime, products, historical prefix and model. D replaces sales consultation only. Lifecycle uses customer messages only.',
                'review':'Check departure meaning, unsupported return and room-charge applicability first. Grade style separately.'}
    for arm,data in manifests.items():
        trial.write(OUT/arm/'manifest.json',{**manifest,**data})
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['check','freeze','node','life','settle'])
    parser.add_argument('--case',type=int,choices=list(NODES))
    parser.add_argument('--arm',choices=['C','D'],default='D')
    parser.add_argument('--turns',type=int,default=1)
    a=parser.parse_args()
    if a.action in ('check','freeze'):
        prepare(a.action=='freeze')
    elif a.action=='settle':
        settle(OUT,ROOT/'private/real-acceptance.db')
    else:
        if not a.case or (OUT/'settlement.json').exists():
            raise ValueError('An open trial and source case are required')
        trial.OUT,trial.URL=OUT,URL
        trial.verify()
        if a.action=='node':
            asyncio.run(trial.node(SimpleNamespace(case=a.case,turn=NODES[a.case],arm=a.arm,repeat=1),
                                   batch_ceiling=CAP))
        else:
            lifecycle.OUT,lifecycle.URL=OUT/a.arm,URL
            asyncio.run(lifecycle.run(SimpleNamespace(case=a.case,turns=a.turns,arm='B',repeat=1)))
