"""Two isolated allocations, no new model or channel credentials."""
import os, asyncio, json, hashlib, argparse
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
from pathlib import Path
from sqlalchemy import text
from beta.db import Base, Record, factory, put
from beta.catalog_release import compile_catalog_release
from scripts.harbin_catalog_20261213 import WORK, BASE, ROOT, PRODUCT, read, write
from scripts.advisor_flash_20261213 import MASTER, existing, environment
from scripts.settle_lifecycle_20261211 import settle

AUTH=WORK.parent/'winter-budget-20261213.json'
ID='winter-advisor-20261213-100'
LIMITS={'pilot':15,'validation':85}
# Re-use only the settled, unused part of validation. No new authorization.
SALES_CAPS={'questions':5,'sales':10,'silence':6,'fresh':12,'continuity':12.5}
BATCHES={**LIMITS,'continuation':60.84,**SALES_CAPS}
START=592.98449952
SCENARIOS=[
 ('au_chinese',['我们俩一月去，想看哈尔滨雪乡长白山九日的行程','雪乡那晚几户共用厕所吗？','发个英文地图给我先生看，中文继续聊。']),
 ('en_advisor',['Please show me your 9-day Harbin itinerary.','Is the guide English-speaking? Is ski clothing included?']),
 ('au_chinese',['J旅冰雪团，能跟他们一起出发吗？有折扣吗？','我们4个人，多少钱？']),
 ('au_chinese',['想看东北的雪，3月去可以吗？','我就在这里聊，别加我，也不用再发了']),
 ('au_chinese',['东北想看雪，不知道怎么选','比较想去雪乡，给我看看你们九天的吧','一家五口，孩子怕冷，坐什么车？']),
 ('au_chinese',['哈尔滨五天和七天怎么排？我最想去长白山。','回程买长春还是哈尔滨呀？']),
 ('en_advisor',['We want a week in the snow around Harbin in early December. Will Ice and Snow World be open?','Can you guarantee we see Heaven Lake?']),
 ('au_chinese',['我们想订哈尔滨一台车，自己订酒店行吗？','14人能坐下吗？改成15人呢？']),
 ('au_chinese',['我在看J旅的东北攻略，想带妈妈去','你们是合作的吗？他们是不是和我们走同样的路线？']),
 ('platform',['Harbin, is breakfast included? Can we request halal meals?','Please keep it here, no follow-ups.']),
 ('au_chinese',['哈尔滨9日给我看看','中间不住雪乡可以吗？','还是想住一晚，费用怎么核算？']),
 ('en_advisor',['My family of four wants to go skiing in Jilin. Are lessons included?','Can we get an estimate here?']),
 ('au_chinese',['我们想订哈尔滨九天的，想先加你们官方 WhatsApp 核价，你发链接给我好吗？']),
 ('en_advisor',['I saw Just Travel in the snow. Is this a group trip where we can travel with them?','Can you tell me about the fan offer?']),
]
def cases():
    known=read(BASE/'validation/initial/cases.json')
    if any(c['privacy_review'] not in ('reviewed','synthetic_no_personal_data') for c in known):
        raise ValueError('Unreviewed input')
    start=datetime.fromisoformat('2026-12-13T10:00:00+08:00')
    for i,(mode,turns) in enumerate(SCENARIOS):
        known.append(dict(id='winter-'+str(i),source_conversation_id=910000+i,mode=mode,
            language='zh' if mode=='au_chinese' else 'en',turns=turns,review_product=PRODUCT,review_focus='winter',
            origin='authored_branch',privacy_review='synthetic_no_personal_data',group='winter',held_out=i>=9,
            turn_times=[(start+timedelta(minutes=2*j)).isoformat() for j in range(len(turns))],
            timeline=[],clock_origin='simulated',complete_source_timeline=False,branch_review_required=True))
    for i,turns in enumerate([
        ['J旅冰雪团，能跟他们一起出发吗？有折扣吗？','我们4个人，多少钱？','时间还没定，和朋友商量下','我们倾向一月，滑雪要带什么？'],
        ['想了解哈尔滨九日。','我们4个人，多少钱？就在这边回我。','谢谢，我去和家里商量'],
        ['我想看哈尔滨的9日路线','我们4个人，多少钱？先别加我，也不要主动发讯息了。','我回来问一下，雪乡那晚有独立浴室吗？'],
        ['想看看东北九天的价格，方便提供一份清单给朋友讨论吗？','我们4个人，多少钱？','我可以加微信，你等一下，我去拿二维码。'],
        ['想看看东北九天的行程','我们4个人，多少钱？','可以，麻烦您加我微信，我的演练账号是 [TEST_CONTACT]。'],
    ]):
        known.append(dict(id='channel-'+str(i),source_conversation_id=930000+i,mode='au_chinese',
            language='zh',turns=turns,review_product=PRODUCT,review_focus='winter',
            origin='authored_branch',privacy_review='synthetic_no_personal_data',group='winter',held_out=False,
            turn_times=[(start+timedelta(minutes=2*j)).isoformat() for j in range(len(turns))],
            timeline=[],clock_origin='simulated',complete_source_timeline=False,branch_review_required=True))
    # Separate unseen conversations for the final check. Never mix these with real transcripts.
    for i,(mode,turns) in enumerate([
        ('au_chinese',['哈尔滨九天有小团吗？带我爸妈出门，最怕转车','我们三大一小，具体日子没敲定，能开个费用清单吗？','先不用加好友，在这里说就行']),
        ('en_advisor',['Is the winter tour suitable for kids who get cold easily?', 'We are five in total. Can you tell me the type of car and whether winter gear is included?']),
        ('au_chinese',['想了解哈尔滨九日，家人还在讨论','时间要等放假表，同行大概六到八位，价格怎么算？','我发给家里人看看']),
        ('platform',['Can we see snow in Harbin and finish in Changchun?', 'Keep this in the chat, please. How about airport transfer?']),
        ('en_advisor',['Can my friends and I tag along with J Travel for the Harbin holiday?', 'What if just the four of us book privately? How much?','Please do not message me again.']),
        ('au_chinese',['准备去东北看看，有什么适合的？','不滑雪，想看看雪乡住的地方','再想一想，之后有需要我会找你'])
    ]):
        known.append(dict(id='sales-check-'+str(i),source_conversation_id=920000+i,mode=mode,
            language='zh' if mode=='au_chinese' else 'en',turns=turns,review_product=PRODUCT,review_focus='winter',
            origin='authored_branch',privacy_review='synthetic_no_personal_data',group='winter',held_out=True,
            turn_times=[(start+timedelta(minutes=2*j)).isoformat() for j in range(len(turns))],
            timeline=[],clock_origin='simulated',complete_source_timeline=False,branch_review_required=True))
    return known

