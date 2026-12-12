"""Model-facing display receipts; full rendered data stays in execution records.

Presentation changes what the guest sees, not product knowledge. A following
model call needs the committed display scope/progress; read tools remain the
source for factual reasoning. This projection never changes or edits a reply.
"""
from copy import deepcopy
from typing import get_args

from beta.catalog import FinancialTerm


_TERM_KINDS = get_args(FinancialTerm.model_fields['kind'].annotation)


def add_charge_coverage(view):
    """Describe only the terms visible on this particular public result.

    A narrow read without financial_terms says nothing about their existence.
    Do not inspect private/expired rows or infer a zero charge from absence.
    """
    terms = view.get('financial_terms')
    if not isinstance(terms, list):
        return
    kinds = {t['kind'] for t in terms if t.get('kind')}
    missing = [k for k in _TERM_KINDS if k not in kinds]
    supplements = [t['id'] for t in terms if t.get('kind') == 'room_supplement' and t.get('id')]
    if missing or supplements:
        view['charge_coverage'] = {
            'not_documented_in_returned_terms': missing,
            'unknown_for_these_categories': ['amount', 'mandatory_or_optional', 'who_collects', 'payment_time'],
            'scope': ('This product and query only. An exclusion only states what the fare omits. '
                      'For a missing term, give the known inclusion status and offer to verify the rest.')}
        if supplements:
            view['charge_coverage']['room_supplement'] = {
                'term_ids': supplements,
                'verify_against': 'Actual room occupancy and each term’s conditions',
                'not_established_by_party_size': ['number of single rooms', 'amount due', 'room availability']}


def project_age_bounds(item):
    """Express half-open age bands in whole completed years, keeping source bounds."""
    for fact in item.get('facts', []):
        value = fact.get('value')
        if fact.get('key') != 'age' or not isinstance(value, dict):
            continue
        rows = value.get('conditions')
        if not isinstance(rows, list):
            continue
        for row in rows:
            span = row.get('age_years') if isinstance(row, dict) else None
            if not isinstance(span, dict):
                continue
            lo, hi = span.get('minimum_inclusive'), span.get('maximum_exclusive')
            if type(lo) is int and type(hi) is int and 0 <= lo < hi:
                row['completed_years_inclusive'] = [lo, hi - 1]


