"""Final candidate lifecycles in the same existing, capped causal ledger."""
import argparse
import asyncio
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import causal_replay_20261209 as replay
from beta.catalog_release import compile_catalog_release
from beta.db import put

BASE = replay.OUT
OUT = BASE / 'qualified-replays'
CANDIDATE = BASE / 'candidate-qualified'


def initialize():
    if (OUT / 'manifest.json').exists(): raise ValueError('Already frozen')
    sessions = replay.configure()
    OUT.mkdir(exist_ok=True)
    (OUT / 'profiles.json').write_bytes((BASE / 'profiles.json').read_bytes())
    cfg = replay.read(CANDIDATE / 'configuration.json')
    cfg['provider'] = 'flash_quality'; cfg['policy']['max_output_tokens'] = 8192
    snapshot = compile_catalog_release(cfg, replay.read(CANDIDATE / 'catalog.json'), trial=True)
    with sessions() as db:
        release = put(db, 'release', snapshot, owner='qualified-replay'); db.commit(); rid = release.id
    manifest = replay.read(BASE / 'manifest.json')
    files = [*sorted((ROOT / 'beta').glob('*.py')), Path(__file__), Path(replay.__file__),
             CANDIDATE / 'catalog.json', CANDIDATE / 'configuration.json']
    manifest.update(release_id=rid, digest=snapshot['digest'], model_spec=snapshot['model_spec'],
        scope='Final qualification-linked candidate, same real customer tapes and low-effort Flash. Development regression, not held-out acceptance. Existing parent budget only.',
        files={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files})
    replay.write(OUT / 'manifest.json', manifest)
    print('Frozen final candidate; existing budget shared, no new authorization')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['init','run'])
    parser.add_argument('--case', type=int, choices=[1216,1270,1341], default=1341)
    parser.add_argument('--repeat', type=int, default=1)
    args = parser.parse_args()
    if args.action == 'init': initialize()
    else:
        replay.OUT = OUT
        args.arm = 'B'; args.turns = 30
        asyncio.run(replay.run(args))
