"""Small side-by-side facts for actual route alternatives, independent of evidence ranking."""
from beta.catalog_actions import read_call


def opening_guest(history):
    """Only a complete, already visible guest event. Never substitute an advisor summary."""
    if not history or len(history) > 40:
        return
    first = history[0]
    text = first.payload.get('content')
    if first.payload.get('role') == 'user' and isinstance(text, str) and 0 < len(text) <= 180:
        return {'event_id': first.id, 'words': text}


def _row(product, roles):
    def known(field):
        claim = product.get(field) or {}
        if claim.get('state') == 'known' and claim.get('evidence'):
            return claim['value']

    row = {'name': product['names'], 'evidence_roles': roles,
           'local_start': known('start_place'), 'local_end': known('end_place'),
           'local_days': known('duration_days')}
    # Include complete public activity labels only. An omitted day is unknown.
    stops = {}
    for day in product.get('itinerary', {}).get('days', ()):
        activities = day.get('activities', ())
        if activities and all(a.get('evidence') and isinstance(a.get('value'), str)
                              and a['value'].strip() for a in activities):
            stops[str(day['day'])] = [a['value'] for a in activities]
    if stops and sum(len(v) for values in stops.values() for v in values) <= 420:
        row['documented_activities_by_day'] = stops
    return row


def route_basis(snapshot, mode, context):
    """A read-only projection. No selection or price is inferred from a card or lookup."""
    release = context.get('active_release_id')
    if (not release or 'read_catalog' not in snapshot['config']['tools']
            or context.get('human_control') or context.get('advisor_collaboration')
            or context.get('conversation_focus', {}).get('progress', {}).get('trigger') != 'guest_message'):
        return
    routes = {x['id'] for x in snapshot['catalog']['entities'] if x['kind'] == 'route'}
    roles = {}

    def add(key, role):
        if isinstance(key, str) and key in routes and role not in roles.setdefault(key, []):
            roles[key].append(role)

    for card in context.get('recorded_introductions', ()):
        if card.get('release_id') == release and card.get('complete'):
            add(card.get('product_id'), 'introduction_shown')
            break
    for card in context.get('recent_quote_displays', ()):
        if card.get('release_id') == release and card.get('has_price') is True:
            add(card.get('product_id'), 'previously_priced')
    if not roles:
        return
    discussion = context.get('last_text_discussion', {})
    if discussion.get('release_id') == release:
        for key in discussion.get('ids', ()):
            add(key, 'previous_reply')
    for key in context.get('method_entity_ids', ()):
        add(key, 'inspected_now')
    active = [key for key, labels in roles.items()
              if 'previous_reply' in labels or 'inspected_now' in labels]
    if len(roles) < 2 or not active:
        return
    # Current requests first. A fresh lookup of a knowledge article must not
    # displace the actual routes, even when full product evidence was truncated.
    ids = list(dict.fromkeys([*active, *roles]))[:4]
    result = read_call(snapshot, 'read_catalog', {'ids': ids, 'dimensions': ['itinerary']}, mode=mode)
    if result.get('status') != 'success':
        return
    rows = {p['id']: _row(p, roles[p['id']]) for p in result.get('items', ())
            if p.get('kind') == 'route' and p['id'] in ids}
    if len(rows) < 2:
        return
    basis = {
        'by_route': rows,
        'use': ('Read the guest’s opening alongside later corrections. It may be an entry button. '
                'Showing, quoting or checking a different route does not change the guest’s choice. '
                'Explain the important tradeoff if a cheaper option conflicts with an earlier need. '
                'For transport, keep each route’s local start, end and length together. '
                'If the route is unclear, contrast the relevant options or ask which. '
                'No flights or current fares are established. Read missing itinerary details by ID.')
    }
    opening = context.get('_route_opening')
    window = context.get('history_window', {})
    if opening and not window.get('older_messages') and opening['event_id'] == window.get('first_visible_event_id'):
        basis['opening_guest_event'] = opening
    return basis
