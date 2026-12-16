"""Scope discovery evidence to guest constraints without selecting a product."""
from beta.scoped_rules import permission_denied


def _days_reference(args, trip):
    """An alternative query is not a change in a traveller's time allowance."""
    explored = (args.get('constraints') or {}).get('duration_days')
    claim = trip.get('duration') or {}
    value = claim.get('value')
    if (type(explored) is not int or explored < 1 or claim.get('state') != 'known'
            or not isinstance(value, dict) or value.get('scope') != 'local_itinerary'):
        return
    days = value.get('days')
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
    source = next((e for e in reversed(claim.get('evidence', []))
                   if e.get('source_kind') == 'customer_event' and e.get('source_id') and e.get('quote')), None)
    if source:
        return {'guest_stated_local_days': days, 'guest_event_id': source['source_id'],
                'guest_words': source['quote'] if len(source['quote']) <= 240 else None,
                'agent_explored_days': explored, 'travel_feasibility': None,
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
    if not alternative and not no_terms:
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
        index.append({'position': position, 'id': pid, 'names': item.get('names'), **{
            k:m[k] for k in ('unknown_constraints','ambiguous_constraints','destination_ids') if k in m}})
    if index:
        search['matches'] = visible
        search['route_index'] = {
            'entries':index, 'lookup':'read_catalog',
            'scope':'Discovery only. Use the listed IDs for a deliberate comparison or product question. '
                    'Read applicable conditions before recommending anything. A route name cannot verify fit.'}
    return search
