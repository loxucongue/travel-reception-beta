"""Lossless structural migration; old instructions remain archived, not executed."""
import hashlib,json,re
from pathlib import Path
from beta.domain import Route,Fact,ContentModule,Scenario,Evidence


def normalize_route(path, source_root):
    path,source_root=Path(path),Path(source_root)
    raw=path.read_bytes();p=json.loads(raw)
    source=Evidence(source_id=path.relative_to(source_root).as_posix(),sha256=hashlib.sha256(raw).hexdigest(),source_kind='legacy_release')
    def evidence(pointer, quote=''):
        return source.model_copy(update={'pointer':pointer,'quote':quote})
    route_id=p['route_variant'];groups=p.get('content_groups',{})
    order=p.get('content_sequence',[])
    facts=[Fact(id=f['id'],topic=f['id'].rsplit('.',1)[-1],text=f['text'],
        evidence=[evidence('/knowledge_facts/'+str(i),f.get('source_ref',''))]) for i,f in enumerate(p.get('knowledge_facts',[]))]
    modules=[ContentModule(id=k,purpose=g.get('purpose',k),reference_text=g.get('approved_text',''),
        fact_ids=g.get('evidence_refs',[]),material_ids=g.get('asset_keys',[]),
        usage='introduction' if g.get('initial_delivery') else 'reference',
        source_order=order.index(k) if k in order else None,evidence=[evidence('/content_groups/'+k)]) for k,g in groups.items()]
    scenarios=[]
    for i,f in enumerate(p.get('fixed_answers',[])):
        scenarios.append(Scenario(id=f.get('id',str(i)),topic=f.get('name',f.get('id','')),
            customer_example='\n'.join(f.get('positive_examples',[])),
            handling_method=f.get('usage_note',''),reference_answer=f.get('answer_text',''),
            fact_ids=f.get('fact_ids',[]),route_ids=[route_id],exclusions=f.get('negative_examples',[]),
            evidence=[evidence('/fixed_answers/'+str(i),f.get('source_ref',''))]))
    keys=sorted({k for g in groups.values() for k in g.get('asset_keys',[])})
    fact_ids={f.id for f in facts}
    unknown=sorted({k for m in modules for k in m.fact_ids}-fact_ids)
    match=re.search(r'_(\d+)d(?:_|$)',route_id)
    # Mapping is product metadata, not a classifier of customers' utterances.
    destinations={'beijing_micro_5d':['北京'],'yunnan_tw_8d':['云南']}.get(route_id,['西藏'])
    mapped={'schema_version','package_version','route_variant','name','selection_aliases','knowledge_facts','content_groups','content_sequence','fixed_answers'}
    archived=sorted(set(p)-mapped)
    unresolved=[]
    # This source field is explicitly an old control-policy document, even though
    # the legacy package stored it among facts. Keep it for audit, not retrieval.
    for fact in facts:
        if fact.id==route_id+'.rules':
            fact.status='conflict'
            unresolved.append({'kind':'mixed_fact_and_policy','fact_id':fact.id,
                'action':'Separate product constraints from legacy conversation and scheduling instructions'})
    if unknown:unresolved.append({'kind':'external_fact_references','ids':unknown})
    if any(k in p for k in ('ai_guidance','routing_guidance','large_party','intake')):
        unresolved.append({'kind':'legacy_policy_separation','fields':[k for k in ('ai_guidance','routing_guidance','large_party','intake') if k in p],
            'action':'Archive original; review business constraints separately. Do not inject old orchestration instructions.'})
    return Route(id=route_id,name=p['name'],source_version=p.get('package_version','unknown'),aliases=p.get('selection_aliases',[]),
        destinations=destinations,days=int(match[1]) if match else None,facts=facts,modules=modules,scenarios=scenarios,
        material_ids=keys,source=source,unresolved=unresolved,archived_fields=archived)


def build_catalog(source_root, enabled_routes, destination):
    from beta.price_import import extract_offers
    source_root=Path(source_root);routes=[];missing=[];offers=[]
    for route_id in enabled_routes:
        path=source_root/'1'/route_id/'route-package.json'
        if not path.is_file():missing.append(route_id);continue
        route=normalize_route(path,source_root)
        prices=extract_offers(json.loads(path.read_text(encoding='utf8')),route.source)
        route.offer_ids=[p.id for p in prices]
        if not prices:route.unresolved.append({'kind':'price_normalization','action':'Source prices retained in facts/scenarios; reviewed structured offers required'})
        offers.extend(p.model_dump(mode='json') for p in prices)
        routes.append(route.model_dump(mode='json'))
    catalog={'schema_version':1,'source':'China2Go current deployed routes','enabled_route_ids':enabled_routes,
        'routes':routes,'offers':offers,'missing_routes':missing,'business_acceptance':'pending',
        'counts':{'routes':len(routes),'offers':len(offers),'facts':sum(len(r['facts']) for r in routes),
            'modules':sum(len(r['modules']) for r in routes),'scenarios':sum(len(r['scenarios']) for r in routes),
            'material_references':len({k for r in routes for k in r['material_ids']})}}
    path=Path(destination);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(catalog,ensure_ascii=False,indent=2),encoding='utf8')
    return catalog
