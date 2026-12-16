"""A single increment for development replays. No held-out cases or live adapters."""
import argparse
import asyncio
import json
import os
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import text
from beta.catalog_release import compile_catalog_release
from beta.config import digest
from beta.catalog import Catalog
from beta.db import Base, Record, factory, put
from scripts.advisor_transfer_trial import MASTER, previous, sessions, read, write, freeze_rehearsal, settle
from scripts import advisor_transfer_trial as prior
from scripts import causal_replay_20261209 as replay
from scripts.tibet_advisor_20261216 import proof

ROOT = MASTER.parent.parent
BASE = prior.WORK/'delivery/candidate.json'
PIN = '0d471e6a67c815b90eff64c48d171ef85f52300d1a8df57bbfec60519f03f7f9'
TASK = 'advisor-integrity-20261216'
WORK = MASTER.parent/TASK
AUTH = MASTER.parent/(TASK+'.json')
URL = 'sqlite:///'+(WORK/'replays.db').as_posix()
FIXTURES = ROOT/'seed/advisor-checkpoints-20261216.json'
WINTER = ROOT/'seed/advisor-winter-consult-20261216.json'
SELECTED = MASTER.parent/'lifecycle-20261211/selected-reviewed.json'
LIMIT = 30
EXPECTED = {1495,1813,870,1908,1535,379,742,959,1468,1658,1276,1472,1501,1727,1781,
            1674,1979,1258,1594,1093}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def hashed(path):
    return sha256(path.read_bytes()).hexdigest()


def cases():
    require(hashed(SELECTED)=='2ffd1dd38f8d17400b20c7134856a78f8ea6caec86e704a82d6f3c656cbaac6d',
            'Review the redacted data selection')
    rows = [c for c in read(SELECTED)['cases'] if c.get('held_out') is False
            and c.get('group')=='calibration' and c.get('privacy_review')=='reviewed']
    require(len(rows)==len(EXPECTED) and {c['source_conversation_id'] for c in rows}==EXPECTED,
            'Development data only')
    for case in rows:
        # Preserve the market used by the preceding explicitly scoped experiment.
        if case['source_conversation_id'] in (1276,1535):
            case['simulation_market']='tw'
    start=datetime(2026,12,16,3,tzinfo=timezone.utc)
    for offset,(mode,goal,*messages) in enumerate(read(FIXTURES),1):
        number=90000+offset
        rows.append(dict(id=f'synthetic-{number}',source_conversation_id=number,
            review_focus=goal, group='synthetic', origin='designed', mode=mode,
            turns=messages, timeline=[], held_out=False, privacy_review='synthetic',
            turn_times=[(start+timedelta(minutes=k)).isoformat() for k in range(len(messages))]))
    for case in rows:
        require(case['turns'] and len(case['turns'])==len(case['turn_times'])
                and sorted(case['turn_times'])==case['turn_times'], 'Check turn ordering')
    return rows


def budget(db):
    return db.get(Record, 'model-budget')


def allocate():
    previous.private_key()
    previous.check_balance(LIMIT)
    cases()
    receipt = read(prior.FOLDER/'settlement.json')
    last = read(prior.AUTH)
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        ledger=budget(db)
        b=ledger.payload
        paid=db.get(Record,read(prior.FOLDER/'allocation.json')['master_reservation_id']).payload
        # Keep all prior upper bounds including the unconfirmed connection timeout.
        require(b['approved'] and b['authorizations'][-1]==last and receipt['authorization']==prior.AUTH.name
                and paid['status']=='settled_allocation' and paid['model']==prior.TASK
                and paid['charged_cny']==receipt['cost_and_reservations_cny']
                and paid['child_ledger']==str(prior.FOLDER/'replays.db')
                and 0<=receipt['known_cost_cny']<=paid['charged_cny']<=last['task_cap_cny']
                and abs(b['reserved_cny']-last['spent_at_start']-paid['charged_cny'])<1e-6
                and b['reserved_cny']+45<=b['limit_cny']
                and not any(a.get('id')==TASK for a in b['authorizations'])
                and not WORK.exists() and not AUTH.exists(), 'Check prior authorization and all holds')
        auth=dict(id=TASK,task_cap_cny=LIMIT,additional_cny=LIMIT,spent_at_start=b['reserved_cny'],
                  previous_limit_cny=b['limit_cny'],authorized_at=datetime.now(timezone.utc).isoformat(),
                  scope='Flash development journeys and verification only. Previous 45 CNY holdout excluded.')
        WORK.mkdir(exist_ok=False)
        hold=put(db,'cost',dict(model=TASK,status='reserved',reserved_cny=LIMIT,phase='flash'))
        info=dict(master_reservation_id=hold.id, master_start_cny=b['reserved_cny'],
                  amount_cny=LIMIT,authorization=AUTH.name,scope=auth['scope'])
        ledger.payload=dict(b,limit_cny=b['limit_cny']+LIMIT,reserved_cny=b['reserved_cny']+LIMIT,
                            authorizations=[*b['authorizations'],auth])
        write(AUTH,auth)
        write(WORK/'allocation.json',info)
        db.commit()
    engine, child=factory(URL)
    Base.metadata.create_all(engine)
    with child.begin() as db:
        put(db,'budget',dict(approved=True,limit_cny=LIMIT,reserved_cny=0,authorizations=[info]),id='model-budget')
    print('New incremental cap',LIMIT,'previous charged and held',auth['spent_at_start'])


