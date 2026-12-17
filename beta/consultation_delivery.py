"""Links between the latest guest exchange and committed advisor actions.

Only structural evidence is used. The model decides what was offered in any
older unindexed text and whether the guest has a new question or wants space.
"""


def prior_closings(history):
    """Index the same public dialogue visible to the model, never a desk note."""
    endings = []
    for position, message in reversed(list(enumerate(history[-40:], 1))):
        row = message.payload
        if (row.get('role') != 'assistant' or not row.get('content')
                or row.get('action') in ('contact_invitation', 'work_status', 'contact_receipt')
                or row.get('source_receipt') and not row.get('asked_for')):
            continue
        text = row['content']
        endings.append({'position':position, 'last_words':text[-172:],
                        'partial':len(text)>172,
                        'asked_for':row.get('asked_for', [])})
        if len(endings) == 4:
            break
    return endings


def exchange_evidence(data, methods):
    """Keep a short, sourced recap rather than another product presentation."""
    previous = data.pop('_prior_closings', [])
    displayed = data.pop('_previous_outbound_display', None)
    focus = data.get('conversation_focus', {})
    guest = focus.get('current_guest', {})
    progress = focus.get('progress', {})
    if not guest or data.get('human_control') or data.get('advisor_collaboration'):
        return
    exchange = focus.get('next_exchange', {})
    contact = guest.get('contact', {})
    if ('first_invitation' in contact and not data.get('recorded_contact_invitations')
            and not data.get('invitation_history', {}).get('has_older')
            and (previous or data.get('history_window', {}).get('older_messages'))):
        contact['first_invitation'] = (
            'Unindexed history. Read my earlier words before deciding. Did I already ask for '
            'contact details? If so, help here. An offer of help here alone is different.')
        contact['recent_endings_as_history'] = previous
        receipt = guest.get('conversation_receipt')
        if receipt:
            receipt.update(earlier_invitation=None, first_invitation_available=None)
        if exchange:
            exchange['first_offer_available'] = None
            option = exchange.get('if_the_guest_is_taking_the_material_to_others')
            if option:
                option['condition'] = 'Only if no earlier request in the actual conversation.'
    if progress.get('trigger') != 'guest_message':
        return
    # Distinguish independent dates. A station, city, route or a number of
    # nights in the catalogue cannot supply a traveller's arrival or start.
    local = guest.get('local_stay')
    if local:
        starts = [row['guest_evidence'] for row in guest.get('guest_sources', [])
                  if row.get('event') == 'local_service' and row.get('state') == 'known'
                  and row.get('guest_evidence',{}).get('event_id')]
        focus['transport_and_stay'] = {
            'local_days_as_requested':local['guest_words'],
            'guest_local_start_sources':starts,
            'scope':('Arrival depends on a timetable or an estimate from the guest’s departure and travel time. '
                     'A train number gives neither. Arrival is not a day of touring. '
                     'Without a guest-confirmed local start, leave the finish open. '
                     'Calendar space alone cannot verify either connection.')}
        if displayed:
            focus['transport_and_stay']['last_outbound_display'] = displayed
    elif displayed:
        focus['previous_outbound_display'] = displayed
    if not exchange:
        return
    # Use the exact current message. It includes both answered and newly
    # raised questions even when the former were not saved as trip fields.
    latest = next((q for q in focus.get('customer_statements_newest_first', [])
                   if q.get('event_id') == exchange['guest_event']), None)
    if latest and len(latest.get('content', '')) <= 240:
        exchange['guest_words'] = latest.get('content')
    # Give an eligible service example its original small scope. Never lift
    # an example for a different product, permission, mode or requested skill.
    hint = next((m['coaching_example'] for m in methods
                 if m['name'] in ('consultation','contact') and m.get('coaching_example')), None)
    if hint and 'if_the_guest_is_taking_the_material_to_others' not in exchange:
        exchange['optional_example_only'] = hint