def model_tool_result(name, arguments, result, *, presentation_enabled=True, prior_display=None):
    if name == 'read_catalog' and result.get('status') == 'success':
        view = deepcopy(result)
        for item in view.get('items', []):
            project_age_bounds(item)
            if item.get('kind') != 'route':
                continue
            add_charge_coverage(item)
            if presentation_enabled and len(item.get('available_introductions', [])) == 1:
                item['introduction_arguments_if_requested'] = {'kind':'introduction','ids':[item['id']]}
            item['itinerary_scope'] = {
                'covers':'Local service between the documented endpoints only.',
                'outside_scope':['journey to meeting point','travel home','live transport times','leave duration']}
        return view
    if name == 'calculate_dates' and result.get('status') == 'success':
        view=deepcopy(result)
        if presentation_enabled and result.get('calendar_record_id'):
            from beta.source_reply import calendar_text
            view['presentation_arguments']={'kind':'reply','calendar_source_id':result['calendar_record_id']}
            view['automatic_text_preview']={lang:calendar_text(result,lang=='en') for lang in ('zh','en')}
        return {**view, 'scope_of_result': {
            'calculated': 'Calendar dates only, under the supplied assumptions.',
            'assumptions_from_caller': {k:arguments[k] for k in ('start','end','offset_days')
                                        if arguments.get(k) is not None},
            'feasibility': 'Unchecked. State the calendar result conditionally on these endpoints. Check separately what the end date means to the guest.',
            'not_verified': ['transport timetable', 'arrival home', 'leave needed', 'connection feasibility']}}
    if name == 'quote' and 'financial_terms' in result:
        view = deepcopy(result)
        add_charge_coverage(view)
        if presentation_enabled and result.get('quote_record_id') and arguments.get('product_id') and any(
                result.get(k) for k in ('offers','references','conditional_offers','conditional_references')):
            from beta.source_reply import fare_text
            view['automatic_text_preview'] = {lang:fare_text(result,lang=='en') for lang in ('zh','en')}
            view['presentation_arguments'] = {'kind':'reply', 'ids':[arguments['product_id']],
                                              'quote_source_id':result['quote_record_id']}
        if prior_display and 'presentation_arguments' in view:
            view['same_calculation_already_shown'] = prior_display
            source=prior_display.get('latest_guest_event')
            if source:
                view['redisplay_only_if_price_requested_again'] = {
                    **view.pop('presentation_arguments'), 'repeat_source_id':source,
                    'repeat_reason':'The guest asks to see the price again.'}
                view['repeat_guidance'] = (
                    'If the latest guest asks for the fare again, use this entire redisplay object, adding '
                    'reply_fields for any other questions. Otherwise address only the new point.')
            else:
                view['repeat_guidance'] = 'Already shown. No later guest request. Address only a new point or wait.'
        view['fare_options'] = [
            {'basis':key, 'offer_id':o['offer_id'], 'group_type':o.get('group_type'),
             'applies_when':deepcopy(o.get('applies_when')),
             'unresolved_inputs':deepcopy(o.get('unresolved_customer_inputs', []))}
            for key in ('offers','references','conditional_offers','conditional_references')
            for o in result.get(key, []) if o.get('offer_id')]
        view['fare_scope'] = {
            'base': 'Use the offer currency. No exchange rate was verified. Each option belongs to its own group type. A calculation does not confirm the guest has chosen it or that alternatives are unavailable. Keep reference and conditional amounts labelled with their party, service and eligibility.',
            'coverage': 'Read included and excluded with their qualifications. An unlisted component is unknown.',
            'charges': 'Each financial term applies under its own conditions. Party size does not establish room allocation or willingness to pay. Only supplement_scenarios records conditional combined calculations; this is not a booking.'}
        return view
    if name != 'present' or result.get('status') != 'success':
        return deepcopy(result)
    receipt = {key: deepcopy(result[key]) for key in (
        'status', 'kind', 'product_id', 'names', 'package_id', 'package_version',
        'start_item_index', 'next_item_index', 'total_items', 'complete',
        'already_presented', 'reason', 'correction', 'execution_state', 'delivery_confirmed',
        'rehearsal_only', 'repeat_source_id', 'repeat_reason', 'source_as_of',
        'quote_source_id', 'presentation_id', 'display_language', 'unavailable_ids'
    ) if key in result}
    receipt['view'] = 'committed_presentation_receipt'
    receipt['requested_product_ids'] = deepcopy(arguments.get('ids', []))
    receipt['meaning'] = (
        'The guest-visible content is stored verbatim in the presentation and tool records. '
        'This receipt reports only display scope and progress, not product facts. '
        'Partial or already-presented content is not a new full introduction. '
        'Use the read/quote results already available for factual reasoning; '
        'read_catalog can retrieve further product facts when needed. '
        'External delivery, inventory and booking are not confirmed by display.'
    )
    if result.get('kind') == 'introduction':
        if result.get('complete') and not result.get('already_presented'):
            receipt['meaning'] += ' The complete introduction is on screen. A single short personal question or answer is usually enough.'
        receipt['shown_items'] = [
            {key: deepcopy(item[key]) for key in ('id', 'kind', 'material_id') if key in item}
            for item in result.get('items', [])
        ]
    elif result.get('kind') == 'quote':
        receipt['meaning'] += (' The displayed card already gives the price breakdown, conditions and gaps from quote_source_id. '
                               'Focus chat on the guest-specific difference or unanswered question. Restate a figure only if it helps answer the guest.')
    else:
        receipt['shown_cards'] = [
            {'id': card['id'], 'names': deepcopy(card['names']),
             'dimensions': list(card.get('details', {})),
             'material_ids': deepcopy(card.get('material_ids', []))}
            for card in result.get('cards', [])
        ]
    return receipt
