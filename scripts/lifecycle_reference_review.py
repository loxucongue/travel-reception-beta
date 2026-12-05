"""Apply explicit source-locked reference-price decisions for Beta only."""
import hashlib
import json

from beta.catalog import CatalogPrice, ReferencePriceTerms


def source_hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def apply_reference_review(graph, review):
    if review.get('trial_only') is not True or review.get('business_approved') is not False:
        raise ValueError('Reference-price migration is rehearsal only')
    known={p.id:p for p in graph.prices}
    decisions=[]; replacements={}
    for entry in review['entries']:
        original=known[entry['price_id']]
        raw=original.model_dump(mode='json')
        if source_hash(raw)!=entry['sha256']:
            raise ValueError('Reviewed reference-price source changed: '+original.id)
        if original.id in replacements or original.audience!='customer' or original.status!='approved':
            raise ValueError('Duplicate or non-public reference-price source')
        terms=ReferencePriceTerms(**entry['terms'],evidence=original.evidence,status='approved')
        revised={**raw,'kind':'reference','reference_terms':terms.model_dump(mode='json'),
            'conditions':[],'eligibility':None,'calculation':None}
        # Explicit eligibility narrowing is allowed; money and source identity
        # are deliberately not overrideable by this review format.
        if 'party_min' in entry:
            if original.party_min is None or entry['party_min']<original.party_min:
                raise ValueError('Reference review cannot broaden party eligibility')
            revised['party_min']=entry['party_min']
        replacement=CatalogPrice.model_validate(revised)
        replacements[original.id]=replacement
        decisions.append({'price_id':original.id,'reason':entry['reason'],'original':raw,
            'replacement':replacement.model_dump(mode='json'),'business_approved':False})
    graph.prices=[replacements.get(p.id,p) for p in graph.prices]
    return decisions
