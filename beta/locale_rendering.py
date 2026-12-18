"""Render additional language editions from verified fields, never from generated amounts."""
from beta.locale_resources import BUILTIN, MissingTranslation


# Translator-visible slots are names only. Format specifications, attribute
# access and omissions are rejected while compiling the release.
SLOTS = {
    'invite': 'channel', 'contact_receipt': '',
    'work_pending': '', 'work_needs_review': '', 'work_claimed': '', 'work_checking': '',
    'included': 'text', 'excluded': 'text', 'room_supplement': '', 'tip': '',
    'duration_days': 'days', 'start_place': 'place', 'end_place': 'place',
    'stay_unknown': '', 'stay_missing': 'nights', 'stay_consecutive': 'nights', 'stay_changes': 'count',
    'local_start_needed': 'days', 'timing_requirements': '', 'return_endpoint': '',
    'date_conflict': 'previous start', 'transit': 'day hours first last',
    'local_itinerary': 'start end days', 'calendar': 'start end days',
    'fare_missing': '', 'fare_child_missing': '', 'fare_closed': 'day', 'fare_reference': '',
    'fare_shared': '', 'fare_private': '', 'fare_custom': '', 'fare_guide': 'language',
    'fare_period': 'start end', 'fare_dates': 'dates', 'fare_notice': 'days',
    'fare_weekdays': 'days', 'fare_excluded_dates': 'dates',
    'fare_adults': 'size group currency amount', 'fare_total': 'currency total',
    'fare_unknown_sizes': 'sizes', 'fare_difference': 'baseline currency difference',
    'fare_terms': '', 'comparison_unavailable': '',
}


def message(pack, key, **values):
    template = pack['messages'].get(key)
    if not template:
        raise MissingTranslation(key)
    return template.format(**values)


def term(pack,key,source):
    translated=pack['terms'].get(source) if isinstance(source,str) else None
    if not translated:
        raise MissingTranslation('terms.'+key)
    return translated


def extra_pack(config, language):
    if language not in BUILTIN:
        pack = config.get('locale_resources', {}).get(language)
        if not pack:
            raise MissingTranslation('display_language')
        return pack


def calendar(pack, result):
    operation = result.get('operation')
    if operation=='transit_estimate':
        return message(pack, 'transit', day=result['assumed_departure'], hours=result['assumed_hours'],
                       first=result['earliest_local_date'], last=result['latest_local_date'])
    return message(pack, 'local_itinerary' if operation=='local_itinerary' else 'calendar',
                   start=result['start'], end=result['end'], days=result['inclusive_calendar_days'])


def stay(pack, sequence):
    missing = sequence.get('unknown_overnight_after_days')
    if missing:
        return message(pack, 'stay_missing', nights=', '.join(map(str,missing)))
    changes = sequence.get('reference_label_changes')
    if changes is None:
        return message(pack, 'stay_unknown') if sequence.get('reason')=='overnight_span_unconfirmed' else None
    spans = sequence.get('consecutive_reference_stays', [])
    intervals = ', '.join(f"{s['first_night']}–{s['last_night']}" for s in spans)
    lines = [message(pack, 'stay_consecutive', nights=intervals)] if intervals else []
    return ' '.join([*lines, message(pack, 'stay_changes', count=changes)])


def fare_conditions(pack, row):
    lines = [message(pack, 'fare_period', start=row['valid_from'], end=row['valid_until'])]
    dates = row.get('eligible_departure_dates') or ([row['departure']] if row.get('departure') else [])
    eligibility = row.get('eligibility') or {}
    if dates:
        lines.append(message(pack, 'fare_dates', dates=', '.join(dates)))
    else:
        if weekdays := eligibility.get('weekdays'):
            # ISO weekdays: 1 is Monday. The catalogue uses Monday=0.
            lines.append(message(pack, 'fare_weekdays', days=', '.join(str(i+1) for i in weekdays)))
        if excluded := eligibility.get('excluded_dates'):
            lines.append(message(pack, 'fare_excluded_dates', dates=', '.join(excluded)))
    if days := eligibility.get('minimum_notice_days'):
        lines.append(message(pack, 'fare_notice', days=days))
    return lines


def fare(pack, quote):
    """A localized adult retail quotation. Never discard unsupported special terms."""
    if (quote.get('references') or quote.get('conditional_references')
            or quote.get('customer_prerequisites') or quote.get('supplement_scenarios')):
        raise MissingTranslation('special_fare_conditions')
    rows = [*quote.get('offers', []), *quote.get('conditional_offers', [])]
    if not rows:
        check = quote.get('departure_check') or {}
        if (check.get('status')=='success' and check.get('evidence') and check.get('departure')
                and any(m.get('field')=='unavailable_ranges' for m in check.get('matches', []))):
            return message(pack, 'fare_closed', day=check['departure'])
        return message(pack, 'fare_child_missing' if 'child_price' in quote.get('missing', []) else 'fare_missing')
    if any(r.get('unit')!='person' or r.get('acknowledged_prerequisites')
           or r.get('children', (r.get('applies_when') or {}).get('children'))!=0 for r in rows):
        raise MissingTranslation('special_fare_conditions')
    context = quote.get('party_context') or {}
    lines = []
    if context.get('query_scope')=='reference':
        lines.append(message(pack, 'fare_reference'))
    guide = quote.get('fare_guide_language') or {}
    if guide.get('evidence') and guide.get('value'):
        lines.append(message(pack, 'fare_guide', language=term(pack,'fare_guide',guide['value'])))
    compare = quote.get('party_comparison') or {}
    if compare.get('status') in ('success','partial') and context.get('query_scope')!='reference':
        lines.extend(fare_conditions(pack, compare))
        group = message(pack, 'fare_'+compare['group_type'])
        for row in compare['rows']:
            lines.append(message(pack, 'fare_adults', group=group, size=row['adults'],
                                 currency=compare['currency'], amount=row['amount']))
            if row['adults']!=compare['baseline_adults']:
                lines.append(message(pack, 'fare_difference', baseline=compare['baseline_adults'],
                                     currency=compare['currency'], difference=row['difference_per_adult']))
        if compare.get('unpriced_sizes'):
            lines.append(message(pack, 'fare_unknown_sizes', sizes=', '.join(map(str,compare['unpriced_sizes']))))
    else:
        if compare:
            lines.append(message(pack, 'comparison_unavailable'))
        for row in rows:
            lines.extend(fare_conditions(pack, row))
            group = message(pack, 'fare_'+row['group_type'])
            count = row.get('party_size') or (context.get('bound_counts') or {}).get('party_size')
            bounds = quote.get('query_party_bounds') or context.get('party_bounds') or {}
            low = max(row['party_min'], count or bounds.get('min') or row['party_min'])
            high = min(row['party_max'], count or bounds.get('max') or row['party_max'])
            if low>high:
                raise MissingTranslation('party_bounds')
            size = str(low) if low==high else f'{low}–{high}'
            lines.append(message(pack, 'fare_adults', group=group, size=size,
                                 currency=row['currency'], amount=row['amount']))
            if row.get('total') is not None and not row.get('reference_only'):
                lines.append(message(pack, 'fare_total', currency=row['currency'], total=row['total']))
    lines.append(message(pack, 'fare_terms'))
    return '\n'.join(lines)
