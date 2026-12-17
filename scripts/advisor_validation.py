"""Controlled Flash rehearsals. No live channels, acceptance data or default release writes."""
import argparse
import asyncio
import json
import os
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from beta.db import Record, factory
from scripts import advisor_quality_cycle as old
from scripts import causal_replay_20261209 as replay
from scripts.advisor_quality_cycle import ROOT, MASTER, read, write, require, hashed, digest
from scripts.advisor_replay_matrix import code_fingerprint
from scripts import advisor_validation_ledger as funds
from scripts.advisor_validation_ledger import AUTH, WORK, STAGES as CAPS, TASK, url

BASELINE = (1674, 870, 1813, 1908)
HISTORY = BASELINE + (1535, 1276, 1468, 1658, 1979, 1594)
F = old.WORK/'offline-f'
F_CODE = '205acc2197547b2ae5b5ec5bed80b37f946832e436c3a0f3868b62f4a0736bd1'
F_CONFIG = '30974dd32c79996f422a89c7eb0446ad96537fc799ae5af99cb175289712a659'
F_SNAP = F/'candidate.json'


def runtime():
    hashes = {f.relative_to(ROOT).as_posix(): hashed(f) for f in sorted((ROOT/'beta').rglob('*.py'))}
    return sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def select(rows, numbers):
    index = {c['source_conversation_id']: c for c in rows}
    require(len(index) == len(rows) and len(set(numbers)) == len(numbers), 'Duplicate development cases')
    cases = [index[i] for i in numbers]
    require(all(c['turns'] and c['held_out'] is False
                and (c['group'], c['privacy_review']) in {('synthetic','synthetic'),('calibration','reviewed')}
                and len(c['turns']) == len(c['turn_times']) and sorted(c['turn_times']) == c['turn_times']
                for c in cases), 'Incomplete, unexpected or protected sample')
    return cases


def experiment(stage):
    snap = read(F_SNAP)
    require(snap['trial_only'] and snap['digest'] == F_CONFIG ==
            digest({k:v for k,v in snap.items() if k != 'digest'}), 'Check F')
    rows = old.cases()
    require(sum(len(c['turns']) for c in select(rows, HISTORY)) == 55, 'Historical cases changed')
    if stage == 'baseline':
        require(runtime() == F_CODE and snap == old.compile_candidate(), 'F runtime or snapshot drift')
        return snap, select(rows, BASELINE), []
    from scripts import advisor_validation_revision as revision
    profiles = read(WORK/'baseline/f2/profiles.json')
    funds.check_profile(profiles['flash_quality'])
    profiles['flash_quality']['cumulative_task_ceiling_cny'] = CAPS[stage]
    os.environ['MODEL_PROFILES'] = json.dumps(profiles)
    return revision.prepare('sales' if stage==funds.INTEGRATED else stage, snap, rows)


def release(stage):
    snap, cases, extra = experiment(stage)
    require(snap['trial_only'] and snap['model_spec'] == read(F_SNAP)['model_spec'], 'Wrong model')
    require(all(c['source_conversation_id'] in HISTORY or c['group'] == 'synthetic' for c in cases),
            'Only declared development inputs')
    return snap, cases, extra


def authorize_stage(stage):
    release(stage)
    if stage=='repair':
        from scripts.advisor_response_check import check_clearance
        check_clearance()
    if stage == funds.INTEGRATED:
        decision = read(WORK/'repair/decision.json')
        require(decision['expand'] is False and decision['unresolved_critical']
                and decision['review_sha256']==hashed(WORK/'repair/reviews.json'),
                'Reconcile previous failed review first')
    elif stage != 'baseline':
        from scripts.advisor_validation_review import require_pass
        require_pass(stage)
    funds.allocate(stage)


def freeze(stage, folder):
    funds.audit(stage)
    snap, cases, extras = release(stage)
    require(not folder.exists(), 'Never overwrite an attempt')
    files = [Path(f).resolve() for f in (__file__, old.__file__, funds.__file__, F_SNAP, *extras)]
    if stage == funds.INTEGRATED:
        files.append(WORK/'combined.json')
    old.freeze_rehearsal(folder.parent, folder.name, cases, snap, CAPS[stage], AUTH, TASK, files)
    write(folder/'candidate.json', snap)
    for name, fingerprint in read(folder/'manifest.json')['files'].items():
        src = ROOT / name
        require(src.resolve().is_relative_to(ROOT), 'Unexpected source')
        if src.is_relative_to(MASTER.parent):
            continue
        copy = folder/'frozen-source'/name
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(src.read_bytes())
        require(hashed(copy) == fingerprint, 'Changed file')
    verify(stage, folder)


