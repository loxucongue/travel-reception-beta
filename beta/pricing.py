"""Deterministic applicability and arithmetic; customer meaning stays with Agent."""
from datetime import date
from decimal import Decimal
from beta.domain import Offer


def in_ranges(day,ranges):
    mmdd=day.strftime('%m-%d')
    return any(a<=mmdd<=b if a<=b else mmdd>=a or mmdd<=b for a,b in ranges)


def quote_offers(offers,route_id,departure,party_size,service_mode,children,today,trial=False,special_period='unknown'):
    if service_mode not in ('shared','private','custom'):raise ValueError('Specify shared/private/custom')
    if not 1<=party_size<=99 or not 0<=children<=party_size:raise ValueError('Need actual party size and child count')
    day=date.fromisoformat(departure) if departure else None
    if special_period not in ('unknown','ordinary','holiday'):raise ValueError('Invalid special period')
    if day and day<today:raise ValueError('Departure is in the past')
    candidates=[];excluded=[]
    for raw in offers:
        p=Offer.model_validate(raw)
        if p.route_id!=route_id or p.service_mode!=service_mode or not p.party_min<=party_size<=p.party_max:continue
        if p.status not in (('approved','imported') if trial else ('approved',)):continue
        c=p.conditions;reasons=[]
        if not day and p.valid_until and p.valid_until<today:continue
        if children and c.get('adults_only',True):reasons.append('child_price_not_approved')
        if special_period=='holiday' and c.get('excluded_named_periods'):reasons.append('holiday_price_requires_confirmation')
        if day:
            if p.pricing_basis=='dated' and (not p.valid_from or not p.valid_until or not p.valid_from<=day<=p.valid_until):continue
            if c.get('months') and day.month not in c['months']:continue
            if in_ranges(day,c.get('unavailable_ranges',[])):reasons.append('unavailable_departure')
            if in_ranges(day,c.get('holiday_ranges',[])):reasons.append('holiday_price_requires_confirmation')
            if day.month in c.get('advisor_months',[]) or day.month in c.get('review_months',[]):reasons.append(c.get('review_reason') or 'season_requires_confirmation')
            weekdays=c.get('weekdays',[c['weekday']] if 'weekday' in c else [])
            if weekdays and day.weekday() not in weekdays:
                reasons.append('new_shared_departure_requires_confirmation' if party_size>=c.get('private_departure_min_party_size',100) else 'not_scheduled_departure')
            if (day-today).days<c.get('minimum_notice_days',0):reasons.append('insufficient_notice_requires_confirmation')
        if p.per_person is None:reasons.append('amount_missing')
        if reasons:excluded.append({'offer_id':p.id,'reasons':reasons,'evidence':[e.model_dump(mode='json') for e in p.evidence]});continue
        amount=Decimal(p.per_person);adjustments=[]
        group=c.get('group_pricing',{})
        if group:
            if service_mode=='private':
                supplement=group.get('private_supplements_per_person',{}).get(str(party_size))
                if supplement is None:
                    excluded.append({'offer_id':p.id,'reasons':['private_supplement_missing']});continue
                amount+=Decimal(str(supplement));adjustments.append({'private_supplement':supplement})
            discount=group.get('discounts_per_person',{}).get(str(party_size))
            if discount is None:
                excluded.append({'offer_id':p.id,'reasons':['group_discount_missing']});continue
            amount-=Decimal(str(discount));adjustments.append({'discount':discount})
        candidates.append({'offer_id':p.id,'currency':p.currency,'per_person':str(amount),
            'valid_from':str(p.valid_from) if p.valid_from else None,'valid_until':str(p.valid_until) if p.valid_until else None,
            'conditions':c,'adjustments':adjustments,'status':p.status,'pricing_basis':p.pricing_basis,
            'requires_confirmation':bool(c.get('requires_confirmation') or not day or p.pricing_basis=='current_reference'),
            'evidence':[e.model_dump(mode='json') for e in p.evidence]})
    # A dated special departure has explicit precedence over ordinary seasonal rates.
    if day and any(p['conditions'].get('fixed_departure') for p in candidates):
        candidates=[p for p in candidates if p['conditions'].get('fixed_departure')]
    if not candidates:return {'status':'needs_confirmation','offers':[],'excluded':excluded,'missing':['Applicable approved price'] if not excluded else []}
    return {'status':'reference_range' if not day else 'reference_quote','offers':candidates,
        'excluded':excluded,'missing':['specific_departure_date'] if not day else [],'not_a_booking':True}
