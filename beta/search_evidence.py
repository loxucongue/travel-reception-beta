"""Scope discovery evidence to guest constraints without selecting a product."""
from beta.scoped_rules import permission_denied


def local_request(trip):
    """One source of the guest's local stay, for discovery and calendar arithmetic."""
    claim = trip.get('duration') or {}
    value = claim.get('value')
    if (claim.get('state') != 'known' or not isinstance(value, dict)
            or value.get('scope') != 'local_itinerary'):
        return
    days = value.get('days')
    if not ((type(days) is int and days > 0) or isinstance(days, dict)):
        return
    source = next((e for e in reversed(claim.get('evidence', []))
                   if e.get('source_kind') == 'customer_event' and e.get('source_id') and e.get('quote')), None)
    if source:
        return {'guest_stated_local_days': days, 'guest_event_id': source['source_id'],
                'guest_words': source['quote'] if len(source['quote']) <= 240 else None}


def _days_reference(args, trip):
    """An alternative query is not a change in a traveller's time allowance."""
    explored = (args.get('constraints') or {}).get('duration_days')
    request = local_request(trip)
    if not request or type(explored) is not int or explored < 1:
        return
    days = request['guest_stated_local_days']
    if type(days) is int:
        different = explored != days
    elif isinstance(days, dict):
        lower, upper = days.get('min'), days.get('max')
        different = ((type(lower) is int and explored < lower)
                     or (type(upper) is int and explored > upper))
    else:
        return
    if not different:
        return
    return {**request, 'agent_explored_days': explored, 'travel_feasibility': None,
            'scope': 'The lookup alone changes nothing. Check whether the guest is asking about '
                     'a date, the time available or a different route. Calendar days between endpoints '
                     'do not establish any length of bookable itinerary.'}


def discovery_view(result, args, trip, snapshot, mode):
    """Keep an index for alternatives, not their full sales pitches.

    Preserve tool results and pagination. Only replace details that can be
    reopened under the active permissions. No guest words are classified.
    """
    matches = result.get('matches')
    if result.get('status') != 'success' or not matches:
        return result
    alternative = _days_reference(args, trip)
    no_terms = (bool(args.get('query', '').strip()) and
                all(m.get('lexical_score') == 0 for m in matches))
    # Several full routes can turn a search for a single local option into
    # tens of thousands of characters of unrelated rules. Keep every candidate,
    # its position, fit signals and supported local duration. Details remain
    # available from the authorised read. A narrow search keeps full evidence.
    broad = sum((m.get('entity') or {}).get('kind') == 'route' for m in matches) >= 3
    if not (alternative or no_terms or broad):
        return result
    search = dict(result)
    if alternative:
        search['duration_comparison'] = alternative
    if no_terms:
        search['topic_evidence'] = {
            'lexical_matches_on_page': 0, 'answers_verified': None,
            'scope': 'These candidates share no scored query terms. A region match is not an answer. '
                     'Check the specific terms, refine the question or leave it open.'}
    if not snapshot or 'read_catalog' not in snapshot['config']['tools']:
        return search
    visible, index = [], []
    for position, m in enumerate(matches):
        item = m.get('entity') or {}
        pid = item.get('id')
        if (not pid or item.get('kind') != 'route' or
                permission_denied(snapshot, 'read_catalog', [pid], mode)):
            visible.append(m)
            continue
        # Source conditions stay intact on the read. A list entry cannot
        # establish a hotel, date, ticket, inclusion, promise or quote.
        entry = {'position':position, 'id':pid, 'names':item.get('names'), **{
            k:m[k] for k in ('unknown_constraints','ambiguous_constraints','destination_ids',
                             'preference_matches','matched_query_words','lexical_score') if k in m}}
        duration = item.get('duration_days') or {}
        if broad and not (no_terms or alternative):
            if isinstance(duration, dict) and duration.get('state') == 'known':
                entry['local_days'] = duration.get('value')
            if item.get('themes'):
                entry['themes'] = item['themes']
        index.append(entry)
    if index:
        search['matches'] = visible
        if not visible:
            search['interpretation'] = ('Directory only. No product selected. Inspect relevant IDs together '
                                        'with read_catalog or compare_options to verify conditions.')
        search['route_index'] = {
            'entries':index, 'lookup':'read_catalog',
            'scope':'Discovery only. Use the listed IDs for a deliberate comparison or product question. '
                    'Read applicable conditions before recommending anything. A route name cannot verify fit.'}
    return search
