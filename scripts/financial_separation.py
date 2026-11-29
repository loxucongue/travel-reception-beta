"""Apply explicitly reviewed source splits once during migration, never at reply time."""
from beta.catalog import CatalogFact,FinancialTerm


def apply_financial_separation(graph,manifest):
    evidence_log=[]
    for decision in manifest['decisions']:
        entity=next(e for e in graph.entities if e.id==decision['entity_id'])
        fact=next(f for f in entity.facts if f.id==decision['fact_id'])
        if fact.value!=decision['value'] or [e.model_dump(mode='json') for e in fact.evidence]!=decision['evidence']:
            raise ValueError('Financial separation source changed: '+fact.id)
        entity.facts.remove(fact)
        for index,part in enumerate(decision['retain']):
            if not isinstance(part['value'],str) or part['value'] not in fact.value:
                raise ValueError('Retained fact must be an exact source excerpt')
            entity.facts.append(CatalogFact(id=fact.id+':retained:'+str(index),key=part['key'],
                value=part['value'],evidence=[e.model_copy(update={'quote':part['value']}) for e in fact.evidence],scope=fact.scope,audience=fact.audience,
                status='imported',valid_from=fact.valid_from,valid_until=fact.valid_until))
        for index,term in enumerate(decision['terms']):
            graph.financial_terms.append(FinancialTerm(**{**term,'id':entity.id+':'+fact.id+':term:'+str(index),
                'product_id':entity.id,'evidence':fact.evidence,'audience':fact.audience,'status':'imported'}))
        if decision.get('price_reference') and not entity.offer_ids:
            raise ValueError('Fare prose removed without a linked price scheme')
        evidence_log.append({'entity_id':entity.id,'fact_id':fact.id,'classification':'financial_separation',
            'reason':'financial terms separated from product description',
            'original':fact.model_dump(mode='json'),'price_ids':entity.offer_ids if decision.get('price_reference') else [],
            'policy_review':decision.get('policy_review'),'itinerary_reference':decision.get('itinerary_reference'),
            'shared_term_id':decision.get('reuse_financial_term'),'status':'pending_business_review'})
    graph.financial_terms.extend(FinancialTerm.model_validate({**t,'status':'imported'}) for t in manifest['shared_terms'])
    return evidence_log
