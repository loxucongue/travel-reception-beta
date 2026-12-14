"""Pinned, isolated Flash service trials. Never change the active catalogue or contact a guest."""
import argparse
import asyncio
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import text
from beta.catalog_release import compile_catalog_release
from beta.config import digest
from beta.db import Base, Record, factory, put
from scripts.advisor_flash_20261213 import MASTER, existing, freeze_rehearsal, read, write
from scripts.winter_trial_20261213 import WORK, sessions
from scripts.settle_lifecycle_20261211 import settle

PRIOR = WORK / 'continuity' / 'localdays'
BASE = WORK / 'service-review'
KEY = 'service-review-20261214'
AUTH = MASTER.parent / (KEY + '.json')
LIMITS = {'pilot':10,'validation':40}
START = 691.26533808
PILOT = {940000,930003,1535,1674,870,1908}


def sales_candidate(config):
    """Replace sales methods only. Product rules and channel permissions stay pinned."""
    cfg=deepcopy(config)
    methods=cfg['scoped_methods']
    replacements={
        'sales_planning':(
            '先算客人要確認的那一段。用 update_trip 記下更正，保留「可以、約、最晚」的語意。'
            '上車、到達、當地行程結束、回到某地是四個時間點。行車時長若缺發車時刻，就沿用客人的假設。'
            '只需試算當地起訖時，直接用 present(kind=reply, local_span={start:假設的當地第一天, local_days:行程天數}) 算好並回覆。'
            '日曆只證明當地起訖。何時能回去取決於回到哪裡和實際交通，缺一項就把返程單列為待確認。'
            '例如「若週二抵達並開始四天行程，週五結束。您說週末要回，是希望那時候已經到哪裡呢？」'
            '檢查同一事件用 check_timing。調整方案用 revise_plan、check_plan 核對銜接、住宿與費用。'),
        'sales_consultation':(
            '像私訊一樣接上客人最新一句，先辨認這句有沒有新問題。客人主動去準備資料、按錯、致謝或只是點頭，'
            '簡短接住就可以讓他說下一句。例如「好呀，您慢慢來～」這樣一則就完整了。前面講過的資料和等待核實的事留在紀錄裡。'
            '有新疑問，就先解決這一點。顧慮還在時，選一個能幫他決定的取捨。比如長輩同行，說明幾晚不用搬行李，'
            '證件、適用性和體力各自留給實際條件判斷。用 stay_pattern 的 first_night 到 last_night 核對住宿。'
            '資訊足夠就先給答案。只問一件會改變當前建議的新問題，present.asked_for 記下問過的事。有具體幫助時依 contact 邀請一次。\n'
            '用 update_trip 記更正，返程用 return，終點依客人原話。接續試算直接用 present 的 reply 和 local_span 交付當地日期，'
            '當地結束日到返程期限之間還要安排交通。返程終點與班次未明，就說明缺口，先前問過了就留待確認。'
            '已提出的改期優先於舊設想。手續以實際適用的事件和日期為準。\n'
            '詢價用 quote，reply 展示適用的金額、餐食、房差或小費。按客人的人數範圍與住宿意願，不從同行關係推論分房。'
            '報價後說對他有何影響，明確再問才用 redisplay_only_if_price_requested_again。延住或改玩法用 consultation 說明原安排和待核項。'
            '備忘代表我答應的事。只有實際執行回執才代表正在辦理。查不到確價時說明要核哪項，交接時把未完成事項留在內部。'),
    }
    for key,body in replacements.items():
        item=methods[key]
        if item['service_modes']!=['sales'] or item['status']!='candidate':
            raise ValueError('Check method scope')
        item['instructions']=body
        item['evidence']=[dict(item['evidence'][0],source_id=KEY,pointer=key)]
    return cfg


def simulated_receipt(cases):
    # A literal redaction marker tests a different decision than receipt of a number.
    # Use a fictional NANP 555-01xx number only in an explicitly labelled replay.
    result=deepcopy(cases)
    case,=[c for c in result if c['source_conversation_id']==1674]
    placeholder='[测试联系电话]'
    replacement='+1 202 555 0146'
    original=case['turns'][-1]
    if original.count(placeholder)!=1:
        raise ValueError('Check redaction')
    event,=[e for e in case['timeline'] if e['direction']=='incoming' and placeholder in e['text']]
    case['turns'][-1]=original.replace(placeholder,replacement)
    event['text']=event['text'].replace(placeholder,replacement)
    case['origin']='Reviewed history through turn 13. Turn 14 includes a fictional number for simulated receipt.'
    case['simulated_fields']=['turns[13]:phone']
    return result


def authorize():
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        row = db.get(Record,'model-budget')
        b = row.payload
        entries = [v for v in b['authorizations'] if v['id']==KEY]
        if not entries:
            if AUTH.exists() or abs(b['reserved_cny']-START)>1e-6 or not b['approved']:
                raise ValueError('Reconcile previous grants')
            entry = dict(id=KEY, phases=LIMITS, additional_cny=50, task_cap_cny=50,
                         spent_at_start=b['reserved_cny'], previous_limit_cny=b['limit_cny'],
                         authorized_at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
                         scope='Flash service quality, offline only. Review first ten before expanding.')
            row.payload={**b,'limit_cny':b['limit_cny']+50,'authorizations':[*b['authorizations'],entry]}
            db.commit()
        else:
            entry,=entries
        if AUTH.exists() and read(AUTH)!=entry:
            raise ValueError('Mismatched authorization')
        if not AUTH.exists():
            write(AUTH,entry)
        print(KEY,entry['spent_at_start'],entry['phases'])


