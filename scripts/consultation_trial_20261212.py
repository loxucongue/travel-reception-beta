"""Isolated Flash comparisons with fixed inputs, code and per-stage accounting."""
import argparse
import asyncio
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

from beta.budget import reserve
from beta.catalog_release import compile_catalog_release
from beta.db import Base, Record, factory, put
from scripts import advisor_trial_20261211 as trial, causal_replay_20261209 as replay
from scripts.rehearsal_environment import environment
from scripts.settle_lifecycle_20261211 import settle

ROOT = trial.ROOT
PRIVATE = ROOT/'private'
SOURCE = PRIVATE/'chat-quality-20261212/card/D'
AUTH = PRIVATE/'source-reply-budget-20261212.json'
BASE = PRIVATE/'source-reply-20261212'
CAPS = [10, 15, 15, 50, 30]
NODES = [(1495,4),(1674,6),(870,3),(870,4),(870,5),(1535,3),(1276,2),(1908,3)]
read, write = trial.read, trial.write


def check_source():
    original = read(SOURCE/'manifest.json')
    for f in [SOURCE/'configuration.json', SOURCE/'catalog.json', SOURCE/'profiles.json',
              SOURCE.parents[1]/'cases.json']:
        if trial.hash_file(f) != original['files'][str(f.relative_to(ROOT))]:
            raise ValueError('Changed input '+f.name)
    return original


def sales_repair_limit(auth):
    # This is a final sub-allocation inside the original sales stage, not a new grant.
    total=0
    for root in (BASE,PRIVATE/'continuity-20261212'):
        receipt=read(root/'3/settlement.json')
        if (receipt['authorization']!=AUTH.name or receipt['status']!='settled_allocation'
                or Path(receipt['child_ledger'])!=root/'3/replays.db'
                or not 0<=receipt['cost_and_reservations_cny']<=CAPS[2]):
            raise ValueError('Verify both prior sales settlements')
        total+=receipt['cost_and_reservations_cny']
    if total+2.72>auth['stages'][2]:
        raise ValueError('Insufficient remaining sales allowance')
    return total,2.72


def allocate(stage, batch, url, sessions, *, continuity=False, guest=False):
    auth = read(AUTH)
    prior = sum(auth['previous_settlements_cny'].values())
    if (auth['stages'] != CAPS or auth['amount_cny'] != sum(CAPS) or
            prior + sum(CAPS) > auth['parent_cap_cny'] or auth['parent_cap_cny'] != 200):
        raise ValueError('Check grant')
    start = auth['master_start_cny']
    for i in range(1,stage):
        receipt = read(BASE/str(i)/'settlement.json')
        if receipt['authorization'] != AUTH.name or receipt['status'] != 'settled_allocation':
            raise ValueError('Outstanding allocation')
        start += receipt['cost_and_reservations_cny']
    cap = CAPS[stage-1]
    if guest:
        if continuity or stage!=3 or batch!=PRIVATE/'guest-focus-20261212'/'3':
            raise ValueError('Guest focus limited to sales subset')
        consumed,cap=sales_repair_limit(auth)
        start+=consumed
    elif continuity:
        if stage!=3 or batch!=PRIVATE/'continuity-20261212'/'3':
            raise ValueError('Repair limited to one sales retest')
        original=read(BASE/'3'/'settlement.json')
        if (original['authorization']!=AUTH.name or original['status']!='settled_allocation'
                or not 0<=original['cost_and_reservations_cny']<=cap-6):
            raise ValueError('Insufficient sales allowance or prior batch still open')
        start+=original['cost_and_reservations_cny']
        cap=6
    if stage >= 4:
        review = read(BASE/str(stage-1)/'review.json')
        if review.get('expand') is not True or not review.get('evidence'):
            raise ValueError('Stop at review gate')
    with sessions() as db:
        master = db.get(Record,'model-budget').payload
        if (abs(master['reserved_cny']-start)>1e-6 or
            read(PRIVATE/auth['parent_authorization'])['authorization'] not in master['authorizations']):
            raise ValueError('Reconcile original ledger')
        start = master['reserved_cny']
    batch.mkdir(parents=True)
    reservation = reserve({'model':'deepseek-flash-consultation-allocation',
                           'cumulative_task_ceiling_cny':start+cap}, cap)
    allocation = dict(authorization=AUTH.name, master_reservation_id=reservation, amount_cny=cap,
                      master_start_cny=start, stage=stage, scope=auth['scope'])
    write(batch/'allocation.json',allocation)
    engine, child = factory(url)
    Base.metadata.create_all(engine)
    with child() as db:
        put(db,'budget',dict(approved=True, reserved_cny=0,limit_cny=cap,
                            authorizations=[allocation]),id='model-budget')
        db.commit()


