"""Review all route endpoints from existing sourced schedules, not customer text."""
from copy import deepcopy
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,read,write,freeze


def main():
    source=OUT/'publishable-v4';graph=read(source/'catalog.json');cfg=read(source/'configuration.json')
    entities={e['id']:e for e in graph['entities']};decisions=[]
    # These are explicit offline review decisions. A final attraction alone
    # never establishes an exit airport, and unrecorded endpoints stay unknown.
    sourced={
        'au-cn-a10':('林芝 / Nyingchi','拉萨 / Lhasa'),
        'au-cn-b8':('拉萨 / Lhasa','拉萨 / Lhasa'),
        'au-cn-l8':('林芝 / Nyingchi','拉萨 / Lhasa'),
        'au-cn-p11':('林芝 / Nyingchi','拉萨 / Lhasa'),
        'au-cn-p9':('林芝 / Nyingchi','拉萨 / Lhasa'),
        'au-cn-w8':('林芝 / Nyingchi','拉萨 / Lhasa'),
        'jiangnan-5d':('上海 / Shanghai','上海 / Shanghai'),
    }
    for rid,(start,end) in sourced.items():
        route=entities[rid];first=entities[route['module_ids'][0]];last=entities[route['module_ids'][-1]]
        before={k:deepcopy(route[k]) for k in ('start_place','end_place')}
        for key,city,module in [('start_place',start,first),('end_place',end,last)]:
            evidence=[{**e,'quote':module['summary']} for e in module['evidence']]
            route[key]={**route[key],'state':'known','value':city,'evidence':evidence}
        route['facts'].append({'id':rid+'-arrival-departure','key':'arrival_departure',
            'value':{'first_day_city':start,'last_day_city':end,'scope':'Documented reference itinerary endpoints, not confirmed flights, fares or availability'},
            'evidence':route['start_place']['evidence']+route['end_place']['evidence'],'status':'approved','audience':'customer'})
        decisions.append({'route':rid,'before':before,'basis':[first['summary'],last['summary']]})
    # Explicit overview statements support initial cities, but not exit logistics.
    for rid,start in [('en-c9','林芝 / Nyingchi'),('en-d9','林芝 / Nyingchi'),('en-e10','林芝 / Nyingchi'),('en-f11','成都 / Chengdu')]:
        route=entities[rid];fact=next(f for f in route['facts'] if f['key']=='route_outline')
        route['start_place']={**route['start_place'],'state':'known','value':start,'evidence':deepcopy(fact['evidence'])}
        decisions.append({'route':rid,'start':start,'basis':fact['value'],'end':'Unspecified drop-off remains unknown'})
    for route in (e for e in graph['entities'] if e['kind']=='route'):
        if route['id'] not in {d['route'] for d in decisions}:
            decisions.append({'route':route['id'],'start':deepcopy(route['start_place']),'end':deepcopy(route['end_place']),
                'review':'Retained existing evidence or unknown; no inference from a last attraction or a different product'})
    target=OUT/'candidate-v5';target.mkdir(exist_ok=False)
    cfg['name']='业务效果验收 · 全线路起终点复核 V5'
    write(target/'catalog.json',graph);write(target/'configuration.json',cfg)
    write(target/'review.json',{'source':'publishable-v4','scope':'Development data review delegated by user',
        'decisions':decisions,'change':'Same model and methods as V4. Complete source-backed endpoint review across all 20 routes. No keyword runtime branch.'})
    freeze('candidate-v5',26)
    print('Reviewed all 20 route endpoints; unknowns retained.')


if __name__=='__main__':main()
