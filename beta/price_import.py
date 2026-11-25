"""Convert structured legacy price tables, preserving exceptions as conditions.

No language classification here: source fields are business data. Imported offers
are rehearsal candidates, never silently approved. Unstructured prices stay in
their source facts until reviewed into this schema.
"""
from datetime import date
from decimal import Decimal
import re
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
                    for party in seasonal.get('group_pricing',{}).get('private_supplements_per_person',{}):
                        add(f'private-band-{i}-{year}-{j}-{n}-{party}',a,b,band['price_cny'],
                            {**shared,'weekday':None,'weekdays':[],'single_supplement_cny':band.get('single_supplement_cny')},
                            int(party),int(party),'private',f'/seasonal_pricing/bands/{i}')
    for field in ('departures','special_departures'):
        for i,dep in enumerate(seasonal.get(field,[])):
            add(f'{field}-{i}',dep['date'],dep['date'],dep['price_cny'],
                {'minimum_notice_days':seasonal.get('minimum_notice_days',0),'advisory':dep.get('advisory',''),
                 'single_supplement_cny':dep.get('single_supplement_cny'),'fixed_departure':True},
                party_min=dep.get('minimum_party_size',1),party_max=min(6,raw.get('large_party',{}).get('minimum',7)-1),pointer=f'/seasonal_pricing/{field}/{i}')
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
    # These are explicit legacy schema adapters, not customer-language rules.
    if rid=='beijing_micro_5d':
        for i,answer in enumerate(raw.get('fixed_answers',[])):
            match=re.fullmatch(r'price_(low|high)_(\d+)_(\d+)',answer.get('id',''))
            if not match:continue
            amount=re.search(r'每人：人民幣¥([\d,]+)',answer['answer_text'])
            single=re.search(r'單人房差：¥([\d,]+)',answer['answer_text'])
            years=sorted(set(re.findall(r'20\d{2}',answer['usage_note'])))
            if not amount or not years:raise ValueError('Beijing source price format changed; review migration')
            intervals=[('07-01','08-31')] if match[1]=='high' else [('01-01','06-30'),('09-01','12-31')]
            for year in years:
                for n,(start,end) in enumerate(intervals):
                    add(f'{answer["id"]}-{year}-{n}',year+'-'+start,year+'-'+end,amount[1].replace(',',''),
                        {'adults_only':True,'standard_days':5,'no_extra_discount':True,
                         'single_supplement_cny':int(single[1].replace(',','')) if single else None,
                         'excluded_named_periods':['春节','五一','十一'],'holiday_calendar_unverified':True,
                         'requires_confirmation':True,'source_conditions':answer['usage_note']},
                        int(match[2]),int(match[3]),'private',f'/fixed_answers/{i}')
    if rid=='yunnan_tw_8d':
        policy=next(f for f in raw['knowledge_facts'] if f['id']==rid+'.price_policy')
        # Preserve the explicit absence of a valid year: these are current
        # references, never executable guarantees for any arbitrary future year.
        expected=('1～6月及9～12月¥7,580','7～8月¥8,980')
        if not all(x in policy['text'] for x in expected):raise ValueError('Yunnan price source changed; review migration')
        for key,amount,months,single in [('low','7580',[1,2,3,4,5,6,9,10,11,12],1350),('high','8980',[7,8],2150)]:
            result.append(Offer(id=rid+':'+key,route_id=rid,title=raw['name']+' '+key,
                service_mode='shared',party_min=1,party_max=6,per_person=amount,pricing_basis='current_reference',
                conditions={'months':months,'adults_only':True,'requires_confirmation':True,'single_supplement_cny':single,
                    'excluded_named_periods':['春节','五一','十一'],'holiday_calendar_unverified':True,'source_conditions':policy['text'],
                    'no_extra_discount':True,'single_traveler_requires_confirmation':True},
                evidence=[source.model_copy(update={'pointer':'/knowledge_facts/'+str(raw['knowledge_facts'].index(policy))})]))
    return result
