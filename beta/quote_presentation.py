"""Render an owned quote record; no generated amount or semantic intent check."""
from copy import deepcopy
from sqlalchemy import select
from beta.config import digest
from beta.db import Record, put
from beta.business_clock import business_now

PRICE_NEEDS = ('party_size', 'composition', 'travel_party', 'dates', 'duration', 'selected_route')


def pricing_context(db, session):
    trip = db.get(Record, session.payload['trip_id'])
    if not trip or trip.kind != 'trip':
        raise ValueError('Missing trip')
    return digest({key:trip.payload.get(key) for key in PRICE_NEEDS})


def present_quote(db, session, snapshot, service, args):
    source = db.get(Record, args['quote_source_id'])
    invalid = {'status':'not_applicable','reason':'quote_source_not_available',
               'correction':'Call quote for the intended product in this conversation, then use its quote_record_id.'}
    if (not source or source.kind != 'tool' or source.owner != session.id or
            source.payload.get('name') != 'quote' or not source.payload.get('quote_binding')):
        return invalid
    payload = source.payload
    if payload.get('release_digest') != snapshot['digest']:
        return invalid
    product_id = payload['arguments']['product_id']
    # The owned, release-bound calculation determines the single product.
    # An optional caller-supplied ID is an assertion, never an override.
    if product_id not in service.entities or (args['ids'] and args['ids'] != [product_id]):
        return invalid
    from beta.scoped_rules import permission_denied
    if any(tool not in snapshot['config']['tools'] or
           permission_denied(snapshot,tool,[product_id],session.payload['mode']) for tool in ('quote','present')):
        return {'status':'not_applicable','reason':'tool_permission_denied'}
    binding = payload['quote_binding']
    if (binding['source_revision'] != session.revision or
            binding['pricing_context'] != pricing_context(db, session) or
            payload['result'].get('source_as_of') != business_now().date().isoformat()):
        return {'status':'not_applicable','reason':'quote_context_changed',
                'correction':'The customer turn, pricing-related notes or business date changed. Reassess and query quote again before presenting. The old calculation stays in history.'}
    previous = db.scalar(select(Record).where(Record.kind=='presentation',Record.owner==session.id,
        Record.payload['quote_source_id'].as_string()==source.id,
        Record.payload['display_language'].as_string()==args['display_language']).limit(1))
    if previous:
        return {'status':'success','kind':'quote','already_presented':True,
                'display_language':args['display_language'],
                'quote_source_id':source.id,'presentation_id':previous.id}
    result = {'status':'success','kind':'quote','product_id':product_id,
        'names':deepcopy(service.entities[product_id]['names']),
        'quote_source_id':source.id,'source_as_of':payload['result']['source_as_of'],
        'display_language':args['display_language'],
        'query':deepcopy(payload['arguments']), 'quotation':deepcopy(payload['result']),
        'execution_state':'recorded_for_rehearsal','delivery_confirmed':False,
        'scope':'The guest can see this source-based quotation card in rehearsal. Its conditions and gaps are unchanged. No separate component prices, booking or external delivery have been created.'}
    row = put(db,'presentation',{**result,'release_id':session.payload['release_id'],
        'source_revision':session.revision},owner=session.id)
    return {**result,'presentation_id':row.id}
