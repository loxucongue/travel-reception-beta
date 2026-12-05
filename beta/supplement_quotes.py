"""Arithmetic over public, reviewed fare-linked charges, never free-form amounts.

The caller chooses the hypothetical service; code checks records and computes.
No charge, room assignment, booking or customer preference is created here.
"""
from datetime import date
from decimal import Decimal


def supplement_scenarios(quotation, selections, product_id, departure, window, party_size, today):
    from beta.catalog_actions import SupplementSelection
    selections=[SupplementSelection.model_validate(s) for s in selections]
    if len({s.term_id for s in selections}) != len(selections):
        raise ValueError('Duplicate supplement selection')
    terms={t['id']:t for t in quotation.get('financial_terms',[])}
    scope='Conditional arithmetic for the selected charges and this fare only. Not an automatic charge, a room assignment, a successful room share, a waiver for an unselected charge, a booking or the full trip cost.'
    result={'status':'insufficient_data','scope':scope,'calculations':[],
            'missing':[],'not_checked':['inventory','room_assignment','roommate_availability'],
            'booking':False}
    # Unknown/internal/non-applicable IDs have the same public result.
    if any(s.term_id not in terms for s in selections):
        result['missing']=['approved_applicable_charge'];return result
    if party_size is None:
        result['missing']=['party_size_for_charge_calculation'];return result
    if any(s.quantity>party_size for s in selections):
        result['missing']=['charge_quantity_exceeds_party'];return result
    if sum(terms[s.term_id]['kind']=='room_supplement' for s in selections)>1:
        result['missing']=['choose_one_room_supplement_scenario'];return result
    if any(not (terms[s.term_id].get('calculation') or {}).get('status')=='approved' for s in selections):
        result['missing']=['reviewed_charge_calculation'];return result
    candidates=quotation.get('offers',[])+quotation.get('conditional_offers',[])
    gaps=set()
    for offer in candidates:
        fare_total=offer.get('total')
        if fare_total is None:fare_total=(offer.get('scenario_total') or {}).get('amount')
        if fare_total is None:
            gaps.add('calculated_fare');continue
        items=[];bad=False
        first=last=date.fromisoformat(departure) if departure else None
        if not first:
            first=max(date.fromisoformat(offer['valid_from']),today)
            last=date.fromisoformat(offer['valid_until'])
            if window:
                start=window['start'];end=window['end']
                first=max(first,start if isinstance(start,date) else date.fromisoformat(start))
                last=min(last,end if isinstance(end,date) else date.fromisoformat(end))
        for selection in selections:
            term=terms[selection.term_id]
            calc=term['calculation']
            if (offer['offer_id'] not in calc['offer_ids'] or term['product_id']!=product_id or
                    term['currency']!=offer['currency'] or term['unit'] not in ('person_trip','room') or
                    not term['valid_from'] or not term['valid_until'] or
                    not date.fromisoformat(term['valid_from'])<=first<=last<=date.fromisoformat(term['valid_until'])):
                bad=True;gaps.add('charge_fare_or_validity_mismatch');break
            items.append({'term_id':term['id'],'description':term['description'],
                'unit':term['unit'],'quantity':selection.quantity,'unit_amount':term['amount'],
                'amount':str(Decimal(term['amount'])*selection.quantity),
                'currency':term['currency'],'conditions':term['conditions'],
                'evidence':term['evidence']})
        if bad:continue
        extra=sum((Decimal(i['amount']) for i in items),Decimal(0))
        result['calculations'].append({'offer_id':offer['offer_id'],'fare_total':fare_total,
            'currency':offer['currency'],'selected_charges':items,'charges_total':str(extra),
            'fare_plus_selected_charges':str(Decimal(fare_total)+extra),
            'party_size':party_size,'fare_conditions':{k:offer.get(k) for k in
                ('group_type','children','applies_when','unresolved_customer_inputs','reference_only','valid_from','valid_until')},
            'date_scope':{'start':first.isoformat(),'end':last.isoformat()},
            'scope':scope})
    result['missing']=sorted(gaps or ([] if result['calculations'] else ['applicable_calculated_retail_fare']))
    if result['calculations']:result['status']='success'
    return result