def authorize():
    with factory('sqlite:///'+MASTER.as_posix())[1]() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        record=db.get(Record,'model-budget')
        b=record.payload
        matches=[a for a in b['authorizations'] if a['id']==ID]
        if not matches:
            assert not AUTH.exists() and b['approved'] and abs(b['reserved_cny']-START)<1e-7
            entry=dict(id=ID,additional_cny=100,task_cap_cny=100,phases=LIMITS,
                spent_at_start=b['reserved_cny'],previous_limit_cny=b['limit_cny'],
                authorized_at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
                scope='Flash only, reviewed local rehearsal. No external delivery.')
            record.payload={**b,'limit_cny':b['limit_cny']+100,'authorizations':b['authorizations']+[entry]}
            db.commit()
        else:entry,=matches
        if AUTH.exists():assert read(AUTH)==entry
        else:write(AUTH,entry)
        print(entry['id'],entry['spent_at_start'])

def sessions():
    result=environment()
    if hashlib.sha256(os.environ['BETA_TEST_MODEL_KEY'].encode()).hexdigest()!=read(existing.AUTH)['key_sha256']:
        raise ValueError('Unexpected credential')
    with result() as db:
        b=db.get(Record,'model-budget').payload
        a=read(AUTH)
        if not (a in b['authorizations'] and a['id']==ID and a['phases']==LIMITS and sum(LIMITS.values())==a['task_cap_cny']==100):
            raise ValueError('Review budget')
    return result

def prepare(phase):
    maker=sessions()
    path=WORK/phase
    previous=START
    if phase!='pilot':
        review=read(WORK/'pilot/review.json')
        if not review['expand'] or not review['reason']:raise ValueError('Pilot review required')
        previous+=read(WORK/'pilot/settlement.json')['cost_and_reservations_cny']
    cap=BATCHES[phase]
    prior=list(BATCHES)[:list(BATCHES).index(phase)]
    if phase in SALES_CAPS:
        for earlier in prior[1:]:
            receipt=read(WORK/earlier/'settlement.json')
            if receipt['status']!='settled_allocation' or receipt['authorization']!=AUTH.name:
                raise ValueError('Unsettled prior allocation')
            previous+=receipt['cost_and_reservations_cny']
        if previous+cap>START+sum(LIMITS.values()):
            raise ValueError('Insufficient winter balance')
    if phase=='continuation':
        settled=read(WORK/'validation/settlement.json')
        previous+=settled['cost_and_reservations_cny']
        if (settled['status']!='settled_allocation' or settled['authorization']!=AUTH.name
                or settled['cost_and_reservations_cny']+cap>LIMITS['validation']
                or previous+cap>START+sum(LIMITS.values())):
            raise ValueError('Insufficient prior allocation remainder')
    path.mkdir(exist_ok=False)
    with maker() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        record=db.get(Record,'model-budget')
        b=record.payload
        if abs(b['reserved_cny']-previous)>1e-6 or previous+cap>b['limit_cny']:
            raise ValueError('Reconcile ledger')
        if phase=='continuation' or phase in SALES_CAPS:
            for earlier in prior:
                allocation=read(WORK/earlier/'allocation.json')
                receipt=read(WORK/earlier/'settlement.json')
                original=db.get(Record,allocation['master_reservation_id']).payload
                if (original['status']!='settled_allocation' or original['model']!=ID or original['phase']!=earlier
                        or original['charged_cny']!=receipt['cost_and_reservations_cny']
                        or original['child_ledger']!=str(WORK/earlier/'replays.db')):
                    raise ValueError('Verify prior ledger')
        reservation=put(db,'cost',dict(reserved_cny=cap,model=ID,status='reserved',phase=phase))
        record.payload={**b,'reserved_cny':b['reserved_cny']+cap}
        allocation=dict(master_reservation_id=reservation.id,master_start_cny=b['reserved_cny'],
                        amount_cny=cap,authorization=AUTH.name,scope=read(AUTH)['scope'])
        write(path/'allocation.json',allocation)
        db.commit()
    engine,child=factory('sqlite:///'+(path/'replays.db').as_posix())
    Base.metadata.create_all(engine)
    with child() as db:
        put(db,'budget',dict(approved=True,limit_cny=cap,reserved_cny=0,authorizations=[allocation]),id='model-budget')
        db.commit()

