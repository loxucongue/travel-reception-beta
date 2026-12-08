"""Transcribe the supplied Jiangnan poster into sourced daily records for rehearsal.

The poster was visually read; neither past production data nor guessed logistics
are used. Existing original files, rates and review history remain unchanged.
"""
import json,hashlib,argparse
from copy import deepcopy
from pathlib import Path
from beta.catalog import Catalog
from beta.catalog_service import CatalogService

ROOT=Path(__file__).resolve().parents[1]
source=ROOT/'private/quality-cycle-20261208/candidate-b'
parser=argparse.ArgumentParser();parser.add_argument('--label',default='candidate-d2')
args=parser.parse_args()
if '/' in args.label or '\\' in args.label or args.label in ('.','..'):raise ValueError('Use a simple evidence label')
out=source.parent/args.label
if out.exists():raise ValueError('Preserve previous candidate evidence; choose a new label')
out.mkdir()
cfg=json.loads((source/'configuration.json').read_text('utf8'))
graph=json.loads((source/'catalog.json').read_text('utf8'))
cfg['name']='回答质量候选D · 检索目录与江南海报逐日安排'
material=next(m for m in graph['materials'] if m['id']=='m-44a2f91194865570f43a68ea')
assert hashlib.sha256((ROOT/material['blob_path']).read_bytes()).hexdigest()==material['sha256']
route=next(e for e in graph['entities'] if e['id']=='jiangnan-5d')
assert not route['module_ids']
before=deepcopy(route)
days=[
 ('上海24小時接機＋地鐵一日卡',['上海24小時專車接機','入住酒店休息','地鐵一日卡'],
  '24小時專車接機，溫馨迎接。抵達後安排入住酒店，好好休息，可選擇第一天或是最後一天使用地鐵一日卡，一起期待明天精彩的行程正式開始。','上海'),
 ('蘇州－烏鎮',['寒山寺','獅子林','山塘街','烏鎮'],
  '寒山寺、獅子林、山塘街、烏鎮。走進千年蘇州園林，傍晚住進烏鎮景區，獨享水鄉夜色。','烏鎮景區'),
 ('西湖慢遊一日',['西湖馬家灣遊船（烏龜潭）','花港觀魚','茅家埠','杭州足浴'],
  '西湖馬家灣遊船（烏龜潭）、花港觀魚、茅家埠。享受西湖秘境，晚上泡腳放鬆，過一晚杭州人的日子。',''),
 ('回上海・夜遊外灘',['胡雪岩故居','德壽宮','上海南京路','外灘'],
  '胡雪岩故居、德壽宮、外灘。走訪紅頂商人豪宅與南宋宮苑，午後回上海與上海南京路看外灘夜景。',''),
 ('上海送機・自由活動',['24小時送機','自由活動'],
  '24小時送機＋自由行。如有需要延長或代訂其它景點，提前告知可協助。',''),
]
for day,(title,activities,text,overnight) in enumerate(days,1):
 id=f'jiangnan-5d-poster-day-{day}'
 evidence=[{**material['evidence'][0],'pointer':f'poster/DAY {day:02d}', 'quote':text}]
 claim=lambda value:{'value':value,'state':'known','evidence':evidence}
 module={'id':id,'kind':'module','names':{'zh':f'D{day} {title}'},'summary':title,
  'supplier_id':route['supplier_id'],'destination_ids':route['destination_ids'],
  'duration_days':claim(1),'independent_sale':'unknown','combination':'unknown',
  'facts':[{'id':id+'-text','key':'raw_day_text','value':text,'evidence':evidence,'status':'approved','audience':'customer'},
           {'id':id+'-activities','key':'activity_labels','value':activities,'evidence':evidence,'status':'approved','audience':'customer'}],
  'evidence':evidence,'status':'approved','source_version':'business-poster-transcription-20261209'}
 if overnight:module['overnight']=claim(overnight)
 graph['entities'].append(module);route['module_ids'].append(id)
route['source_version']='business-poster-transcription-20261209'
route['facts'].append({'id':'jiangnan-5d-poster-scope','key':'itinerary_precision',
 'value':'逐日安排来自本次提供的5日行程海报；文案中的其他延伸景点不自动加入此基础行程。未写明的住宿地点、酒店名称、交通时长及实际可用性保持未知。',
 'evidence':material['evidence'],'audience':'customer','status':'approved'})
graph=Catalog.model_validate(graph).model_dump(mode='json')
schedule=CatalogService(graph).itinerary('jiangnan-5d')
assert len(schedule['days'])==5
assert all(day['activity_labels'] and day['source_text'] for day in schedule['days']), 'Imported facts must survive the customer-facing tool projection'
assert all(day['transport']['state']=='unknown' for day in schedule['days'])
assert all(day['overnight']['state']=='unknown' for day in schedule['days'][2:])
(out/'catalog.json').write_text(json.dumps(graph,ensure_ascii=False,indent=2),'utf8')
(out/'configuration.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2),'utf8')
(out/'poster-review.json').write_text(json.dumps({'purpose':'Delegated development rehearsal review, not production approval',
 'source':material,'before':before,'after':next(e for e in graph['entities'] if e['id']=='jiangnan-5d'),
 'uncertainty':'Specific hotels, unrecorded overnight cities, transport duration and inventory are not inferred.'},ensure_ascii=False,indent=2),'utf8')
(out/'data-validation.json').write_text(json.dumps({'customer_visible_day_count':len(schedule['days']),
 'activities_and_sources_visible':True,'unprovided_logistics_remain_unknown':True,
 'catalog_sha256':hashlib.sha256((out/'catalog.json').read_bytes()).hexdigest()},indent=2),'utf8')
print(out)
