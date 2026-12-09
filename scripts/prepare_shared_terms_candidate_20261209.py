"""Link approved English private-tour terms, without copying them to every route."""
import json
from copy import deepcopy
from pathlib import Path
from beta.catalog import Catalog
from beta.catalog_service import CatalogService

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'private/quality-evidence-20261209/candidate-j'
OUT=SOURCE.parent/'candidate-k'
PRODUCTS=('en-t5','en-t6','en-a8','en-b8','en-c9','en-d9','en-e10','en-f11','en-g13','en-p11','en-p9','en-w8')

def main():
    OUT.mkdir(exist_ok=False)
    cfg=json.loads((SOURCE/'configuration.json').read_text('utf8'))
    graph=json.loads((SOURCE/'catalog.json').read_text('utf8'))
    service=next(e for e in graph['entities'] if e['id']=='tibet-service')
    shared=[f for f in service['facts'] if f['key'] in ('food','hotel')]
    assert len(shared)==2 and all(f['status']=='approved' and f['audience']=='customer' for f in shared)
    application=[e for f in shared for e in f['evidence']]
    for id in PRODUCTS:
        route=next(e for e in graph['entities'] if e['id']==id)
        route['shared_fact_refs']=[{'entity_id':service['id'],'fact_ids':[f['id'] for f in shared],
                                    'evidence':deepcopy(application),'status':'approved'}]
    graph=Catalog.model_validate(graph).model_dump(mode='json')
    s=CatalogService(graph)
    assert all(any(f['key']=='food' for f in s.read([id],['food'])['items'][0]['facts']) for id in PRODUCTS)
    assert all(not any(f['key']=='food' for f in s.read([id],['food'])['items'][0]['facts']) for id in ('au-cn-p9','au-cn-b8','beijing-5d','jiangnan-5d'))
    cfg['name']='回答质量K · 线路引用公共餐食与住宿条款'
    changes={'scope':'Explicit 12 English private Tibet products only; language of guest does not change scope',
        'products':PRODUCTS,'source_entity':service['id'],'fact_ids':[f['id'] for f in shared],
        'source_evidence':application,'review':'Delegated development review. No source fact text or price changes.',
        'reason':'T5 English trial reported meals unknown despite approved public service food fact. Direct source references make it available through the route.'}
    for filename,value in [('configuration.json',cfg),('catalog.json',graph),('changes.json',changes)]:
        (OUT/filename).write_text(json.dumps(value,ensure_ascii=False,indent=2),'utf8')
    print(OUT)

if __name__=='__main__':main()
