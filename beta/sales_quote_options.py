"""Compare adult unit fares without changing the customer's saved composition.

Tariffs come from one released product. A new market-specific tariff needs its
own approved product/version and grant, never a translation of another offer.
"""
from decimal import Decimal


def quote_for_guest(service, arguments, *, verified_acknowledgements, party_bounds):
    args = dict(arguments)
    sizes = args.pop('compare_party_sizes', [])
    scope = args.pop('query_scope')
    result = service.quote(**args, verified_acknowledgements=verified_acknowledgements,
                           party_bounds=party_bounds)
    if sizes and 'quote_kind' in result:
        result['party_comparison'] = _compare(service, args, result, sizes, scope,
                                              verified_acknowledgements)
    return result


def _conditions(offer):
    rule = offer['eligibility']
    return (offer['group_type'], offer['currency'], offer['valid_from'], offer['valid_until'],
            offer['departure'], offer.get('eligible_departure_dates'),
            sorted(p['description'] for p in offer['acknowledged_prerequisites']),
            (sorted(rule['weekdays']), rule['minimum_notice_days'], sorted(rule['excluded_dates']))
            if rule else None)


def _scope_fact(fact):
    # Source excerpts can include adjacent offers. Keep the released fact and
    # all linked qualifiers together, exposing only pointers to their sources.
    projected = {k: fact[k] for k in ('id', 'key', 'value', 'scope', 'valid_from', 'valid_until')}
    projected['evidence'] = [{k: item[k] for k in ('source_id', 'pointer', 'sha256')} for item in fact['evidence']]
    if 'qualifying_facts' in fact:
        projected['qualifying_facts'] = [_scope_fact(f) for f in fact['qualifying_facts']]
    return projected


def _compare(service, args, result, sizes, scope, acknowledgements):
    def gap(reason):
        return {'status': 'insufficient_data', 'reason': reason, 'requested_sizes': sizes,
                'meaning': 'No comparable unit-price difference. Keep the original fare conditions.'}

    if scope != 'current_trip' or args['group_type'] not in ('shared', 'private'):
        return gap('choose_one_group_type_for_current_trip')
    if args['children'] or args['supplements']:
        return gap('cannot_compare_children_or_supplements_as_adults')
    if not result.get('offers') and not result.get('conditional_offers'):
        return gap('matching_retail_fare_required')
    if args['party_size'] and args['party_size'] not in sizes:
        return gap('include_recorded_party_size')
    if (result.get('departure_check') or {}).get('matches'):
        return gap('operating_exception_requires_review')

    product = service.entities[args['product_id']]
    rows, missing = [], []
    first = None
    for count in sizes:
        # Apply precisely the same date, advance notice, party and acknowledgement
        # checks as an ordinary quote. An example can never create a total, a
        # guest fact, or clearance for the conditions of a different offer.
        example = service.quote(product['id'], args['departure'], count, 0,
                                args['group_type'], args['departure_window'],
                                verified_acknowledgements=acknowledgements)
        fares = example.get('offers', [])
        if len(fares) > 1:
            return gap('ambiguous_retail_fares_narrow_departure_or_review_overlap')
        if not fares:
            missing.append(count)
            continue
        fare = fares[0]
        if fare['unit'] != 'person' or fare['offer_id'] not in product['offer_ids']:
            return gap('linked_per_person_price_required')
        if first is None:
            first = fare
        if _conditions(fare) != _conditions(first):
            return gap('incompatible_currency_or_departure_terms')
        delta = Decimal(fare['amount']) - Decimal(first['amount'])
        rows.append({**{key: fare[key] for key in (
            'offer_id', 'amount', 'party_min', 'party_max', 'evidence', 'calculation',
            'acknowledged_prerequisites')}, 'adults': count, 'difference_per_adult': str(delta)})
    if len(rows) < 2 or sizes[0] in missing:
        return gap('baseline_and_another_matching_size_required')
    if first.get('eligible_departure_dates') and result.get('operating_conditions'):
        from beta.operating_dates import check_operating_date
        if any(check_operating_date(result['operating_conditions'], day)['matches']
               for day in first['eligible_departure_dates']):
            return gap('operating_exception_requires_review')

    return {'status': 'partial' if missing else 'success',
            'product_id': product['id'], 'source_version': product['source_version'],
            'price_scope': [_scope_fact(fact) for fact in product['facts']
                            if fact['key'] in ('price_scope', 'pricing_condition')],
            'requested_sizes': sizes, 'unpriced_sizes': missing, 'baseline_adults': sizes[0],
            'rows': rows, 'as_of': service.today.isoformat(),
            **{key: first[key] for key in ('group_type', 'currency', 'valid_from', 'valid_until',
                'departure', 'eligible_departure_dates', 'eligibility', 'notice_calculation') if key in first},
            'customer_total_computed': False, 'availability_confirmed': False,
            'meaning': 'Adult-only examples, not recorded travellers. Difference = final unit fare minus '
                       'baseline unit fare. Adjustments already included. No child fare, room charge or '
                       'inventory assumed. Missing sizes have no comparable rate in this group type.'}