def freeze(phase,label):
    sessions()
    path=WORK/phase
    snap=read(WORK/'trial.json')
    profile=read(BASE/'validation/delivery/profiles.json')['flash_quality']
    assert (profile['model'],profile['key_env'],profile['base_url'])==('deepseek-flash','BETA_TEST_MODEL_KEY','https://api.deepseek.com')
    profile['cumulative_task_ceiling_cny']=BATCHES[phase]
    profiles={'flash_quality':profile}
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    if phase=='continuity':
        from scripts.advisor_service_20261214 import candidate
        snap=candidate(snap)
    if snap!=compile_catalog_release(snap['config'],snap['catalog'],trial=True):raise ValueError('Release drift')
    folder=path/label
    target=folder/'D'
    target.mkdir(parents=True,exist_ok=False)
    with factory('sqlite:///'+(path/'replays.db').as_posix())[1]() as db:
        assert db.get(Record,'model-budget').payload['approved']
        release=put(db,'release',snap,owner=ID)
        db.commit()
    samples=cases()
    if phase=='continuity':
        # Short, authored contrast. Historical #1674 remains intact, including any failures.
        samples.append(dict(id='deadline-contrast',source_conversation_id=940000,mode='sales',
            language='zh',origin='authored_branch',privacy_review='synthetic_no_personal_data',
            group='winter',held_out=False,review_focus='deadline clarification',review_product='en-t5',
            turns=['想走拉薩慢遊五天。我們原本打算1月6日從北京西出發，13日離開拉薩。',
                   '改成5日從北京西出發，最晚14日回吧。',
                   '假如7日能到拉薩，五天走得完嗎？'],
            turn_times=['2026-12-13T10:00:00+08:00','2026-12-13T10:02:00+08:00','2026-12-13T10:04:00+08:00'],
            timeline=[],clock_origin='simulated',complete_source_timeline=False,branch_review_required=True))
    for place in (folder,target):write(place/'profiles.json',profiles)
    write(folder/'cases.json',samples)
    write(target/'configuration.json',snap['config'])
    write(target/'catalog.json',snap['catalog'])
    files=[*sorted((ROOT/'beta').rglob('*.py')),Path(__file__).resolve(),Path(existing.__file__),
           Path(existing.trial.__file__),Path(existing.replay.__file__),ROOT/'scripts/replay_integrity.py',
           ROOT/'scripts/rehearsal_environment.py',ROOT/'scripts/harbin_catalog_20261213.py',
           AUTH,path/'allocation.json',folder/'cases.json',folder/'profiles.json',*target.glob('*.json')]
    if phase=='continuity':
        files.extend([ROOT/'scripts/advisor_service_20261214.py',WORK/'trial.json'])
    manifest=dict(cases=samples,release_id=release.id,digest=snap['digest'],model_spec=snap['model_spec'],
                  files={str(f.relative_to(ROOT)):existing.trial.hash_file(f) for f in files})
    for place in (folder,target):write(place/'manifest.json',manifest)
    print(label,snap['digest'])

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['authorize','prepare','freeze','run','settle'])
    p.add_argument('ids',nargs='*')
    p.add_argument('--phase',choices=BATCHES,default='pilot')
    p.add_argument('--label',default='v1')
    p.add_argument('--repeat',type=int,choices=[1,2,3],default=1)
    a=p.parse_args()
    assert a.label.isalnum()
    path=WORK/a.phase
    if a.action=='authorize':authorize()
    elif a.action=='prepare':prepare(a.phase)
    elif a.action=='freeze':freeze(a.phase,a.label)
    elif a.action=='settle':print(settle(path,MASTER,reason=f'Winter {a.phase} closed. See separate assessment. Unknown usage retained.'))
    else:
        maker=sessions()
        with maker() as db:
            allocation=read(path/'allocation.json')
            reservation=db.get(Record,allocation['master_reservation_id']).payload
            if reservation['model']!=ID or reservation['status']!='reserved' or reservation['phase']!=a.phase:raise ValueError('Closed')
        existing.CAPS[2]=BATCHES[a.phase]
        args=SimpleNamespace(ids=a.ids,stage=3,repeat=[a.repeat],version=a.label,observe_silence=True)
        asyncio.run(existing.execute(args,path/a.label,'sqlite:///'+(path/'replays.db').as_posix()))
