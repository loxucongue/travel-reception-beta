"""Source-locked migration decisions; no runtime destination-specific logic."""
from beta.catalog import CatalogPrice, PricePrerequisite, FinancialTerm
from scripts.lifecycle_reference_review import source_hash


def apply_prerequisite_review(graph,review):
    if review.get('trial_only') is not True or review.get('business_approved') is not False:
        raise ValueError('Prerequisite conversion is rehearsal only')
    decisions=[]
    for row in review['entries']:
        price=next(p for p in graph.prices if p.id==row['price_id'])
        raw=price.model_dump(mode='json')
        if source_hash(raw)!=row['sha256'] or price.audience!='customer' or price.kind!='retail' or price.status!='approved':
            raise ValueError('Reviewed prerequisite source changed')
        if len(price.conditions)!=1 or price.conditions[0].key!='pricing_conditions' or price.prerequisites:
            raise ValueError('Expected a single reviewed legacy pricing condition')
        legacy=price.conditions[0]
        fields=legacy.value
        if (set(fields)!={'advisory','single_supplement_cny','fixed_departure'} or fields['fixed_departure'] is not True
                or not price.valid_from or price.valid_from!=price.valid_until or not price.eligibility):
            raise ValueError('All recorded legacy conditions must be preserved explicitly')
        requirement=PricePrerequisite(id=row['requirement_id'],description=fields['advisory'],
            evidence=[e.model_copy(update={'quote':fields['advisory']}) for e in legacy.evidence],status='approved')
        converted=CatalogPrice.model_validate({**raw,'conditions':[],'prerequisites':[requirement.model_dump(mode='json')]})
        term=FinancialTerm(id=price.id+':room-supplement',product_id=price.product_id,kind='room_supplement',
            description='Source single-room supplement; not included in the fare calculation.',amount=fields['single_supplement_cny'],
            currency=price.currency,unit='person_trip',conditions=['Only when this dated offer and a single room apply; do not add automatically.'],
            valid_from=price.valid_from,valid_until=price.valid_until,evidence=legacy.evidence,audience='customer',status='approved')
        if any(t.id==term.id for t in graph.financial_terms):raise ValueError('Duplicate supplementary fee')
        graph.prices=[converted if p.id==price.id else p for p in graph.prices]
        graph.financial_terms.append(term)
        decisions.append({'price_id':price.id,'original':raw,'replacement':converted.model_dump(mode='json'),
            'supplement':term.model_dump(mode='json'),'reason':row['reason'],'business_approved':False})
    return decisions
