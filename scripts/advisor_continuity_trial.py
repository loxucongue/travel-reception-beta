"""One final small calibration inside the settled sales envelope, never a new grant."""
import argparse
import asyncio
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from beta.budget import reserve
from beta.catalog_release import compile_catalog_release
from beta.db import Base, Record, factory, put
from scripts import consultation_trial_20261212 as existing
from scripts import advisor_readiness_20261212 as readiness
from scripts.rehearsal_environment import environment
from scripts.settle_lifecycle_20261211 import settle

ROOT=existing.ROOT
PRIVATE=existing.PRIVATE
read,write=existing.read,existing.write
WORK=PRIVATE/'advisor-continuity-20261212'
BATCH=WORK/'3'
URL='sqlite:///'+(BATCH/'replays.db').as_posix()
CAP=1.06
CASES=['870-5','1908-3','1535-3','870-4','1674-6']


def candidate():
    graph=readiness.candidate(readiness.read('catalog.json'))
    cfg=readiness.read('configuration.json')
    cfg['name']='同一位顧問 · 接續演練'
    cfg['skills']['contact']['instructions']="""用「我」接續眼前的服務，無需介紹內部分工。先讓客人得到幫助，例如給出一段方便轉給朋友的費用差異。客人想要更完整的資料或需要個別核價時，依模式和前文決定是否值得邀請。願意留在這裡也能繼續答疑。原平台不主動邀請；英文顧問先在原地協助，客人希望接收完整資料且願意繼續才問接收方式。換語言沿用模式。
用 present 的 contact_invitation 或 reply.invitation 記錄實際邀請。已邀過而客人未接話，專心處理新問題。沉默或商量不代表拒絕，也不是再問一次的理由。只想原地聊與拒絕一切主動聯絡分開記。
用 update_communication 依原話分清渠道偏好、同意站外聯絡、資料收到與拒聯。圖片未核實就先確認收件，不假定內容。客人同意接續且已給資料時，答完能答的，用 handoff 提交內部未決事項。客人明確要求真人時可直接交接。對客仍用第一人稱，說清我接著要核對什麼；不虛構已加、已傳或處理時限。明確答應才用 commitment 摘錄已提交原句，提議不建待辦。"""
    cfg['skills']['reengagement']['instructions']="""先看未決問題、最新更正、未兌現事項、已展示主題和許可。只挑一件有新幫助的事，例如尚未解釋的差異、有資料的另一種安排或沒看過的相關照片。需要澄清時讓對方容易回應。客人尚未決定的偏好不必再追問；沒有新增價值或想保留空間就 wait。"""
    cfg['skills']['pricing']['instructions']=cfg['skills']['pricing']['instructions'].replace('offer an advisor quote','offer to check the quote')
    return cfg,graph


def balance():
    auth=read(existing.AUTH)
    if (auth['amount_cny']!=120 or auth['stages']!=[10,15,15,50,30] or auth['parent_cap_cny']!=200
            or sum(auth['previous_settlements_cny'].values())+120>200):
        raise ValueError('Changed authorization')
    start=auth['master_start_cny']
    costs=[0.,0.,0.]
    for base,n in [('source-reply',1),('source-reply',2),('source-reply',3),('continuity',3),('guest-focus',3)]:
        folder=PRIVATE/(base+'-20261212')/str(n)
        receipt=read(folder/'settlement.json')
        if receipt['status']!='settled_allocation' or receipt['authorization']!=existing.AUTH.name or Path(receipt['child_ledger'])!=folder/'replays.db':
            raise ValueError('Verify prior settlement')
        costs[n-1]+=receipt['cost_and_reservations_cny']
    if any(x<0 or x>cap for x,cap in zip(costs,auth['stages'])) or costs[2]+CAP>15:
        raise ValueError('Sales stage allowance insufficient')
    return auth,start+sum(costs),costs


def prepare():
    cfg,graph=candidate()
    WORK.mkdir(exist_ok=True)
    write(WORK/'configuration.json',cfg)
    write(WORK/'catalog.json',graph)
    print('Trial',compile_catalog_release(cfg,graph,trial=True)['digest'])