def actual_checks(help_status):
    # A price lookup, a note or a queued request cannot acknowledge
    # *starting* a check. Show affirmative receipts, including empty scope.
    return {'checking_now': [
                {'task_id': t['task_id'], 'topic': t['topic']}
                for t in help_status.get('unfinished_help', [])
                if t.get('status') == 'checking' and t.get('task_id') and t.get('topic')],
            'scope': 'Only these exact topics have a checking receipt. A missing fare says '
                     'what needs a separate quote. It creates no request or work progress.'}


def finished_intro(data, product_id):
    """Only omit the automatic how-to for a completed, still current display."""
    focus = data.get('conversation_focus', {})
    return bool(product_id and focus.get('next_exchange', {}).get('product_id') == product_id
                and not data.get('reference_plans')
                and not data.get('method_entity_ids')
                and not data.get('current_turn_actions'))


def last_displayed_estimate(db, session, snapshot, history):
    """Link a short answer to the immediately preceding outward estimate.

    Use only the assistant's committed, same-session receipt, never an
    abandoned calculation. This is evidence of our question, not confirmation
    of a journey. No re-use of the earlier tool-call ID for execution.
    """
    if (len(history) < 2 or history[-1].payload.get('role')!='user'
            or 'calculate_dates' not in snapshot['config']['tools']):
        return
    previous=history[-2]
    message=previous.payload
    receipt=message.get('source_receipt') or {}
    key=receipt.get('calendar_source_id')
    if (message.get('role')!='assistant' or message.get('actor')=='advisor'
            or previous.owner!=session.id or message.get('release_id')!=session.payload['release_id']
            or receipt.get('release_digest')!=snapshot['digest']
            or receipt.get('estimate_only') is not True or not key):
        return
    from beta.db import Record
    source=db.get(Record,key)
    if (not source or source.kind!='tool' or source.owner!=session.id
            or source.payload.get('name')!='calculate_dates'
            or source.payload.get('release_digest')!=snapshot['digest']
            or not receipt.get('source_revision')
            or source.payload.get('calendar_binding',{}).get('source_revision')!=receipt['source_revision']):
        return
    calc=source.payload.get('result',{})
    keys=('assumed_departure','assumed_hours','earliest_local_date','latest_local_date')
    if (calc.get('status')!='success' or calc.get('operation')!='transit_estimate'
            or not all(calc.get(k) is not None for k in keys)):
        return
    return dict(message_id=previous.id, **{k:calc[k] for k in keys},
                scope='What I just showed for the outward trip, under those assumptions only. '
                      'Read the reply as a whole: is this about a date or a change in length? '
                      'Recalculate for a new premise. No local stay or return was calculated.')


def remove_incidental_routes(data):
    """Do not nominate inspected-only alternatives on an active stay.

    Keep the complete search archive, all real current reads, displayed,
    selected, compared and discussed routes and non-route lookup references.
    This is a view of old, already evicted reads, never a filter on search.
    """
    focus=data.get('conversation_focus', {})
    discussed=data.pop('_discussed_route_ids', [])
    if ('transport_and_stay' not in focus or data.get('reference_plans')
            or focus.get('progress',{}).get('trigger')!='guest_message'):
        return
    view=data.get('current_product_evidence', {})
    if view.get('omitted'):
        return
    keep={p['id'] for p in view.get('products', []) if p.get('kind')=='route'}
    keep.update(discussed)
    keep.update(focus.get('current_guest',{}).get('delivery',{}).get('shown_by_product',{}))
    if not keep:
        return
    evidence=data.get('retrieved_evidence',{})
    if not view.get('release_digest') or evidence.get('release_digest')!=view.get('release_digest'):
        return
    for entry in evidence.get('omitted_reload_if_needed',[]):
        if entry.get('tool')!='read_catalog' or entry.get('requested_now') or not entry.get('source_call_id'):
            continue
        index=entry.get('previously_read_objects',[])
        stale={item['id'] for item in index if item.get('kind')=='route' and item.get('id') not in keep}
        if stale:
            entry['previously_read_objects']=[item for item in index if item.get('id') not in stale]
            args=entry.get('arguments',{})
            if args.get('ids'):
                entry['arguments']={**args,'ids':[k for k in args['ids'] if k not in stale]}
            entry['other_lookup_only_routes']=len(stale)
            entry['directory_incomplete']=True
