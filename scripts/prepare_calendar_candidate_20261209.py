"""Extract an explicitly documented source calendar, without broadening its scope."""
import json
from copy import deepcopy
from pathlib import Path
from beta.catalog import Catalog
from beta.catalog_service import CatalogService

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'private/quality-evidence-20261209/candidate-f'
OUT=SOURCE.parent/'candidate-h'

def main():
    OUT.mkdir(exist_ok=False)
    cfg=json.loads((SOURCE/'configuration.json').read_text('utf8'))
    graph=json.loads((SOURCE/'catalog.json').read_text('utf8'))
    grade=next(e for e in graph['entities'] if e['id']=='jiangnan-5d')
    note=next(f for f in grade['facts'] if f['key']=='accommodation_spec')['value'].pop('review_note')
    changes=[]
    for id in ('au-cn-p9','au-cn-p11'):
        route=next(e for e in graph['entities'] if e['id']==id)
        source=next(f for f in route['facts'] if f['key']=='departure_reference')
        route['facts'].append({'id':id+'-reference-schedule','key':'departure_schedule',
            'value':{'start':'2027-03-20','end':'2027-04-10','weekdays':[4,5,6,0]},
            'evidence':deepcopy(source['evidence']),'status':'approved','audience':'customer',
            'scope':{'product_ids':[id]}})
        changes.append({'product_id':id,'original':source,'new':route['facts'][-1]})
    cfg['name']='回答质量H · 参考日历计算'
    cfg['skills']['planning']['instructions']=cfg['skills']['planning']['instructions'].replace(
        'Calculate dates with calculate_dates;',
        'Calculate date arithmetic with calculate_dates. When a product has departure_schedule, use read_catalog with departure_window to get matching reference dates and weekdays before comparing or proposing dates;')
    graph=Catalog.model_validate(graph).model_dump(mode='json')
    service=CatalogService(graph)
    check=service.read(['au-cn-p9','au-cn-p11'],departure_window={'start':'2027-04-07','end':'2027-04-10'})
    assert all([x['date'] for x in i['reference_departures']['records'][0]['matching_reference_dates']]==['2027-04-09','2027-04-10'] for i in check['items'])
    assert not any(f['key']=='departure_schedule' for e in graph['entities'] if e['id'].startswith('en-') for f in e['facts'])
    for filename,data in [('catalog.json',graph),('configuration.json',cfg),('changes.json',{'source_changes':changes,'removed_public_review_note':note,'meaning':'Developer trial only. Original source retained. No price, inventory or flowering claim.'}),('data-validation.json',check)]:
        (OUT/filename).write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    print(OUT)

if __name__=='__main__':main()