def spent():
    with factory(URL)[1]() as db:
        return budget(db).payload['reserved_cny']


def check_open():
    info=read(WORK/'allocation.json')
    auth=read(AUTH)
    with sessions()() as db:
        b=budget(db).payload
        reserve=db.get(Record,info['master_reservation_id']).payload
        require(b['approved'] and auth==b['authorizations'][-1] and auth['id']==TASK
                and reserve['model']==TASK and reserve['status']=='reserved'
                and reserve['reserved_cny']==auth['task_cap_cny']==info['amount_cny']==LIMIT
                and b['reserved_cny']+45<=b['limit_cny'], 'Not an active development reservation')
    with factory(URL)[1]() as db:
        b=budget(db).payload
        require(b['approved'] and b['limit_cny']==LIMIT and b['authorizations']==[info]
                and not (WORK/'settlement.json').exists(), 'Closed or invalid allocation')


def amend_winter(graph):
    rule, = [item for item in graph['rules'] if item['id']=='winter-sales' and item['kind']=='method']
    patch=read(WINTER)
    old=rule['value']
    intro, _, suffix=old.partition('给出值得继续的帮助后')
    _, _, focus=suffix.partition('沉默先看')
    keep, _, rest=focus.partition('有人数或时间时')
    _, _, pictures=rest.partition('客人想看住宿时')
    visual, _, conflict=pictures.partition('需要核价时')
    require(all([intro,keep,visual]) and '再用 handoff' in conflict, 'Verify winter service policy')
    rule['value']=(intro+patch['service']+'\n沉默先看'+keep+'客人想看住宿时'+visual+
                   patch['ask']+'\n'+patch['review'])
    rule['evidence'].append(proof(WINTER,'service,ask,review'))


def compile_candidate():
    from scripts.advisor_consult_revision import apply
    parent=read(BASE)
    require(parent['digest']==PIN==digest({k:v for k,v in parent.items() if k!='digest'})
            and parent['trial_only'], 'Unexpected source')
    config=parent['config']
    config['name']='完整接待复核 · 12 月 16 日'
    apply(config)
    platform=config['modes']['platform']
    require(not platform['proactive_contact'],'Platform mode must stay on-channel')
    if 'contact' not in platform['core_skills']:
        platform['core_skills'].append('contact')
    graph=parent['catalog']
    amend_winter(graph)
    from scripts.advisor_consult_revision import SOURCE
    updates = read(SOURCE)
    tibet, = [r for r in graph['rules'] if r['id']=='tibet-sales-advisor']
    for key,old_text in (
        ('tibet_room','單人報價或接受拼房時說明未拼成才涉及的房差，單人不等於必須單住。'),
        ('tibet_quote','再同輪以 quote 核價、present(kind=reply, ids=[本線], quote_source_id) 交付。'),
        ('tibet_invite','要和別人商量時，可替他省去分張轉圖的麻煩，適合且允許時順勢邀聯一次。已提過就留空間。')):
        require(tibet['value'].count(old_text)==1, 'Reconcile scoped advice')
        tibet['value']=tibet['value'].replace(old_text,updates[key])
        tibet['evidence'].append(proof(SOURCE,key))
    profiles=read(prior.TRIAL/'profiles.json')
    profiles['flash_quality']['cumulative_task_ceiling_cny']=LIMIT
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    candidate=compile_catalog_release(config,graph,trial=True)
    old=read(BASE)
    require(candidate['trial_only'] and candidate['model_spec']==old['model_spec']
            and candidate['model_spec']['model']=='deepseek-flash'
            and all(candidate['config'][k]==old['config'][k] for k in ('tools','policy','direct_text_approvals'))
            and all(candidate['catalog'][k]==v for k,v in old['catalog'].items() if k!='rules')
            and candidate['catalog']['rules']==Catalog.model_validate(graph).model_dump(mode='json')['rules'], 'Unexpected scope, model or price change')
    return candidate


