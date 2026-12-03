"""Calendar calculations over product records; no intent or availability inference."""
from datetime import date


def _month_day(value):
    if not isinstance(value,str) or len(value)!=5:
        raise ValueError('Expected MM-DD')
    parsed=date.fromisoformat('2000-'+value)
    return (parsed.month,parsed.day)


def check_operating_date(facts, departure):
    day=date.fromisoformat(departure) if isinstance(departure,str) else departure
    matches=[]; unknown=[]; evidence=[]; checked=[]
    for fact in facts:
        evidence.extend(fact['evidence'])
        value=fact.get('value')
        conditions=value.get('documented_conditions') if isinstance(value,dict) else None
        if not isinstance(conditions,dict):
            unknown.append({'fact_id':fact['id'],'field':'operating_conditions','reason':'missing_or_invalid'})
            continue
        years=conditions.get('years')
        if not isinstance(years,list) or not years or any(type(y) is not int for y in years):
            unknown.append({'fact_id':fact['id'],'field':'years','reason':'missing_or_invalid'})
            continue
        if day.year not in years:
            unknown.append({'fact_id':fact['id'],'field':'years','reason':'outside_documented_years'})
            continue
        for field in ('unavailable_ranges','holiday_ranges','advisor_months'):
            values=conditions.get(field)
            if not isinstance(values,list):
                unknown.append({'fact_id':fact['id'],'field':field,'reason':'missing_or_invalid'})
                continue
            try:
                hits=[]
                for value in values:
                    if field=='advisor_months':
                        if type(value) is not int or not 1<=value<=12:
                            raise ValueError('Invalid month')
                        hit=day.month==value
                    else:
                        if not isinstance(value,list) or len(value)!=2:
                            raise ValueError('Invalid range')
                        start,end=map(_month_day,value); current=(day.month,day.day)
                        hit=start<=current<=end if start<=end else current>=start or current<=end
                    if hit: hits.append(value)
                checked.append({'fact_id':fact['id'],'field':field})
                matches.extend({'fact_id':fact['id'],'field':field,'value':v} for v in hits)
            except (ValueError,TypeError):
                unknown.append({'fact_id':fact['id'],'field':field,'reason':'invalid_condition'})
    if not facts: unknown.append({'field':'operating_conditions','reason':'missing'})
    return {'status':'insufficient_data' if unknown else 'success',
        'departure':day.isoformat(),'matches':matches,'unknown':unknown,'checked':checked,
        'evidence':evidence,'price_confirmed':False,'inventory_confirmed':False,
        'interpretation':'Inclusive product-specific calendar checks, not general public holidays. Matches and unknown fields may coexist. No match means only that the checked restrictions did not match; it does not establish a normal price, sale, stock or booking. quote is required for price eligibility. All source records are retained; conflicting records need clarification.'}