def verify(stage, folder):
    manifest = read(folder/'manifest.json')
    snap, cases, _ = release(stage)
    require(manifest == read(folder/'D/manifest.json') and manifest['cases'] == cases
            and manifest['digest'] == snap['digest'] and snap == read(folder/'candidate.json')
            and code_fingerprint(folder, manifest) == runtime(), 'Snapshot or runtime changed')
    for name, fingerprint in manifest['files'].items():
        require(hashed(ROOT/name) == fingerprint, 'Input changed: ' + name)
    profile = read(folder/'D/profiles.json')['flash_quality']
    funds.check_profile(profile)
    require(profile['cumulative_task_ceiling_cny'] == CAPS[stage]
            and read(folder/'profiles.json') == {'flash_quality':profile}, 'Unexpected budget or profile')
    with factory(url(stage))[1]() as db:
        rel = db.get(Record, manifest['release_id'])
        require(rel.payload == snap and rel.owner == TASK, 'Invalid release')
    return cases


def validate_requests(folder, cases, ids, repeat):
    require(ids and len(set(ids)) == len(ids) and set(ids) <= cases.keys(), 'Unexpected case ID')
    for cid in ids:
        path = folder/'D'/f'{cid}-B-{repeat}.json'
        require(not path.exists() and not (path.parent/'requests'/path.stem).exists(), 'Preserve attempt')
        if repeat > 1:
            require(read(path.parent/f'{cid}-B-{repeat-1}.json').get('failure'), 'No sampling for best answer')


async def run(stage, folder, ids, repeat):
    funds.audit(stage)
    cases = {c['source_conversation_id']: c for c in verify(stage, folder)}
    validate_requests(folder, cases, ids, repeat)
    if stage==funds.INTEGRATED:
        from scripts.advisor_validation_revision import PAIRS, SALES
        from scripts.advisor_validation_review import reviews_for,stage_gate
        if not set(ids)<=set(BASELINE+PAIRS):
            reviewed = reviews_for(stage)
            required = BASELINE+PAIRS
            if set(ids).intersection(HISTORY[len(BASELINE):]):
                required += SALES
            approved=stage_gate(stage,reviewed,required)
            require(all(row['path'].parent==folder/'D' for row in approved.values()), 'Different trial')

    if stage=='repair':
        from scripts.advisor_response_check import check_clearance
        check_clearance()
    old.previous.private_key()
    replay.OUT, replay.URL = folder/'D', url(stage)
    replay.configure()
    require(os.environ['DATABASE_URL'] == url(stage) and json.loads(os.environ['MODEL_PROFILES'])
            == read(folder/'profiles.json'), 'Refusing to access another cost ledger')
    pool = asyncio.Semaphore(2)

    async def play(cid):
        async with pool:
            await replay.run(SimpleNamespace(case=cid, arm='B', repeat=repeat, turns=len(cases[cid]['turns']),
                                             observe_silence=True))
            data = read(replay.OUT/f'{cid}-B-{repeat}.json')
            require(not any(r.get('metrics',{}).get('sent') or any(
                op['result'].get('sent') or op['result'].get('delivery_confirmed')
                for op in r.get('tool_evidence',[])) for r in data['dialogue']), 'Not a rehearsal')
            print('End',cid,'tail',data.get('tail',{}).get('events'),'ledger',round(funds.audit(stage),6),
                  'complete',data.get('customer_tape_complete',False),flush=True)

    results = await asyncio.gather(*(play(cid) for cid in ids), return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['preflight','allocate','freeze','verify','run','close','cost'])
    parser.add_argument('stage', choices=list(CAPS))
    parser.add_argument('ids', type=int, nargs='*')
    parser.add_argument('--batch', default='f')
    parser.add_argument('--repeat', type=int, choices=[1,2,3], default=1)
    parser.add_argument('--reason')
    args = parser.parse_args()
    require(args.batch.isascii() and args.batch.isalnum() and args.batch.islower(), 'Invalid batch name')
    stage = args.stage
    folder = WORK/stage/args.batch
    if args.action == 'preflight':
        snapshot, selected, _ = release(stage)
        print(snapshot['digest'], runtime(), len(selected), sum(len(c['turns']) for c in selected))
        return
    if args.action == 'cost':
        print(stage, funds.child_cost(stage))
        return
    with funds.exclusive(stage):
        if args.action == 'allocate':
            authorize_stage(stage)
        elif args.action == 'freeze':
            freeze(stage, folder)
        elif args.action == 'verify':
            print(len(verify(stage, folder)), 'verified')
        elif args.action == 'run':
            asyncio.run(run(stage, folder, args.ids, args.repeat))
        elif args.action == 'close':
            require(args.reason and args.reason.strip(), 'A conclusion is required')
            funds.close(stage, args.reason)


if __name__ == '__main__':
    main()
