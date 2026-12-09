"""Source-addressable business calendar windows, never official holiday assertions."""
import json
from copy import deepcopy
from pathlib import Path
from beta.catalog import Catalog
from beta.catalog_service import CatalogService

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'private/quality-evidence-20261209'

def main():
    source=BASE/'candidate-h';out=BASE/'candidate-j';out.mkdir(exist_ok=False)
    cfg=json.loads((source/'configuration.json').read_text('utf8'))
    graph=json.loads((source/'catalog.json').read_text('utf8'))
    cfg['name']='回答质量J · 来源日期引用与聚焦答复'
    for mode in cfg['modes'].values():
        mode['response_style']='Default to a brief chat reply: answer the current question in a few sentences, with one useful next step only if needed. Do not repeat earlier explanations or the displayed package. Expand for an explicit request for a full introduction, schedule or detailed comparison. Use the guest current language. Brevity never removes material price conditions or unresolved facts.'
    cfg['skills']['planning']['instructions']=cfg['skills']['planning']['instructions'].replace(
        'use read_catalog with departure_window',
        'use read_catalog with departure_window_ref when the period comes from a calendar_windows record (copy its entity, fact and window IDs, not retyped dates), or departure_window for an explicitly queried period')
    groups=[(['VIC','QLD'],'维州、昆州','2027-03-26','2027-04-11'),
            (['NSW','ACT'],'新州、首都领地','2027-04-10','2027-04-28'),
            (['WA','SA','TAS'],'西澳、南澳、塔州','2027-04-10','2027-04-25'),
            (['NT'],'北领地','2027-04-03','2027-04-12')]
    audit=[]
    for id in ('3-s14-holiday-2','4-s5-holiday-2'):
        entity=next(e for e in graph['entities'] if e['id']==id)
        original=next(f for f in entity['facts'] if f['key']=='business_calendar_reference')
        windows=[{'id':state+'-2027-autumn','label':state+' · '+label+' · 2027秋假业务参考（非官方核验、非客户已确认假期）',
                  'start':start,'end':end} for states,label,start,end in groups for state in states]
        entity['facts'].append({'id':id+'-windows','key':'calendar_windows','value':windows,
            'evidence':deepcopy(original['evidence']),'audience':'customer','status':'approved'})
        audit.append({'original':original,'derived':entity['facts'][-1]})
    graph=Catalog.model_validate(graph).model_dump(mode='json')
    result=CatalogService(graph).read(['au-cn-p9','au-cn-p11'],departure_window_ref={
        'entity_id':'4-s5-holiday-2','fact_id':'4-s5-holiday-2-windows','window_id':'NSW-2027-autumn'})
    assert all([d['date'] for d in item['reference_departures']['records'][0]['matching_reference_dates']]==['2027-04-10'] for item in result['items'])
    for file,value in [('configuration.json',cfg),('catalog.json',graph),('changes.json',audit),('data-validation.json',result)]:
        (out/file).write_text(json.dumps(value,ensure_ascii=False,indent=2),'utf8')
    print(out)

if __name__=='__main__':main()
