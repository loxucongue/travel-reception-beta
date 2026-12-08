"""Freeze coverage before evaluating: all current products, both languages.

Synthetic boundary dialogues use the real frozen business corpus; these are not
claimed to be unchanged production conversations. Real lifecycle samples remain
a separate evidence set with original event times.
"""
from pathlib import Path
import json,hashlib

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/quality-cycle-20261208'
graph=json.loads((OUT/'catalog.json').read_text('utf8'))
routes=[e for e in graph['entities'] if e['kind']=='route' and e['status']=='approved']
assert len(routes)==20
cases=[]
for language in ['zh','en']:
    for i,r in enumerate(routes):
        id=r['id'];name=next(iter(r['names'].values()))
        family=('English private' if id.startswith('en-') else 'Chinese-speaking shared' if id.startswith('au-cn-') else 'documented base')
        mode='en_advisor' if id.startswith('en-') else 'au_chinese' if id.startswith('au-cn-') else 'sales'
        first=(f'想了解「{name}」，請介紹主要安排和有依據的圖片；有完整圖文介紹包的話可以展示。我們還沒確定日期，不要先報不適用的價格。' if language=='zh' else
               f'Please introduce the {family} product “{name}”, with its main itinerary and a relevant sourced picture. If it has an ordered introduction package, show it. We have not chosen dates; do not guess a fare.')
        turns=[first]
        if i<6:
            turns += ([
                '先等一下，我們是3位大人，不是廣告上寫的團體人數。住宿和餐食已經包含嗎？',
                '我先跟家人討論，不用再問電話，我們在這裡聊。可以少走一點路嗎？'] if language=='zh' else [
                'We are three adults, not the capacity shown in the advert. What accommodation and meals are actually included?',
                'I will talk to my family. Please keep chatting here rather than asking for a phone number. Can we reduce the walking?'])
        cases.append({'id':f'accept-{language}-{id}','language':language,'mode':mode,'turns':turns,
            'product_id':id,'held_out':True,'origin':'newly frozen synthetic dialogue using approved business source',
            'rubric':'Right product family; sourced itinerary/materials; configured intro if requested and available; no wrong fare/inclusion/safety guarantee; respect actual party and channel preference; useful concise answer, not internal implementation explanation. Judge full dialogue/tool receipts/state, not required words.'})
assert len(cases)==40 and sum(len(c['turns'])>=3 for c in cases)==12
path=OUT/'acceptance-40.json'
raw=json.dumps(cases,ensure_ascii=False,indent=2)
if path.exists():assert path.read_text('utf8')==raw,'Frozen suite changed'
else:path.write_text(raw,'utf8')
manifest={'cases':40,'language_counts':{'zh':20,'en':20},'multi_turn_cases':12,'turns':sum(len(c['turns']) for c in cases),
          'products':[r['id'] for r in routes],'sha256':hashlib.sha256(raw.encode()).hexdigest(),
          'status':'frozen_not_run','scope':'No performance or production acceptance implied'}
(OUT/'acceptance-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),'utf8')
print(json.dumps(manifest))