def init(repair=False):
    auth,start,costs=balance()
    if repair:
        if (BATCH/'settlement.json').exists():
            raise ValueError('Closed')
        allocation=read(BATCH/'allocation.json')
        if allocation['amount_cny']!=CAP or abs(allocation['master_start_cny']-start)>1e-7:
            raise ValueError('Verify original allocation')
        with factory(URL)[1]() as db:
            used=db.get(Record,'model-budget').payload
            if not used['approved'] or used['limit_cny']!=CAP or used['reserved_cny']>0.56:
                raise ValueError('No room for isolated correction')
        start+=CAP
    sessions=environment()
    if hashlib.sha256(os.environ['BETA_TEST_MODEL_KEY'].encode()).hexdigest()!=auth['key_sha256']:
        raise ValueError('Unexpected credential')
    with sessions() as db:
        ledger=db.get(Record,'model-budget').payload
        if abs(ledger['reserved_cny']-start)>1e-7 or read(PRIVATE/auth['parent_authorization'])['authorization'] not in ledger['authorizations']:
            raise ValueError('Reconcile ledger')
    cfg,graph=candidate()
    if cfg!=read(WORK/'configuration.json') or graph!=read(WORK/'catalog.json'):
        raise ValueError('Rebuild the candidate first')
    control=existing.check_source()
    profiles=read(existing.SOURCE/'profiles.json')
    for v in profiles.values():
        if (v['model'],v['key_env'],v['base_url'])!=('deepseek-flash','BETA_TEST_MODEL_KEY','https://api.deepseek.com'):
            raise ValueError('Unexpected profile')
        v['cumulative_task_ceiling_cny']=CAP
    os.environ['MODEL_PROFILES']=__import__('json').dumps(profiles)
    snap=compile_catalog_release(cfg,graph,trial=True)
    if snap['model_spec']!=control['model_spec']:
        raise ValueError('Unexpected Flash configuration')
    cases=[case for case in control['cases'] if case['privacy_review']=='reviewed' and 'timeline' in case and
           any(key.startswith(str(case['source_conversation_id'])+'-') for key in CASES)]
    if {c['source_conversation_id'] for c in cases}!={int(key.split('-')[0]) for key in CASES}:
        raise ValueError('Missing reviewed nodes')
    if not repair:
        BATCH.mkdir()
        id=reserve({'model':'deepseek-flash-consultation-allocation','cumulative_task_ceiling_cny':start+CAP},CAP)
        allocation={'master_reservation_id':id,'master_start_cny':start,'stage':3,'amount_cny':CAP,'scope':auth['scope'],
                    'prior_stage_costs':costs,'authorization':existing.AUTH.name}
        write(BATCH/'allocation.json',allocation)
    engine,child=factory(URL)
    Base.metadata.create_all(engine)
    with child() as db:
        if not repair:
            put(db,'budget',dict(approved=True,limit_cny=CAP,reserved_cny=0,authorizations=[allocation]),id='model-budget')
        release=put(db,'release',snap,owner='advisor-calibration')
        db.commit()
    folder=BATCH/('repair' if repair else 'advisor')
    if folder.exists():
        raise ValueError('Preserve prior run')
    target=folder/'D'
    target.mkdir(parents=True)
    write(target/'configuration.json',cfg)
    write(target/'catalog.json',graph)
    write(folder/'cases.json',cases)
    for location in (folder,target):
        write(location/'profiles.json',profiles)
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),Path(existing.__file__),Path(existing.trial.__file__),
           ROOT/'scripts/replay_integrity.py',ROOT/'scripts/rehearsal_environment.py',folder/'cases.json',
           existing.AUTH,BATCH/'allocation.json',folder/'profiles.json',*target.glob('*.json')]
    manifest=dict(cases=cases,release_id=release.id,digest=snap['digest'],model_spec=snap['model_spec'],
                  files={str(f.relative_to(ROOT)):existing.trial.hash_file(f) for f in files})
    for location in (target,folder):
        write(location/'manifest.json',manifest)
    print('Existing allocation' if repair else 'Reserved',CAP,'prior',costs,'candidate',snap['digest'])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['prepare','init','settle','freeze-repair','run-repair',*CASES])
    args=parser.parse_args()
    if args.action=='prepare':
        prepare()
    elif args.action=='init':
        init()
    elif args.action=='freeze-repair':
        init(True)
    elif args.action=='settle':
        print(settle(BATCH,PRIVATE/'real-acceptance.db'))
    else:
        if (BATCH/'settlement.json').exists():
            raise ValueError('Closed')
        environment()
        if hashlib.sha256(os.environ['BETA_TEST_MODEL_KEY'].encode()).hexdigest()!=read(existing.AUTH)['key_sha256']:
            raise ValueError('Unexpected credential')
        if args.action=='run-repair':
            existing.CAPS[2]=CAP
            asyncio.run(existing.execute(SimpleNamespace(ids=['1535-3'],stage=3,repeat=[1],version='repair'),BATCH/'repair',URL))
            raise SystemExit
        existing.CAPS[2]=CAP
        asyncio.run(existing.execute(SimpleNamespace(ids=[args.action],stage=3,repeat=[1],version='advisor'),BATCH/'advisor',URL))
