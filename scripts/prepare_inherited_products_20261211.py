"""Prepare source dependency review only. Never activate or write a catalogue DB."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from beta.catalog import Catalog

PRODUCTS={'au-cn-a10':'tibet_overview_10d','au-cn-b8':'tibet_essence_8d',
          'au-cn-l8':'tibet_linzhi_8d','au-cn-p11':'peach_11d_2027',
          'au-cn-p9':'peach_9d_2027','au-cn-w8':'tibet_winter_8d'}


def prepare(graph, snapshot, source_hash, run_id):
    draft=deepcopy(graph);reviews=[]
    entities={e['id']:e for e in draft['entities']}
    routes=snapshot['skills']['routes']
    for new, old in PRODUCTS.items():
        entity=entities[new];route=routes[old]
        entity['status']='imported'
        fact_reviews=[]
        for index, fact in enumerate(route['facts']):
            # A legacy fact may mix source prose and methods: unreviewed text
            # remains imported, never silently approved as a product promise.
            reference={'source_id':'production-runs-private.json','sha256':source_hash,
                'pointer':f'run:{run_id}/input_snapshot/skills/routes/{old}/facts/{index}',
                'quote':fact['text'],'source_kind':'business_document'}
            id=f'{new}-inherited-{index}'
            entity['facts'].append({'id':id,'key':'inherited_source_excerpt','value':fact['text'],
                'scope':{'product_ids':[new]},'audience':'internal','status':'imported','evidence':[reference]})
            fact_reviews.append({'draft_fact_id':id,'legacy_fact_id':fact['id'],
                'original_source_ref':fact.get('source_ref'),
                'status':'requires_fact_method_separation_and_current_conditions_review'})
        groups=[]
        for index, key in enumerate(route.get('introduction_sequence',[])):
            group=route['groups'].get(key)
            if group is None:raise ValueError('Missing ordered introduction group: '+old+'/'+key)
            groups.append({'order':index+1,'source_group':key,'text':group.get('text',''),
                'asset_keys':group.get('assets',[]),'source_fact_ids':group.get('evidence',[]),
                'source_pointer':f'run:{run_id}/input_snapshot/skills/routes/{old}/groups/{key}',
                'status':'not_renderable_until_material_and_fact_review'})
        reviews.append({'product_id':new,'referenced_product':old,'source_version':route.get('version'),
            'facts':fact_reviews,'ordered_introduction':groups,
            'pricing_source':{key:deepcopy(route.get(key)) for key in
                ('party_pricing','seasonal_pricing','departure_availability','quote_policy')},
            'price_scripts':[{'id':s['id'],'text':s['answer_text'],'status':s.get('status'),
                'party_size_min':s.get('party_size_min'),'party_size_max':s.get('party_size_max')}
                for s in route['scripts'] if s['id'].startswith('price')],
            'review_order':['Compare current HTML overrides and inherited product scope',
                'Separate statements of facts from communication methods and old promises',
                'Verify years, dates, party tiers, group types, inclusions and room supplements',
                'Keep legacy low-price commitments separate from new-guest offers',
                'Match actual media content/hash; never assume asset key identifies a new file'],
            'permission':'Awaiting specific legacy-dependency restoration decision; offline draft only'})
    validated=Catalog.model_validate(draft).model_dump(mode='json')
    assert validated['prices']==Catalog.model_validate(graph).model_dump(mode='json')['prices']
    return validated,reviews


def main():
    source=ROOT/'private/input-comparison-20261211/production-runs-private.json'
    raw=json.loads(source.read_text(encoding='utf8'));run=next(r for r in raw['runs'] if r['id']==15900)
    snapshot=json.loads(run['input_snapshot'])
    graph=json.loads((ROOT/'private/advisor-history-20261211/catalog.json').read_text(encoding='utf8'))
    sha=hashlib.sha256(source.read_bytes()).hexdigest()
    draft,reviews=prepare(graph,snapshot,sha,run['id'])
    out=ROOT/'private/inherited-products-review-20261211'
    if out.exists():raise ValueError('Preserve prepared review')
    out.mkdir()
    result={'status':'offline_unapproved_dependency_review','source_sha256':sha,'source_run':run['id'],
        'inheritance_source':'business-html-20261206/4-sections.json#4-s3',
        'products':reviews,'database_written':False,'model_evaluation_eligible':False}
    (out/'draft-catalog.json').write_text(json.dumps(draft,ensure_ascii=False,indent=2),encoding='utf8')
    (out/'source-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'draft_products':len(reviews),'source_excerpts':sum(len(r['facts']) for r in reviews),
        'ordered_groups':sum(len(r['ordered_introduction']) for r in reviews),
        'price_scripts':sum(len(r['price_scripts']) for r in reviews),'effective_import':False},ensure_ascii=False))


if __name__=='__main__':main()
