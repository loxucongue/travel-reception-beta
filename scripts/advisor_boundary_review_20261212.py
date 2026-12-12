"""A second frozen snapshot inside the same isolated ledger. No allocation."""
import argparse
import asyncio
import os
from types import SimpleNamespace
from pathlib import Path

from scripts.advisor_boundaries_20261212 import (
    trial, lifecycle, OUT, SOURCE, URL, ROOT, CAP, NODES, Record, factory, put,
    consultation_candidate, compile_catalog_release, environment)

REVIEW = OUT / 'review'


def freeze():
    if REVIEW.exists():
        raise ValueError('Preserve existing review')
    old = trial.read(OUT/'manifest.json')
    for name, digest in old['files'].items():
        path=ROOT/name
        if not path.is_relative_to(ROOT/'private'):
            path=OUT/'frozen-source'/name
        if trial.hash_file(path)!=digest:
            raise ValueError('Previous experiment is not reproducible')
    environment()
    profiles=(OUT/'profiles.json').read_text('utf8')
    os.environ['MODEL_PROFILES']=profiles
    config=consultation_candidate(trial.read(OUT/'C/configuration.json'))
    snapshot=compile_catalog_release(config,trial.read(SOURCE/'catalog.json'),trial=True)
    if snapshot['model_spec']!=trial.read(OUT/'D/manifest.json')['model_spec']:
        raise ValueError('Model changes outside scope')
    with factory(URL)[1]() as db:
        budget=db.get(Record,'model-budget').payload
        if not budget['approved'] or budget['limit_cny']!=CAP:
            raise ValueError('Original ledger must remain open')
        print('Remaining',round(CAP-budget['reserved_cny'],6))
        row=put(db,'release',snapshot,owner='boundaries-review')
        db.flush()
        release_id=row.id
        db.commit()
    target=REVIEW/'D'
    target.mkdir(parents=True)
    for folder in (REVIEW,target):
        (folder/'profiles.json').write_bytes((OUT/'profiles.json').read_bytes())
    trial.write(target/'configuration.json',config)
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),Path(trial.__file__),
           Path(lifecycle.__file__),ROOT/'scripts/replay_integrity.py',ROOT/'scripts/advisor_boundaries_20261212.py',
           REVIEW/'profiles.json',target/'profiles.json',target/'configuration.json',SOURCE/'catalog.json',
           OUT/'manifest.json']
    manifest={**old,'release_id':release_id,'digest':snapshot['digest'],'model_spec':snapshot['model_spec'],
              'files':{str(f.relative_to(ROOT)):trial.hash_file(f) for f in files},
              'scope':'Review after D. Updated scoped method and last presentation lookup together. No causal attribution to one change.'}
    for folder in (REVIEW,target):
        trial.write(folder/'manifest.json',manifest)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['freeze','node','life'])
    parser.add_argument('--case',type=int,choices=list(NODES))
    parser.add_argument('--turns',type=int,default=1)
    a=parser.parse_args()
    if (OUT/'settlement.json').exists():
        raise ValueError('Ledger is closed')
    if a.action=='freeze':
        freeze()
    elif a.action=='node':
        trial.OUT,trial.URL=REVIEW,URL
        asyncio.run(trial.node(SimpleNamespace(case=a.case,turn=NODES[a.case],arm='D',repeat=1),
                               batch_ceiling=CAP))
    else:
        lifecycle.OUT,lifecycle.URL=REVIEW/'D',URL
        asyncio.run(lifecycle.run(SimpleNamespace(case=a.case,turns=a.turns,arm='B',repeat=1)))
