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


def finished_intro(data, product_id):
    """Only omit the automatic how-to for a completed, still current display."""
    focus = data.get('conversation_focus', {})
    return bool(product_id and focus.get('next_exchange', {}).get('product_id') == product_id
                and not data.get('reference_plans')
                and not data.get('method_entity_ids')
                and not data.get('current_turn_actions'))
