"""Freeze a fresh attempt for reviewed corrections without a second allocation."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from scripts.tibet_flash_20261216 import (
    FOLDER, AUTH, CAP, TASK, PIN, METHOD, BASE, AUDIT, read, write, freeze_rehearsal,
    existing, build, factory, Record,
)


FIRST = 'bb35a0af8da42f3cfbe1fe38efbac231a4a7086b0c82faaae9fb9debbf57c05e'


def rehearsal(ids, stage='revision'):
    if stage not in ('revision','isolation'):
        raise ValueError('Unreviewed stage')
    revision=FOLDER/stage
    attempt=2 if stage=='revision' else 3
    url = 'sqlite:///' + (FOLDER / 'replays.db').as_posix()
    original = read(FOLDER / 'trial/manifest.json')
    cases = original['cases']
    if (original['digest'] != FIRST or read(AUTH)['id'] != TASK or
            read(FOLDER / 'allocation.json')['amount_cny'] != CAP or
            hashlib.sha256(json.dumps(cases,sort_keys=True,ensure_ascii=False).encode()).hexdigest() != PIN):
        raise ValueError('Review scope or test material changed')
    with factory(url)[1]() as db:
        budget = db.get(Record, 'model-budget').payload
        if (not budget['approved'] or budget['limit_cny'] != CAP or not 0 < budget['reserved_cny'] < CAP or
                budget['authorizations'] != [read(FOLDER/'allocation.json')] or (FOLDER/'settlement.json').exists()):
            raise ValueError('No open development reservation')
    if not ids:
        revised = build()
        if revised['digest'] == FIRST:
            raise ValueError('No change to assess')
        scripts = Path(__file__).resolve().parent
        freeze_rehearsal(FOLDER,stage,cases,revised,CAP,AUTH,TASK,[
            FOLDER/'trial/manifest.json', BASE/'candidate.json', METHOD, AUDIT, Path(__file__).resolve(),
            *(scripts/f'tibet_{s}_20261216.py' for s in ('flash','advisor','intros','service_images','fare_review'))])
        write(revision / 'candidate.json', revised)
        return
    if any((revision/'D'/f'{i}-B-{attempt}.json').exists() for i in ids):
        raise ValueError('Retain original attempts')
    existing.CAPS[2]=CAP
    opts=SimpleNamespace(ids=list(map(str,ids)),stage=3,repeat=[attempt],version='trial',observe_silence=True)
    asyncio.run(existing.execute(opts,revision,url))


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('ids',type=int,nargs='*',help='Freeze once if empty, otherwise use the reviewed selection')
    parser.add_argument('--stage',choices=['revision','isolation'],default='revision')
    args=parser.parse_args()
    rehearsal(args.ids,args.stage)
