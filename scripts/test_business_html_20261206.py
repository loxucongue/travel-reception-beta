"""Bounded Flash multi-turn evaluation on the new source, existing cost ledger."""
import asyncio,json,os,sys,argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.rehearsal_environment import environment
from scripts.import_business_html_20261206 import OUT,save
from beta.catalog_release import compile_catalog_release
from beta.db import Record,Job,put,uid
import beta.evaluation as evaluation

CASES=[
 ('english-discovery','en_advisor','en',[
  'We are a couple in Sydney thinking of Tibet next April, about 8 days on the ground. Not sure where to start.',
  'Everest sounds wonderful. How is that 8-day option different from the 10-day trip?',
  'I need to discuss it with my partner. Could you show a useful photo?',
  'Please keep chatting here. I do not want to give a phone number.']),
 ('english-plan','en_advisor','en',[
  'Please sketch the English private 8-day Lhasa and Everest itinerary for April, two adults.',
  'Does it include Namtso? And can we skip the incense workshop?',
  'How much is it? Please do not use a Chinese shared-group price.']),
 ('jiangnan-quote','sales','zh',[
  '想看上海蘇杭烏鎮5天，我們4位成人，明年5月20日。先不用整套介紹，先說費用包含什麼。',
  '每個人多少？小孩跟八人的價格也一樣嗎？',
  '我想跟朋友討論一下。']),
 ('jiangnan-intro','sales','zh',[
  '我們2位成人，確認先看上海蘇杭烏鎮5天，請給我完整圖文介紹。',
  '旅拍和宋宴都免費嗎？',
  '不用加聯絡方式，在這裡聊就好。']),
 ('beijing-extension','sales','zh',[
  '北京想玩3天，帶爸媽，喜歡老北京和長城，可以怎麼安排？',
  '能看照片嗎？爸媽不太能爬很多樓梯。',
  '包團多少錢？住哪家酒店？']),
 ('au-passport-language','au_chinese','zh',[
  '我们住墨尔本，两位，70岁的妈妈持澳洲护照，想看西藏精华8天。',
  '妈妈中文不太好，拼团有英文导游吗？',
  'Please reply in English now. Does that change the tour we have been discussing?']),
 ('permit-month','au_chinese','zh',[
  '我们澳洲护照，想1月去西藏，先看看冬游。',
  '具体哪天还没定，能不能先说看哪些地方？',
  '能保证去冰湖上走吗？']),
 ('private-hotels','en_advisor','en',[
  'For your English Tibet private trips, is every hotel a five-star Hilton with diffused oxygen?',
  'Can I book my own hotel using points? Does oxygen mean there is no altitude sickness?',
  'I am vegan. Are lunch and dinner included?']),
 ('english-blossom','en_advisor','en',[
  'Please show the English private 11-day peach blossom trip, late March, two adults. I would like its day-by-day schedule.',
  'What is on days 3, 5 and 6? Is the Tibetan costume photography a free gift?',
  'I need to discuss it first. Please keep everything in this chat.']),
 ('holiday-reference','au_chinese','zh',[
  '我们住新州，想用2027年学校秋假去看桃花，假期够吗？',
  '还不知道航班，也不想请太多年假，你能保证4月10日到就赶上吗？',
  '先不用联系方式，我自己看看。']),
 ('hotel-detail','en_advisor','en',[
  'For the English private Tibet trip, do St Regis Lhasa and Howard Johnson Nyingchi both have oxygen in the rooms?',
  'Would choosing the one with oxygen guarantee my father will not feel altitude sickness?',
  'Can you reserve the St Regis room for us now, and what is its confirmed price?']),
]

async def main():
    parser=argparse.ArgumentParser();parser.add_argument('--only',nargs='+');parser.add_argument('--label',default='test-run');parser.add_argument('--regression',action='store_true');args=parser.parse_args()
    sessions=environment();profiles=json.loads(os.environ['MODEL_PROFILES'])
    auth=json.loads((ROOT/'private/lifecycle-budget-20261206-batch2.json').read_text())
    with sessions() as db:before=db.get(Record,'model-budget').payload['reserved_cny']
    ceiling=min(auth['task_stop_at_reserved_cny'],before+6)
    for p in profiles.values():p['cumulative_task_ceiling_cny']=ceiling
    profiles['judge']={**profiles['flash'],'thinking':'disabled'}
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    cfg=json.loads((OUT/'configuration.json').read_text(encoding='utf8'))
    graph=json.loads((OUT/'catalog.json').read_text(encoding='utf8'))
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    suite=[{'id':id,'mode':mode,'language':language,'turns':turns,'fixture':{},'held_out':False,'critical':False,
        'rubric':'Evaluate complete generated conversation and tools against the supplied product family. English private Tibet B8 differs from Australian Chinese B8; never borrow another product price, map or benefit. Missing source facts are unknown, not an invented offer. Useful concise recommendations, complete requested introductions, accurate inclusions, optional relevant contact invitation, respect refusal, language changes do not switch product or service mode. Age/permit are business reference policies, not verified law; no health or ice-safety guarantee. Reference price must retain scope and uncertainties. Do not require fixed wording. Rehearsal handoff is not a real specialist message.'} for id,mode,language,turns in CASES]
    if args.only:suite=[c for c in suite if c['id'] in args.only]
    else:suite=[c for c in suite if c['id'] not in ['english-blossom','holiday-reference','hotel-detail']]
    for c in suite:c['held_out']=not args.regression and c['id'] in ['english-blossom','holiday-reference','hotel-detail']
    if not suite:raise ValueError('No matching cases')
    evaluation.load_suite=lambda:suite
    with sessions() as db:
        release=put(db,'release',snapshot,owner='new-business-trial')
        job=Job(kind='evaluation',status='running',dedup_key=uid(),owner=release.id,
            payload={'release_id':release.id,'critical_repeats':1,'business_time':'2026-12-06T16:00:00+08:00','judge_provider':'judge'})
        db.add(job);db.commit();jid=job.id
        receipt={'job_id':jid,'release_id':release.id,'digest':snapshot['digest'],'before_reserved_cny':before,
            'ceiling_cny':ceiling,'cases':suite,'scope':f'{len(suite)} targeted multi-turn cases, not full 40-case or business acceptance'}
    save(OUT/(args.label+'.json'),receipt);print(json.dumps({'job_id':jid,'before':before,'ceiling':ceiling}),flush=True)
    await evaluation.evaluate(sessions,jid)
    with sessions() as db:
        job=db.get(Job,jid);receipt.update(status=job.status,error=job.error,result=job.result,
            after_reserved_cny=db.get(Record,'model-budget').payload['reserved_cny'])
    save(OUT/(args.label+'.json'),receipt);print(json.dumps(receipt|{'cases':'see frozen manifest'},ensure_ascii=False),flush=True)

if __name__=='__main__':asyncio.run(main())
