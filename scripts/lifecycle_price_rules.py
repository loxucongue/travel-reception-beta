"""Compile known legacy condition fields into existing typed Beta price rules.

Engineering rehearsal decisions only. Unknown conditions remain unexecutable.
Original price documents and the decision manifest are preserved.
"""
from datetime import timedelta
from decimal import Decimal
from beta.catalog import PriceEligibility, PriceCalculation, PriceAdjustment, FinancialTerm


def apply_content_review(graph, review):
    """Apply source-checked migration decisions, never runtime semantic rules.

    Old facts remain retired with their original evidence. Extracted non-price
    terms keep exact source excerpts; all money calculations stay in prices.
    """
    import hashlib
    import json
    from beta.catalog import CatalogFact
    if not review.get('trial_only') or review.get('business_approved'):
        raise ValueError('Expected a rehearsal-only content review')
    decisions=[]
    for entry in review['entries']:
        entity=next(e for e in graph.entities if e.id==entry['product'])
        price_records={p.id:p for p in graph.prices if p.product_id==entity.id}
        for requirement in entry.get('required_price_records',[]):
            price=price_records.get(requirement['id'])
            if price is None:
                raise ValueError('Reviewed replacement price missing: '+requirement['id'])
            price_digest=hashlib.sha256(json.dumps(price.model_dump(mode='json'),ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            if price_digest!=requirement['sha256']:
                raise ValueError('Reviewed replacement price changed: '+requirement['id'])
        facts={f.id:f for f in entity.facts}
        retired=[]
        for item in entry['retire']:
            fact=facts[item['id']]
            raw=fact.model_dump(mode='json')
            digest=hashlib.sha256(json.dumps(raw,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            if digest!=item['sha256']:
                raise ValueError('Reviewed source changed: '+item['id'])
            retired.append(raw)
        retired_ids={f['id'] for f in retired}
        if any(i.product_id==entity.id and any(x.kind=='fact' and x.reference_id in retired_ids for x in i.items)
               for i in graph.introductions):
            raise ValueError('Review must first replace introduction references')
        def evidence(item):
            source=facts[item['source']]
            if (source.audience!='customer' or source.status!='approved' or
                    not isinstance(source.value,str) or item['excerpt'] not in source.value):
                raise ValueError('Extraction is not an approved customer source excerpt')
            return [e.model_copy(update={'quote':item['excerpt']}) for e in source.evidence]
        new_facts=[CatalogFact(id=item['id'],key=item['key'],value=item['excerpt'],
            evidence=evidence(item),scope=facts[item['source']].scope.model_copy(deep=True),
            valid_from=facts[item['source']].valid_from,valid_until=facts[item['source']].valid_until,
            audience='customer',status='approved') for item in entry.get('facts',[])]
        applicable=[p for p in graph.prices if p.product_id==entity.id and p.status=='approved' and
                    p.audience=='customer' and p.valid_from and p.valid_until]
        if entry.get('terms') and not applicable:raise ValueError('Reviewed content has no dated price record')
        terms=[]
        for item in entry.get('terms',[]):
            # A supplement and its seasonal/party conditions may occupy separate
            # source spans. Validate every span, preserving both in the term;
            # never keep a bare amount while silently dropping applicability.
            conditions=item.get('condition_excerpts',[])
            proof=evidence(item)
            for condition in conditions:
                proof.extend(evidence(condition))
            terms.append(FinancialTerm(id=item['id'],product_id=entity.id,kind=item['kind'],
                description=item['excerpt'],amount=item['amount'],currency=item['currency'],unit=item['unit'],
                conditions=[c['excerpt'] for c in conditions] or [item['excerpt']],
                valid_from=min(p.valid_from for p in applicable),
                valid_until=max(p.valid_until for p in applicable),evidence=proof,
                audience='customer',status='approved',
                calculation={'offer_ids':item['calculation_offer_ids'],'evidence':proof,'status':'approved'}
                    if item.get('calculation_offer_ids') else None))
        if ({f.id for f in new_facts}&set(facts) or
                {t.id for t in terms}&{t.id for t in graph.financial_terms}):
            raise ValueError('Reviewed extraction ID collision')
        for item in entry['retire']:facts[item['id']].status='retired'
        entity.facts.extend(new_facts);graph.financial_terms.extend(terms)
        decisions.append({'product':entity.id,'reason':entry['reason'],'originals':retired,
            'new_facts':[f.model_dump(mode='json') for f in new_facts],
            'new_terms':[t.model_dump(mode='json') for t in terms],'business_approved':False})
    return decisions


def convert_prices(graph):
    allowed={'weekday','weekdays','minimum_notice_days','advisor_months','review_months','review_reason',
        'holiday_ranges','unavailable_ranges','private_departure_min_party_size','group_pricing',
        'single_supplement_cny','reference_base_price','fixed_departure','advisory'}
    converted=[]; decisions=[]
    for price in graph.prices:
        if not price.conditions:
            converted.append(price);continue
        original=price.model_dump(mode='json')
        conditions=price.conditions
        c=conditions[0].value if len(conditions)==1 and conditions[0].key=='pricing_conditions' else None
        group_keys={'source_ref','private_from','discounts_per_person','private_supplements_per_person','no_additional_early_booking'}
        if (not isinstance(c,dict) or set(c)-allowed or c.get('advisory') or
            not price.valid_from or not price.valid_until or price.amount is None or
            price.audience!='customer' or price.kind!='retail' or price.status in ('retired','conflict') or
            not price.party_min or not price.party_max or
            (isinstance(c,dict) and (not isinstance(c.get('group_pricing',{}),dict) or set(c.get('group_pricing',{}))-group_keys))):
            converted.append(price); decisions.append({'price':price.id,'status':'requires_review'});continue
        from beta.operating_dates import _month_day
        ranges=[(_month_day(a),_month_day(b)) for a,b in c.get('holiday_ranges',[])+c.get('unavailable_ranges',[])]
        excluded=set(price.eligibility.excluded_dates if price.eligibility else [])
        day=price.valid_from
        months=set(c.get('advisor_months',[])+c.get('review_months',[]))
        while day<=price.valid_until:
            md=(day.month,day.day)
            if day.month in months or any(a<=md<=b if a<=b else md>=a or md<=b for a,b in ranges):excluded.add(day)
            day+=timedelta(days=1)
        weekdays=c.get('weekdays',price.eligibility.weekdays if price.eligibility else []) or ([c['weekday']] if c.get('weekday') is not None else [])
        proof=price.evidence+[e for cond in conditions for e in cond.evidence]
        notice=max(c.get('minimum_notice_days',0),price.eligibility.minimum_notice_days if price.eligibility else 0)
        group=c.get('group_pricing',{})
        outputs=[]
        for count in range(price.party_min,price.party_max+1):
            adjustments=[]
            if group:
                discount=group.get('discounts_per_person',{}).get(str(count))
                supplement=group.get('private_supplements_per_person',{}).get(str(count)) if price.group_type=='private' else 0
                if discount is None or supplement is None:continue
                # A zero private supplement in a shared fare is not evidence
                # that a different, private-group fare has no supplement.
                adjustments=[PriceAdjustment(label=label,amount=value) for label,value in
                    [('private group supplement',Decimal(str(supplement))),
                     ('party discount',-Decimal(str(discount)))] if value]
            calculation=PriceCalculation(base_amount=price.amount,adjustments=adjustments,evidence=proof,status='approved')
            new=price.model_copy(deep=True)
            new.id=price.id+':party-'+str(count);new.party_min=new.party_max=count
            new.amount=calculation.final_amount;new.calculation=calculation;new.conditions=[]
            new.eligibility=PriceEligibility(weekdays=weekdays,minimum_notice_days=notice,
                excluded_dates=sorted(excluded),evidence=proof,status='approved')
            outputs.append(new)
        if not outputs:
            converted.append(price);decisions.append({'price':price.id,'status':'missing_party_calculation'});continue
        converted.extend(outputs)
        supplement=c.get('single_supplement_cny')
        if supplement is not None:
            graph.financial_terms.append(FinancialTerm(id=price.id+':room-supplement',product_id=price.product_id,
                kind='room_supplement',description='Source single-room supplement; not included in the fare calculation.',
                amount=Decimal(str(supplement)),currency=price.currency,unit='person_trip',
                conditions=['Only when this price and a single room apply; do not add automatically.'],
                valid_from=price.valid_from,valid_until=price.valid_until,evidence=proof,audience='customer',status='approved',
                calculation={'offer_ids':[p.id for p in outputs],'evidence':proof,'status':'approved'}))
        decisions.append({'price':price.id,'status':'compiled_for_trial','original':original,
            'outputs':[p.id for p in outputs],'excluded_dates':len(excluded),'supplier_approved':False})
    graph.prices=converted
    replacements={d['price']:d['outputs'] for d in decisions if d['status']=='compiled_for_trial'}
    for entity in graph.entities:
        entity.offer_ids=[new for old in entity.offer_ids for new in replacements.get(old,[old])]
    return decisions