def freeze(folder):
    check_open()
    require(not folder.exists(), 'Preserve existing cohort')
    snap=compile_candidate()
    extra=[Path(__file__).resolve(),WINTER,BASE,FIXTURES,ROOT/'scripts/advisor_consult_revision.py',
           ROOT/'seed/advisor-consult-20261216.json']
    freeze_rehearsal(WORK,folder.name,cases(),snap,LIMIT,AUTH,TASK,extra)
    write(folder/'candidate.json',snap)
    # Preserve source as executed, so later fixes cannot rewrite the experiment.
    for name, expected in read(folder/'manifest.json')['files'].items():
        p=ROOT/name
        if not p.is_relative_to(MASTER.parent):
            copy=folder/'frozen-source'/name
            copy.parent.mkdir(parents=True,exist_ok=True)
            copy.write_bytes(p.read_bytes())
            require(hashed(copy)==expected,'Freeze changed during preparation')


def verify(folder):
    manifest=read(folder/'manifest.json')
    snap=read(folder/'candidate.json')
    require(manifest==read(folder/'D/manifest.json') and manifest['cases']==cases()
            and manifest['digest']==snap['digest'] and snap==compile_candidate(), 'Experiment changed')
    for name, expected in manifest['files'].items():
        require(hashed(ROOT/name)==expected,'Inputs changed: '+name)
    return snap


async def run(folder, ids, repeat, observe):
    check_open()
    snap=verify(folder)
    previous.private_key()
    replay.OUT,replay.URL=folder/'D', URL
    os.environ['DATABASE_URL']=URL
    os.environ['MODEL_PROFILES']=(folder/'profiles.json').read_text('utf8')
    cohort={c['source_conversation_id']:c for c in cases()}
    require(ids and len(set(ids))==len(ids) and set(ids)<=cohort.keys()
            and all(not (replay.OUT/f'{i}-B-{repeat}.json').exists() for i in ids),
            'Only new, listed development exercises')
    require(observe or all(cohort[i]['group']=='synthetic' for i in ids),
            'Historical cases need full tail observation')
    with factory(URL)[1]() as db:
        release=db.get(Record,read(folder/'manifest.json')['release_id'])
        require(release.payload==snap and release.owner==TASK,'Release mismatch')
    pool=asyncio.Semaphore(2)

    async def play(cid):
        async with pool:
            case=cohort[cid]
            estimate=0.80 if case['group']=='synthetic' else 0.65+0.12*len(case['turns'])
            if spent()+estimate>LIMIT:
                print('Not started due to remaining budget', cid, flush=True)
                return
            await replay.run(SimpleNamespace(case=cid,arm='B',repeat=repeat,
                                             turns=len(case['turns']),observe_silence=observe))
            data=read(replay.OUT/f'{cid}-B-{repeat}.json')
            require(not any(r.get('metrics',{}).get('sent') or any(
                    op['result'].get('sent') or op['result'].get('delivery_confirmed')
                    for op in r.get('tool_evidence',[])) for r in data['dialogue']), 'Not a rehearsal')
            print('End',cid,'complete',data.get('customer_tape_complete',False),
                  'tail',data.get('tail',{}).get('events'), 'ledger', round(spent(),6),flush=True)

    results=await asyncio.gather(*(play(cid) for cid in ids),return_exceptions=True)
    for result in results:
        if isinstance(result,BaseException):
            raise result


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('action',choices=['allocate','freeze','verify','run','close'])
    cli.add_argument('ids',nargs='*',type=int)
    cli.add_argument('--batch',choices=['a','b','c','d','e'],default='a')
    cli.add_argument('--repeat',type=int,choices=[1,2,3],default=1)
    cli.add_argument('--no-tail',action='store_true')
    args=cli.parse_args()
    dest=WORK/args.batch
    if args.action=='allocate':
        allocate()
    elif args.action=='freeze':
        freeze(dest)
    elif args.action=='verify':
        print(verify(dest)['digest'])
    elif args.action=='run':
        asyncio.run(run(dest,args.ids,args.repeat,not args.no_tail))
    else:
        check_open()
        print(settle(WORK,MASTER,reason='Development evidence preserved; no holdout used'))
