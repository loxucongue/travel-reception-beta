"""Model-facing display receipts; full rendered data stays in execution records.

Presentation changes what the guest sees, not product knowledge. A following
model call needs the committed display scope/progress; read tools remain the
source for factual reasoning. This projection never changes or edits a reply.
"""
from copy import deepcopy


def model_tool_result(name, arguments, result):
    if name == 'quote' and 'financial_terms' in result:
        view = deepcopy(result)
        view['fare_scope'] = {
            'base': 'Use only the matching offer and its party, service, date and eligibility. Keep reference and conditional amounts labelled.',
            'coverage': 'Read included and excluded with their qualifications. An unlisted component is unknown.',
            'charges': 'Each financial term applies under its own conditions. Party size does not establish room allocation or willingness to pay. Only supplement_scenarios records conditional combined calculations; this is not a booking.'}
        return view
    if name != 'present' or result.get('status') != 'success':
        return deepcopy(result)
    receipt = {key: deepcopy(result[key]) for key in (
        'status', 'kind', 'product_id', 'names', 'package_id', 'package_version',
        'start_item_index', 'next_item_index', 'total_items', 'complete',
        'already_presented', 'execution_state', 'delivery_confirmed',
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
        receipt['shown_items'] = [
            {key: deepcopy(item[key]) for key in ('id', 'kind', 'material_id') if key in item}
            for item in result.get('items', [])
        ]
    elif result.get('kind') == 'quote':
        receipt['meaning'] += ' The quotation card uses the exact quote_source_id result, with its original conditions and gaps.'
    else:
        receipt['shown_cards'] = [
            {'id': card['id'], 'names': deepcopy(card['names']),
             'dimensions': list(card.get('details', {})),
             'material_ids': deepcopy(card.get('material_ids', []))}
            for card in result.get('cards', [])
        ]
    return receipt