def check(db):
    auth=read(AUTH)
    master=db.get(Record,'model-budget')
    if (not master.payload['approved'] or auth not in master.payload['authorizations']
            or auth['id']!=KEY or auth['phases']!=LIMITS or sum(LIMITS.values())!=auth['task_cap_cny']
            or abs(auth['spent_at_start']-START)>1e-6):
        raise ValueError('Check grant')
    return master


def prepare(phase):
    path=BASE/phase
    cap=LIMITS[phase]
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        budget=check(db)
        b=budget.payload
        start=b['reserved_cny']
        expected=START
        if phase=='validation':
            pilot=BASE/'pilot'
            assessment=read(pilot/'review.json')
            receipt=read(pilot/'settlement.json')
            earlier=db.get(Record,read(pilot/'allocation.json')['master_reservation_id']).payload
            if (assessment.get('expand') is not True or not assessment.get('evidence')
                    or earlier['model']!=KEY or earlier['status']!='settled_allocation'
                    or earlier['charged_cny']!=receipt['cost_and_reservations_cny']
                    or not 0<=earlier['charged_cny']<=LIMITS['pilot']):
                raise ValueError('Pilot review required')
            expected+=earlier['charged_cny']
        if abs(start-expected)>1e-6 or start+cap>b['limit_cny']:
            raise ValueError('Check master reservation')
        path.mkdir(parents=True,exist_ok=False)
        entry=put(db,'cost',dict(reserved_cny=cap,model=KEY,status='reserved',phase=phase))
        budget.payload={**b,'reserved_cny':start+cap}
        allocation=dict(master_reservation_id=entry.id,master_start_cny=start,amount_cny=cap,
                        authorization=AUTH.name,scope=read(AUTH)['scope'])
        write(path/'allocation.json',allocation)
        db.commit()
    engine,child=factory('sqlite:///'+(path/'replays.db').as_posix())
    Base.metadata.create_all(engine)
    with child() as db:
        put(db,'budget',dict(approved=True,limit_cny=cap,reserved_cny=0,authorizations=[allocation]),id='model-budget')
        db.commit()


def freeze(phase,label):
    path=BASE/phase
    os.environ['MODEL_PROFILES']=(PRIOR/'profiles.json').read_text('utf8')
    baseline=read(PRIOR/'candidate.json')
    if (digest({k:v for k,v in baseline.items() if k!='digest'})!=baseline['digest']
            or baseline['digest']!='a45bb71434081d6d34e3dd6bf248bd9630e5c79021e77fe6b13d4fd14976d5c5'):
        raise ValueError('Review catalogue')
    snap=compile_catalog_release(baseline['config'],baseline['catalog'],trial=True)
    # Pin the reviewed interface upgrade as well as the original unmodified inputs.
    if snap['digest']!='cbf3e562222bbd8f470f61ae00dbd41028407873b3bb49903e5b882df22c6894':
        raise ValueError('Unexpected tool contract')
    expected=deepcopy(baseline)
    expected['digest']=snap['digest']
    replacements={v['function']['name']:v for v in snap['tool_contracts']
                  if v['function']['name'] in ('calculate_dates','present')}
    expected['tool_contracts']=[replacements.get(v['function']['name'],v) for v in baseline['tool_contracts']]
    if snap!=expected:
        raise ValueError('Changed model or product data')
    cases=read(PRIOR/'cases.json')
    if phase=='pilot':
        cases=[c for c in cases if c['source_conversation_id'] in PILOT]
    snap=compile_catalog_release(sales_candidate(baseline['config']),baseline['catalog'],trial=True)
    cases=simulated_receipt(cases)
    if any(c['privacy_review'] not in ('reviewed','synthetic_no_personal_data') for c in cases):
        raise ValueError('Unreviewed case')
    extra=[Path(__file__).resolve(),PRIOR/'candidate.json',PRIOR/'cases.json']
    if phase=='validation':
        gate=read(BASE/'pilot/review.json')
        manifest=read(BASE/'pilot'/gate['candidate']/'manifest.json')
        if gate['expand'] is not True or manifest['digest']!=snap['digest']:
            raise ValueError('Missing acceptance')
        for filename,expected_hash in manifest['files'].items():
            if existing.trial.hash_file(MASTER.parents[1]/filename)!=expected_hash:
                raise ValueError('Changed pilot evidence: '+filename)
        extra.append(BASE/'pilot/review.json')
    freeze_rehearsal(path,label,cases,snap,LIMITS[phase],AUTH,KEY,extra)


def run(args):
    path=BASE/args.phase
    with sessions()() as db:
        check(db)
        reservation=db.get(Record,read(path/'allocation.json')['master_reservation_id']).payload
        if (reservation['status']!='reserved' or reservation['model']!=KEY
                or reservation['phase']!=args.phase or reservation['reserved_cny']!=LIMITS[args.phase]):
            raise ValueError('Inactive reservation')
    existing.CAPS[2]=LIMITS[args.phase]
    job=SimpleNamespace(ids=args.ids,stage=3,repeat=[args.repeat],version=args.label,observe_silence=True)
    asyncio.run(existing.execute(job,path/args.label,'sqlite:///'+(path/'replays.db').as_posix()))


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('action',choices=['authorize','prepare','freeze','run','settle'])
    cli.add_argument('ids',nargs='*')
    cli.add_argument('--phase',choices=LIMITS,default='pilot')
    cli.add_argument('--label',default='start')
    cli.add_argument('--repeat',type=int,choices=[1,2,3],default=1)
    a=cli.parse_args()
    if not a.label.isalnum() or a.label=='transcript':
        raise ValueError('Invalid label')
    if a.action=='authorize':authorize()
    elif a.action=='prepare':prepare(a.phase)
    elif a.action=='freeze':freeze(a.phase,a.label)
    elif a.action=='settle':print(settle(BASE/a.phase,MASTER,reason='Service review closed, retain unresolved costs'))
    else:run(a)
