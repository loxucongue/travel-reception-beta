"""Prepare an optional, owned price from a single route and a delimited period.

Called after each validated action in the serialized execution loop, never in a
prefetched read. A preparation is neither a model action nor a display receipt.
"""
from calendar import monthrange
from datetime import date

from beta.business_clock import business_date
from beta.db import Job, Record
from beta.quote_presentation import PRICE_NEEDS, matching_quote, pricing_context
from beta.scoped_rules import permission_denied


def _enabled(snapshot):
    config = snapshot['config']
    options = config.get('delivery_choices') or {}
    return (options.get('single_delivery') and options.get('self_service')
            and {'read_catalog', 'quote', 'present'}.issubset(config['tools']))


def _customer_turn(job, session):
    return (job and job.kind in ('reception', 'evaluation_turn') and job.owner == session.id
            and job.payload.get('trigger') != 'advisor_supplement')


def valid_preparation(db, session, snapshot, record):
    link = record.payload.get('prepared_from') or {}
    origin = db.get(Record, link['call_id']) if link.get('call_id') else None
    job = db.get(Job, link['job_id']) if link.get('job_id') else None
    return bool(_enabled(snapshot) and _customer_turn(job, session) and origin
                and origin.kind == 'tool' and origin.owner == session.id
                and origin.payload.get('release_digest') == snapshot['digest']
                and origin.payload.get('name') in ('read_catalog', 'update_trip')
                and origin.payload.get('result', {}).get('status') == 'success'
                and record.id == origin.id + ':fare'
                and origin.id.startswith(link.get('job_id', '') + ':'))


def _month(option, tariffs):
    year, month = option.get('year'), option['month']
    if not year:
        # Never select the "nearest" year from multiple tariffs.
        possible = set()
        for rate in tariffs:
            start = date.fromisoformat(rate['valid_from'])
            end = date.fromisoformat(rate['valid_until'])
            for y in range(max(business_date().year, start.year), end.year + 1):
                if date(y, month, monthrange(y, month)[1]) >= max(start, business_date()) and date(y, month, 1) <= end:
                    possible.add(y)
                if len(possible) > 1:
                    return
        if not possible:
            return
        year = possible.pop()
    return {'start': date(year, month, 1).isoformat(),
            'end': date(year, month, monthrange(year, month)[1]).isoformat()}


def _time_query(trip, tariffs):
    # Arrival, a return deadline or a train departure from a named origin
    # cannot by themselves nominate this product's local departure date.
    active = [v for v in trip.get('dates', {}).values() if v.get('state') not in ('unknown', 'superseded')]
    if len(active) > 1:
        # A separately recorded return or arrival does not invalidate an
        # explicit local tour start. Do not select one of two possible starts.
        active = [v for v in active if isinstance(v.get('value'), dict)
                  and v['value'].get('meaning') == 'local_service']
    if len(active) != 1 or active[0].get('state') != 'known':
        return
    claim = active[0]
    if not any(e.get('source_kind') == 'customer_event' and e.get('source_id') and e.get('quote')
               for e in claim.get('evidence', [])):
        return
    value = claim.get('value')
    if (not isinstance(value, dict) or value.get('place') and value.get('meaning') != 'local_service'
            or value.get('meaning') not in (
            'departure', 'local_service', 'unspecified')):
        return
    alternatives = value.get('alternatives', [])
    if (value['meaning'] == 'local_service' and value.get('relation') == 'window' and len(alternatives) == 2
            and all(item.get('year') and item.get('day') for item in alternatives)):
        start, end = (date(item['year'], item['month'], item['day']) for item in alternatives)
        if 0 <= (end - start).days <= 365:
            return {'departure_window': {'start': start.isoformat(), 'end': end.isoformat()}}
        return
    if len(alternatives) != 1 or value.get('relation') not in ('approximate', 'alternatives'):
        return
    option = alternatives[0]
    if option.get('day'):
        if value['meaning'] == 'local_service' and option.get('year') and value['relation'] != 'approximate':
            return {'departure': date(option['year'], option['month'], option['day']).isoformat()}
        return
    window = _month(option, tariffs)
    if window:
        return {'departure_window': window}


def _route(snapshot, context, trip, name, args, result):
    if name == 'read_catalog':
        items = result.get('items', [])
        if len(args.get('ids', ())) != 1 or len(items) != 1 or items[0]['kind'] != 'route':
            return
        return items[0]['id']
    selected = trip.get('selected_route', {})
    if args.get('field') == 'selected_route':
        return selected.get('value') if selected.get('state') == 'known' else None
    routes = {e['id'] for e in snapshot['catalog']['entities'] if e['kind'] == 'route'}
    current = routes.intersection(context.get('method_entity_ids', []))
    if selected.get('state') == 'known':
        current.add(selected['value'])
    if len(current) == 1:
        return current.pop()


