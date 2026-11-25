"""Convert structured legacy price tables, preserving exceptions as conditions.

No language classification here: source fields are business data. Imported offers
are rehearsal candidates, never silently approved. Unstructured prices stay in
their source facts until reviewed into this schema.
"""
from datetime import date
from decimal import Decimal
from beta.domain import Offer


def extract_offers(raw,source):
    result=[];rid=raw['route_variant']
    def add(key,start,end,amount,conditions,party_min=1,party_max=6,mode='shared',pointer=''):
        result.append(Offer(id=rid+':'+key,route_id=rid,title=raw['name']+' '+key,
            valid_from=date.fromisoformat(start),valid_until=date.fromisoformat(end),service_mode=mode,
            party_min=party_min,party_max=party_max,per_person=str(amount),conditions=conditions,
            evidence=[source.model_copy(update={'pointer':pointer})]))
    seasonal=raw.get('seasonal_pricing',{})
    shared={k:seasonal[k] for k in ('minimum_notice_days','weekday','advisor_months','review_months','review_reason',
        'holiday_ranges','unavailable_ranges','private_departure_min_party_size','group_pricing') if k in seasonal}
    operating=seasonal.get('operating_periods',[])
    for i,band in enumerate(seasonal.get('bands',[])):
        for year in seasonal.get('years',[]):
            for j,(start,end) in enumerate(band['ranges']):
                lo,hi=f'{year}-{start}',f'{year}-{end}'
                intervals=[(max(lo,a),min(hi,b)) for a,b in operating] if operating else [(lo,hi)]
                for n,(a,b) in enumerate(intervals):
                    if a>b:continue
                    add(f'band-{i}-{year}-{j}-{n}',a,b,band['price_cny'],
                        {**shared,'single_supplement_cny':band.get('single_supplement_cny'),'reference_base_price':True},
                        pointer=f'/seasonal_pricing/bands/{i}')
    for field in ('departures','special_departures'):
        for i,dep in enumerate(seasonal.get(field,[])):
            add(f'{field}-{i}',dep['date'],dep['date'],dep['price_cny'],
                {'minimum_notice_days':seasonal.get('minimum_notice_days',0),'advisory':dep.get('advisory',''),
                 'single_supplement_cny':dep.get('single_supplement_cny'),'fixed_departure':True},
                party_min=dep.get('minimum_party_size',1),pointer=f'/seasonal_pricing/{field}/{i}')
    pricing=raw.get('party_pricing',{});availability=raw.get('departure_availability',{})
    if pricing and availability:
        for year in availability.get('years',[]):
            for i,(start,end) in enumerate(availability.get('ranges',[])):
                common={k:availability[k] for k in ('weekdays','minimum_notice_days','private_departure_min_party_size') if k in availability}
                progression=pricing.get('discount_progression',{})
                for party in range(1,pricing['auto_quote_party_size_max']+1):
                    discount=0
                    if progression and party>=progression['starts_at']:
                        discount=(1+(party-progression['starts_at'])//progression['party_size_step'])*progression['amount_step_cny']
                    base=Decimal(str(pricing['base_price_cny']))-discount
                    cond={**common,'discount_applied_cny':discount,'no_extra_discount':True}
                    add(f'shared-{year}-{i}-{party}',f'{year}-{start}',f'{year}-{end}',base,cond,party,party,
                        pointer='/party_pricing')
                    # No extrapolation of odd-person private supplements.
                    supplement=pricing.get('private_supplements_per_person',{}).get(str(party))
                    if supplement is not None:
                        add(f'private-{year}-{i}-{party}',f'{year}-{start}',f'{year}-{end}',base+Decimal(str(supplement)),
                            {**cond,'private_supplement_cny':supplement,'weekdays':[]},party,party,'private','/party_pricing')
    return result
