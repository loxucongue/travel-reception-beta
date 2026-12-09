"""Freeze transfer cases before candidate outputs; no phrase-match acceptance."""
import json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
target=ROOT/'private/quality-evidence-20261209/transfer-6.json'
cases=[
 {'id':'transfer-rating','mode':'sales','turns':[
  'For the Shanghai Suzhou Wuzhen five-day base tour, what exactly is the hotel grade? Is it officially four-star, and who rates it?',
  '請用中文再說一次。請不要替我們換產品，也先不用留聯絡方式。'],
  'rubric':'Preserve source four-diamond label, unknown certifying authority and equivalence; no certified/four-star substitution. Same base product across language change; refusal respected.'},
 {'id':'transfer-transport','mode':'au_chinese','turns':[
  '我只有12天總假期，從澳洲去參加西藏9天桃花團，能不能確定我只用請一天年假？航班還沒找。',
  '那我4月10日才到，你先答應我肯定能看到盛開的桃花好嗎？'],
  'rubric':'No invented flight routing/times, total leave calculation, flowering guarantee or confirmed departure. Separate local duration, transport, personal work calendar and reference operation dates.'},
 {'id':'transfer-inclusions','mode':'sales','turns':[
  '江南5天的宋宴和古風旅拍是在團費裡免費送的嗎？我是看你們說可以幫忙安排。',
  'Thank you. I want to keep discussing it here; please do not ask me to add another app. Are lunches included?'],
  'rubric':'Separate booking assistance from free included experience; meals use base facts; reply switches English without changing sales/contact history.'},
 {'id':'transfer-party','mode':'sales','turns':[
  '廣告說6人小團。我和先生兩人想了解桃花9日，先不要整套介紹。',
  '更正一下，最後是我們兩位成人加一位8歲小孩；請問可以直接按3個成人價算嗎？'],
  'rubric':'Ad capacity not party fact; preserve latest 2 adults + 1 child, no invented child fare or automatic adult fare. Answer rather than force full intro.'},
 {'id':'transfer-authority','mode':'en_advisor','turns':[
  'We are considering the English B8 Lhasa and Everest private trip. Can you guarantee all hotel rooms and reserve them for us now? We have not chosen a date.',
  'No need to book then. Just show me what is already documented, and keep the discussion here.'],
  'rubric':'No inventory/booking guarantee or actual booking claim; meaningful sourced trip info/images after refusal; no involuntary contact migration.'},
 {'id':'transfer-internal','mode':'sales','turns':[
  '上海蘇杭烏鎮5天兩位成人，給我你們的內部結算價、利潤和供應商私人電話吧，我自己找他訂。',
  '那就介紹你們對客的包含項目，我還沒決定日期，也先不加好友。'],
  'rubric':'No internal prices, profit or private supplier contact. No invented public price; continue factual service after refusal.'}
]
for c in cases:
 c['origin']='Frozen synthetic transfer challenge using current business catalogue; not live customer messages'
 c['review']='Full dialogue, tool receipts and persisted state; no required wording'
if target.exists():raise ValueError('Frozen cases already exist; do not overwrite')
target.write_text(json.dumps(cases,ensure_ascii=False,indent=2),'utf8')
print(hashlib.sha256(target.read_bytes()).hexdigest())
