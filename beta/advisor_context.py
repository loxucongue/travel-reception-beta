"""Prepare current product evidence without interpreting the customer's words.

This is a read-only prompt projection. No selection, price calculation, delivery,
or consent is performed here. Every read uses the same permission/scope path as
the model's tools; complete records remain in the frozen release.
"""
from copy import deepcopy
import json

from beta.catalog_actions import read_call
from beta.business_clock import business_now


def advisor_context(snapshot, mode, context, *, max_chars=18000):
    trip = context.get('trip', {})
    references = {}

    def add(id, relationship):
        if isinstance(id, str) and id:
            references.setdefault(id, [])
            if relationship not in references[id]:
                references[id].append(relationship)

    # Fresh inspected alternatives must not be crowded out by older notes.
    for id in context.get('method_entity_ids', []):
        add(id, 'inspected_this_turn')
    selected = trip.get('selected_route', {})
    if selected.get('state') == 'known':
        add(selected.get('value'), 'recorded_selection')
    for id in trip.get('discussing_routes', []):
        add(id, 'recorded_discussion')
    for id in trip.get('recommended_routes', []):
        add(id, 'recorded_recommendation')

    products, omitted = [], []
    remaining = max_chars
    for id, relationships in references.items():
        reload = {'tool': 'read_catalog', 'arguments': {'ids': [id], 'detail_level': 'complete'}}
        if len(products) >= 3:
            omitted.append({'id': id, 'relationships': relationships, 'reason': 'context_capacity', 'reload': reload})
            continue
        result = read_call(snapshot, 'read_catalog', reload['arguments'], mode=mode)
        if result.get('status') != 'success' or not result.get('items'):
            # A protected/unavailable object must not disclose its content.
            omitted.append({'id': id, 'relationships': relationships, 'reason': result.get('reason', 'not_readable')})
            continue
        item = result['items'][0]
        product = {k: deepcopy(item[k]) for k in (
            'id', 'names', 'kind', 'supplier_id', 'source_version', 'evidence',
            'duration_days', 'start_place', 'end_place', 'facts',
            'applicable_rules', 'financial_terms', 'available_introductions',
            'available_dimensions', 'availability') if k in item}
        product['relationships'] = relationships
        product['not_loaded'] = ['itinerary', 'materials']
        product['reload'] = reload
        size = len(json.dumps(product, ensure_ascii=False))
        if size > remaining:
            # Never cut a fact away from its qualifications to hit a size target.
            omitted.append({'id': id, 'relationships': relationships, 'reason': 'whole_product_exceeds_capacity', 'reload': reload})
            continue
        products.append(product)
        remaining -= size
    return {'release_digest': snapshot['digest'], 'as_of': business_now().date().isoformat(),
        'products': products, 'omitted': omitted,
        'scope': 'Read-only current-release product evidence. Relationships describe saved notes or actual reads, not a new customer choice. Reconcile the latest customer words before using older needs. Facts keep their conditions and source; missing information is not a negative answer. Prices still require quote with current needs. Day schedules and image collections remain available through read_catalog; introduction execution remains in recorded_introductions. This preparation neither displays content nor books or contacts anyone.'}


def prepare_advisor_context(snapshot, mode, context):
    """Pure hook also used by isolated controlled experiments."""
    data = deepcopy(context)
    # An invitation receipt proves an action, not the factual claims in the
    # surrounding free-form reply. Keep that reply in conversation history and
    # read_history; do not duplicate it in the system-level state projection.
    for receipt in data.get('recorded_contact_invitations', []):
        receipt.pop('content', None)
        receipt.pop('content_omitted', None)
        receipt['content_location'] = 'Original assistant message in conversation history; use read_history when outside the visible window.'
    prepared = advisor_context(snapshot, mode, context)
    if prepared['products'] or prepared['omitted']:
        data['current_product_evidence'] = prepared
    return data


def conversation_focus(history, *, max_chars=10000):
    """Recent customer originals, not a generated intent or summary.

    Read from the already-authorized session history. A source stays whole;
    older over-budget sources remain accessible through read_history.
    """
    statements=[]; omitted=[]; older_count=0; remaining=max_chars
    for message in reversed(history):
        if message.payload.get('role')!='user':
            continue
        entry={'event_id':message.id, 'content':message.payload['content'],
               'occurred_at':message.payload.get('occurred_at')}
        if len(statements)>=4:
            older_count+=1
        elif len(entry['content'])>remaining:
            omitted.append(message.id)
        else:
            statements.append(entry);remaining-=len(entry['content'])
    return {'customer_statements_newest_first':statements,
        'omitted_customer_event_ids':omitted,
        'older_customer_count':older_count,
        'meaning':'Original customer speech, not an extracted intent. The newest customer message is the current request; reconcile it with earlier customer facts. An assistant interpretation in the dialogue does not establish the guest dates, budget or consent. Read earlier originals if needed; this focus neither changes saved needs nor confirms a product.'}