def _query(snapshot, pid, trip, name, args):
    service = trip.get('service_mode', {})
    group = service.get('value') if service.get('state') == 'known' else None
    if group not in (None, 'private', 'shared', 'custom'):
        return
    tariffs = [p for p in snapshot['catalog']['prices'] if p['product_id'] == pid
               and p['audience'] == 'customer' and p['kind'] == 'retail' and p['status'] == 'approved'
               and p.get('valid_from') and p.get('valid_until') and p['group_type'] != 'unknown'
               and (not group or p['group_type'] == group)]
    period = _time_query(trip, tariffs)
    if name == 'read_catalog':
        queried = {key: args[key] for key in ('departure', 'departure_window') if args.get(key)}
        if not queried or (period and period != queried):
            return
        if not period and any(v.get('state') not in ('unknown', 'superseded') for v in trip.get('dates', {}).values()):
            return
        period = queried
    if not period:
        return
    return {'product_id': pid, **period, **({'group_type': group} if group else {})}


def _preview(result, pid, config, mode):
    from beta.source_reply import approved_coverage, fare_text
    question = result['effective_query']
    view = {'product_id': pid, 'query': {key: question[key] for key in (
        'departure', 'departure_window', 'group_type') if question.get(key)},
        'scope': 'Not shown. Conditional dates, not guest confirmation, availability or a permit deadline. '
                 'Answer their question first. Use a price only if it helps their choice.'}
    basis = result.get('party_context', {}).get('time_basis', {})
    if basis:
        view['time_basis'] = {key: basis[key] for key in ('kind', 'stated_year', 'narrowed') if key in basis}
    # Use the same scoped approval (including all qualifiers) as a sourced reply.
    facts = [row for key, group in result.get('fare_coverage', {}).items()
             if key in ('included', 'excluded') and group.get('state') == 'documented'
             for row in group.get('facts', [])]
    product = {'id': pid, 'facts': facts}
    coverage = {lang: {field: item['value'] for field, item in eligible.items()}
                for lang in ('zh', 'en')
                if (eligible := approved_coverage(config, mode, product, lang))}
    if coverage:
        view['approved_reply_fields'] = coverage
    if not view['query'].get('departure_window') and not view['query'].get('departure'):
        return {**view, 'status': 'period_not_bound',
                'next': 'The lookup window is not guest evidence. Save a stated travel month if relevant. '
                        'Do not ask again for a date already supplied.'}
    if result.get('quote_kind') == 'unpriced':
        return {**view, 'status': 'unpriced', 'missing': result.get('missing', []),
                'next': 'No matching amount established. A lookup does not start a manual check.'}
    if not (result.get('offers') or result.get('conditional_offers')) or result.get('references') or result.get('conditional_references'):
        return
    if result.get('customer_prerequisites') or result.get('supplement_scenarios'):
        return
    from beta.operating_dates import check_operating_date
    operating = result.get('operating_conditions')
    if operating:
        days = {day for key in ('offers', 'conditional_offers') for row in result.get(key, [])
                for day in ([row['departure']] if row.get('departure') else row.get('eligible_departure_dates', []))}
        if not days or any((check := check_operating_date(operating, day))['matches'] or
                           check['status'] != 'success' for day in days):
            return
    return {**view, 'status': 'priced', 'preview': fare_text(result, True),
            'use_if_relevant': {'ids': [pid], 'quote_source_id': result['quote_record_id']},
            'next': 'Optional: attach this source to consult_guest or a sourced reply. The card handles the '
                    'figures. Do not repeat it. After another trip change use the newest source or quote again.'}


def fare_choice(db, session, snapshot, name, args, result, context, *, job_id, call_id):
    if not _enabled(snapshot) or result.get('status') != 'success' or session.payload.get('handoff'):
        return {}
    if name not in ('read_catalog', 'update_trip') or (name == 'update_trip' and args.get('field') not in PRICE_NEEDS):
        return {}
    job = db.get(Job, job_id)
    if (not _customer_turn(job, session) or job.payload.get('revision') != session.revision
            or not call_id.startswith(job_id + ':')):
        return {}
    trip = db.get(Record, session.payload['trip_id']).payload
    pid = _route(snapshot, context, trip, name, args, result)
    if not pid or any(permission_denied(snapshot, t, [pid], session.payload['mode'])
                      for t in ('read_catalog', 'quote', 'present')):
        return {}
    query = _query(snapshot, pid, trip, name, args)
    if not query:
        return {}
    from beta.catalog_execution import CatalogExecutor
    key = call_id + ':fare'
    saved = db.get(Record, key)
    if not saved:
        # Same execution checks as the manual tool, including customer party,
        # timing, prerequisites and release grants. No speculative reads write.
        CatalogExecutor(db, session, snapshot, session.revision, job_id).execute('quote', query, key)
        saved = db.get(Record, key)
        if not saved:
            return {}
        saved.kind = 'prepared_quote'
        saved.payload = {**saved.payload, 'method_eligible': False,
                         'prepared_from': {'job_id': job_id, 'call_id': call_id}}
    if (saved.kind != 'prepared_quote' or not valid_preparation(db, session, snapshot, saved)
            or saved.payload['arguments'] != query):
        return {}
    quoted = saved.payload['result']
    if (not quoted.get('quote_record_id') or quoted.get('source_as_of') != business_date().isoformat()
            or saved.payload['quote_binding']['pricing_context'] != pricing_context(db, session)
            or matching_quote(db, session, pid, quoted)):
        return {}
    preview = _preview(quoted, pid, snapshot['config'], session.payload['mode'])
    if preview and preview.get('use_if_relevant') and not saved.payload.get('offered_for_display'):
        saved.payload = {**saved.payload, 'offered_for_display': True}
    return {'fare_choice': preview} if preview else {}