def comparison_text(quote, en, hans=False):
    data = quote.get('party_comparison', {})
    if (data.get('status') not in ('success', 'partial') or
            (quote.get('party_context') or {}).get('query_scope') == 'reference'):
        return ''
    shared = data['group_type'] == 'shared'
    guide = quote.get('fare_guide_language') or {}
    mandarin = guide.get('value') == 'Mandarin' and guide.get('evidence')
    if en:
        service = ('Mandarin-guided ' if mandarin else '') + ('shared tour' if shared else 'private tour')
    else:
        service = ('中文导游' if hans else '中文導遊') if mandarin else ''
        service += ('拼' if shared else '包') + ('团' if hans else '團')
    period = data['departure']
    dates = data.get('eligible_departure_dates', [])
    if dates:
        period = (', ' if en else '、').join(dates) if len(dates) <= 4 else (
            f"{len(dates)} matching dates within {dates[0]} – {dates[-1]}" if en else
            f"{dates[0]} – {dates[-1]} 内符合条件的{len(dates)}个日期" if hans else
            f"{dates[0]} – {dates[-1]} 內符合條件的{len(dates)}個日期")
    if not period:
        period = f"{data['valid_from']} – {data['valid_until']}"
        period = ('Fare period ' if en else '价格适用期 ' if hans else '價格適用期 ') + period
    lines = [f'{period} · {service}' + (' · adult fares per person' if en else
             '，先按都是成人来算' if hans else '，先按都是成人來算')]
    base, currency = data['baseline_adults'], data['currency']
    for row in data['rows']:
        count, amount, change = row['adults'], row['amount'], Decimal(row['difference_per_adult'])
        line = (f'{count} adult{"s" if count > 1 else ""} · {currency} {amount}' if en else
                f'{count} 位，每人 {currency} {amount}')
        if change:
            line += (f' ({abs(change)} {"less" if change < 0 else "more"} each than for {base})' if en else
                     f'，比 {base} 位每人{"少" if change < 0 else "多"} {abs(change)}')
        lines.append(line)
    if data['unpriced_sizes']:
        sizes = (', ' if en else '、').join(map(str, data['unpriced_sizes']))
        lines.append(f'For {sizes} people, the same arrangement needs a separate check.' if en else
                     f'{sizes} 位按相同安排需另核。')
    if notice := (data['eligibility'] or {}).get('minimum_notice_days'):
        lines.append(f'These rates apply at least {notice} days before departure.' if en else
                     f'以上团费限提前至少 {notice} 天，临近出发另核。' if hans else
                     f'以上團費限提前至少 {notice} 天，臨近出發另核。')
    lines.append('Dates, availability and room supplements still need checking.' if en else
                 '团期、余位和房差再按实际安排确认。' if hans else '團期、名額和房差再按實際安排確認。')
    return '\n'.join(lines)