def freeze(stage, folder, url):
    original = check_source()
    cfg, graph = read(SOURCE/'configuration.json'), read(SOURCE/'catalog.json')
    from beta.chat_quality import consultation_candidate
    cfg = consultation_candidate(cfg)
    if stage>=3:
        from scripts.source_reply_sales import prepare_sales
        cfg=prepare_sales(cfg,graph)
    profiles = read(SOURCE/'profiles.json')
    for p in profiles.values():
        if (p['model'], p['key_env'], p['base_url']) != ('deepseek-flash','BETA_TEST_MODEL_KEY','https://api.deepseek.com'):
            raise ValueError('Check profile')
        p['cumulative_task_ceiling_cny'] = CAPS[stage-1]
    cases = [c for c in original['cases'] if c['privacy_review']=='reviewed' and 'timeline' in c]
    if stage >= 4:
        cases = read(BASE/f'cases-{stage}.json')
        if any(c['privacy_review'] != 'reviewed' for c in cases):
            raise ValueError('Unreviewed customer tape')
    target = folder/'D'
    target.mkdir(parents=True)
    for dest in [target,folder]:
        write(dest/'profiles.json',profiles)
    os.environ['MODEL_PROFILES'] = (target/'profiles.json').read_text('utf8')
    snap = compile_catalog_release(cfg,graph,trial=True)
    control = PRIVATE/'consultation-20261212/2/v1/D'
    for key, value in [('configuration',cfg),('catalog',graph)]:
        if stage>=3 and key=='configuration':
            continue
        f = control/(key+'.json')
        if read(f)!=value or trial.hash_file(f)!=read(control/'manifest.json')['files'][str(f.relative_to(ROOT))]:
            raise ValueError('Control facts or method changed')
    if snap['model_spec'] != original['model_spec']:
        raise ValueError('Changed comparison inputs')
    with factory(url)[1]() as db:
        release = put(db,'release',snap,owner='consultation-'+folder.name)
        db.flush()
        release_id = release.id
        db.commit()
    write(target/'configuration.json',cfg)
    write(target/'catalog.json',graph)
    write(folder/'cases.json',cases)
    files = [*sorted((ROOT/'beta').glob('*.py')),Path(__file__),Path(trial.__file__),Path(replay.__file__),
             ROOT/'scripts/replay_integrity.py', ROOT/'scripts/rehearsal_environment.py', AUTH,
             ROOT/'scripts/consultation_transcript.py',ROOT/'scripts/source_reply_sales.py',
             target/'configuration.json',target/'catalog.json',folder/'cases.json',
             target/'profiles.json',folder/'profiles.json', folder.parent/'allocation.json']
    manifest = dict(cases=cases, release_id=release_id, digest=snap['digest'], model_spec=snap['model_spec'],
                    files={str(p.relative_to(ROOT)):trial.hash_file(p) for p in files})
    for dest in [target,folder]:
        write(dest/'manifest.json',manifest)
    for p in files:
        if not p.is_relative_to(PRIVATE):
            f = folder/'frozen-source'/p.relative_to(ROOT)
            f.parent.mkdir(exist_ok=True,parents=True)
            f.write_bytes(p.read_bytes())
    print(stage, folder.name, snap['digest'])


