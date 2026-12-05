"""Read-only evidence of the whole current rehearsal catalogue, not model acceptance."""
import argparse,hashlib,html,json,subprocess
from collections import Counter
from datetime import date,timedelta
from pathlib import Path
from beta.catalog_service import CatalogService
from scripts.lifecycle_catalog import lifecycle_catalog


def probe_price(service,p,as_of):
    result={'id':p.id,'kind':p.kind,'status':p.status,'source_count':len(p.evidence)}
    if p.audience!='customer' or p.status!='approved' or p.kind not in ('reference','retail'):
        return {**result,'result':'not_public_quote'}
    notice=p.eligibility.minimum_notice_days if p.eligibility else 0
    first=max(p.valid_from or as_of,as_of+timedelta(days=notice))
    last=p.valid_until or date(first.year+1,12,31)
    day=first
    while day<=last:
        if (not p.reference_terms or not p.reference_terms.months or day.month in p.reference_terms.months) and (
            not p.eligibility or ((not p.eligibility.weekdays or day.weekday() in p.eligibility.weekdays)
                                  and day not in p.eligibility.excluded_dates)):
            break
        day+=timedelta(days=1)
    if day>last:return {**result,'result':'no_future_date_under_recorded_conditions'}
    party=p.party_min or 1
    q=service.quote(p.product_id,day.isoformat(),party,0,p.group_type if p.group_type!='unknown' else 'shared')
    offer=next((x for x in q['offers'] if x['offer_id']==p.id),None)
    reference=next((x for x in q['references'] if x['offer_id']==p.id),None)
    waiting=any(x['offer_id']==p.id for x in q['customer_prerequisites'])
    state='calculated_fare' if offer else 'conditional_reference' if reference else 'customer_confirmation_required' if waiting else 'not_returned'
    return {**result,'result':state,'probe':{'date':day.isoformat(),'party':party,'group_type':p.group_type},
        'tool_status':q['status'],'missing':q['missing'],
        'unconfirmed':reference.get('unconfirmed_conditions') if reference else None}


def audit(as_of):
    g,manifest=lifecycle_catalog();service=CatalogService(g,today=as_of,mode='sales')
    assets=[]
    for m in g.materials:
        p=Path('private/material-blobs')/m.sha256
        valid=p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==m.sha256
        assets.append({'id':m.id,'status':m.status,'blob_verified':valid,
            'location_state':m.location.state,'season_state':m.season.state})
    routes=[]
    for route in (e for e in g.entities if e.kind=='route'):
        read=service.read([route.id])['items'];intro=service.introduce([route.id]);schedule=service.itinerary(route.id)
        facts=read[0]['facts'] if read else []
        prices=[probe_price(service,p,as_of) for p in g.prices if p.product_id==route.id]
        routes.append({'id':route.id,'names':route.names,'customer_visible':bool(read),
            'dimensions':dict(Counter(f['key'] for f in facts)),
            'facts_with_sources':sum(bool(f['evidence']) for f in facts),'visible_facts':len(facts),
            'introduction':{'status':intro['status'],'items':len(intro.get('items',[])),
                'text':sum(i['kind']=='text' for i in intro.get('items',[])),
                'images':sum(i['kind']=='material' for i in intro.get('items',[])),
                'missing':intro.get('missing_items',intro.get('missing',[]))},
            'itinerary':{'state':schedule['state'],'coverage':schedule['coverage']},
            'prices':prices,'price_results':dict(Counter(p['result'] for p in prices)),
            'pending_financial_terms':[t.id for t in g.financial_terms if t.product_id==route.id and t.status in ('imported','conflict')]})
    from scripts.run_lifecycle_population import runtime_fingerprint
    return {'as_of':as_of.isoformat(),'baseline_commit':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),
        'candidate_runtime_fingerprint':runtime_fingerprint(),
        'scope':'Current local rehearsal graph from 2026-12-02 production snapshot plus explicit test reviews; not a fresh live export or supplier approval.',
        'catalogue_sha256':hashlib.sha256(g.model_dump_json().encode()).hexdigest(),
        'production_source_sha256':manifest['source_sha256'],'routes':routes,'assets':assets,
        'summary':{'routes':len(routes),'complete_introduction_packages':sum(r['introduction']['status']=='success' for r in routes),
            'introduction_items':sum(r['introduction']['items'] for r in routes),'materials':len(assets),
            'verified_materials':sum(a['blob_verified'] for a in assets),
            'price_probe_results':dict(Counter(p['result'] for r in routes for p in r['prices']))},
        'limitations':['One valid query per price is a reachability check, not exhaustive price acceptance.',
            'Activity records do not prove overnight, transport, independent sale or composition feasibility.',
            'Source existence is not supplier verification; original quotes and trial decisions remain separate.',
            'No model calls or real-customer delivery; complete dialogue acceptance remains pending.']}


def main():
    p=argparse.ArgumentParser();p.add_argument('--as-of',type=date.fromisoformat,required=True)
    p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    report=audit(a.as_of);a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    esc=lambda x:html.escape(str(x));rows=[]
    for r in report['routes']:
        c=r['itinerary']['coverage'];rows.append('<tr>'+''.join('<td>'+esc(x)+'</td>' for x in [
            next(iter(r['names'].values())),r['introduction']['status']+' / '+str(r['introduction']['items']),
            c['scheduled_days'],json.dumps(c['documented_days_by_dimension'],ensure_ascii=False),
            json.dumps(r['price_results'],ensure_ascii=False),len(r['pending_financial_terms'])])+'</tr>')
    page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>全线路资料可用性核对</title><style>body{font:16px/1.7 system-ui;max-width:1150px;margin:30px auto;padding:20px;color:#243448}table{border-collapse:collapse}td,th{border:1px solid #ccd7df;padding:10px;vertical-align:top}.scroll{overflow:auto}pre{white-space:pre-wrap}</style><h1>全线路资料可用性核对</h1><p>'+esc(report['scope'])+'</p><p>核对基准 '+esc(report['as_of'])+'；模型测试新增0次。</p><pre>'+esc(json.dumps(report['summary'],ensure_ascii=False,indent=2))+'</pre><div class="scroll"><table><tr><th>线路</th><th>介绍包/项目</th><th>逐日模块</th><th>各维度已记录天数</th><th>报价可访问性</th><th>待审费用条件</th></tr>'+''.join(rows)+'</table></div><p>报价分类：calculated_fare=按当前条件计算；conditional_reference=仍有待核实条件的参考价；customer_confirmation_required=须先向客户说明并确认；不是库存或预订确认。</p><ul>'+''.join('<li>'+esc(x)+'</li>' for x in report['limitations'])+'</ul><p><a href="'+esc(a.output.name)+'">完整逐条记录</a></p></html>'
    a.output.with_suffix('.html').write_text(page,encoding='utf8')
    print(json.dumps(report['summary'],ensure_ascii=False))


if __name__=='__main__':main()