async def execute(args,folder,url):
    trial.OUT, trial.URL = folder, url
    replay.OUT, replay.URL = folder/'D', url
    manifest = trial.verify()
    if manifest != read(replay.OUT/'manifest.json') or manifest['cases']!=read(folder/'cases.json'):
        raise ValueError('Manifest mismatch')
    if args.version=='transcript':
        from scripts.consultation_transcript import TranscriptProvider, verify_transcript
        trial.Provider = replay.Provider = TranscriptProvider
        trial.assert_wire_prefix = verify_transcript
    pool = asyncio.Semaphore(2)
    async def run(case,turn,repeat):
        async with pool:
            job = SimpleNamespace(case=case, turn=turn, turns=100, observe_silence=getattr(args,'observe_silence',False), arm='D' if turn else 'B',repeat=repeat)
            if turn:
                await trial.node(job,batch_ceiling=CAPS[args.stage-1])
            else:
                await replay.run(job)
    if not args.ids or len(set(args.ids)) != len(args.ids):
        raise ValueError('Select distinct cases')
    selected = []
    for ident in args.ids:
        case,_,turn = ident.partition('-')
        pair = (int(case),int(turn or '0'))
        if pair[1] and (args.stage>3 or pair not in NODES):
            raise ValueError('Unknown node')
        if pair[0] not in {c['source_conversation_id'] for c in manifest['cases']}:
            raise ValueError('Unknown tape')
        selected.append(pair)
    for repeat in args.repeat:
        await asyncio.gather(*(run(c,t,repeat) for c,t in selected))


if __name__ == '__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('stage',type=int,choices=range(1,6))
    cli.add_argument('action',choices=['allocate','freeze','run','settle'])
    cli.add_argument('version',nargs='?',default='v1')
    cli.add_argument('ids',nargs='*')
    cli.add_argument('--repeat',type=int,nargs='+',default=[1])
    cli.add_argument('--observe-silence', action='store_true', help='Observe scheduled work through the customer window on new continuous runs')
    group=cli.add_mutually_exclusive_group()
    group.add_argument('--continuity',action='store_true')
    group.add_argument('--guest',action='store_true')
    args=cli.parse_args()
    if not args.version.isalnum():
        raise ValueError('Bad version')
    batch=BASE/str(args.stage)
    if args.continuity or args.guest:
        versions=('guest',) if args.guest else ('sales','scope','guided')
        if (args.stage!=3 or args.version not in versions or
                set(args.ids)-{'870-5','870-3','870-4','1535-3','1908-3','870','1535'} or
                set(args.repeat)-{1,2,3} or len(args.repeat)!=len(set(args.repeat))):
            raise ValueError('Only the frozen sales subset may be repeated')
        batch=PRIVATE/('guest-focus-20261212' if args.guest else 'continuity-20261212')/'3'
        if args.action!='allocate':
            receipt=read(batch/'allocation.json')
            if receipt['amount_cny']!=(2.72 if args.guest else 6) or receipt['authorization']!=AUTH.name:
                raise ValueError('Missing sales sub-allocation')
            CAPS[2]=receipt['amount_cny']
    folder=batch/args.version
    url='sqlite:///'+(batch/'replays.db').as_posix()
    if (batch/'settlement.json').exists():
        raise ValueError('Closed stage')
    if args.action=='settle':
        print(settle(batch,PRIVATE/'real-acceptance.db'))
    else:
        sessions=environment()
        if hashlib.sha256(os.environ['BETA_TEST_MODEL_KEY'].encode()).hexdigest()!=read(AUTH)['key_sha256']:
            raise ValueError('Check trial credential')
        if args.action=='allocate':
            check_source()
            allocate(args.stage,batch,url,sessions,continuity=args.continuity,guest=args.guest)
        elif args.action=='freeze':
            freeze(args.stage,folder,url)
        else:
            asyncio.run(execute(args,folder,url))
