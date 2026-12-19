"""Render an owned quote record; no generated amount or semantic intent check."""
from copy import deepcopy
from sqlalchemy import select
from beta.config import digest
from beta.db import Job, Record, put
from beta.business_clock import business_date

PRICE_NEEDS = ('party_size', 'composition', 'travel_party', 'dates', 'duration', 'selected_route', 'service_mode')


def pricing_context(db, session):
    trip = db.get(Record, session.payload['trip_id'])
    if not trip or trip.kind != 'trip':
        raise ValueError('Missing trip')
    # The entry market selects a communication style, not a traveller's
    # nationality or a tariff. Never replay a saved card in a changed context.
    return digest({'trip': {key: trip.payload.get(key) for key in PRICE_NEEDS},
                   'mode': session.payload['mode'], 'market': session.payload.get('market', '')})


def matching_quote(db, session, product_id, quotation, language=None):
    """Compare complete terms against the latest card, ignoring only the call ID."""
    stmt = select(Record).where(
        Record.kind=='presentation', Record.owner==session.id,
        Record.payload['kind'].as_string()=='quote',
        Record.payload['release_id'].as_string()==session.payload['release_id'],
        Record.payload['product_id'].as_string()==product_id)
    if language:
        stmt = stmt.where(Record.payload['display_language'].as_string()==language)
    latest = db.scalar(stmt.order_by(Record.created_at.desc(),Record.id.desc()).limit(1))
    def signature(value):
        return digest({k:v for k,v in value.items() if k!='quote_record_id'})
    if latest and quotation and signature(latest.payload['quotation']) == signature(quotation):
        return latest


def repeat_requested(db, session, previous, args, job_id):
    if not args.get('repeat_source_id') or not args.get('repeat_reason','').strip():
        return False
    job = db.get(Job,job_id) if job_id else None
    if job_id and (not job or job.owner!=session.id or job.kind=='followup'
                   or job.payload.get('trigger')=='advisor_supplement'):
        return False
    guest = db.scalar(select(Record).where(
        Record.kind=='message',Record.owner==session.id,
        Record.payload['role'].as_string()=='user')
        .order_by(Record.created_at.desc(),Record.id.desc()).limit(1))
    return bool(guest and guest.id==args['repeat_source_id'] and guest.created_at>=previous.created_at
                and previous.payload['source_revision']<session.revision)


def owned_calculation(db,session,snapshot,source_id):
    # Identity only. Availability, grants, revision, business date, changed
    # input and duplicate checks remain mandatory at presentation time.
    source=db.get(Record,source_id) if isinstance(source_id,str) and source_id else None
    if (source and source.kind in ('tool', 'prepared_quote') and source.owner==session.id
            and source.payload.get('name')=='quote' and source.payload.get('quote_binding')
            and source.payload.get('release_digest')==snapshot['digest']):
        if source.kind == 'prepared_quote':
            from beta.prepared_fares import valid_preparation
            if not source.payload.get('offered_for_display') or not valid_preparation(db, session, snapshot, source):
                return
        return source


def present_quote(db, session, snapshot, service, args, job_id=None):
    source = owned_calculation(db,session,snapshot,args['quote_source_id'])
    invalid = {'status':'not_applicable','reason':'quote_source_not_available',
               'correction':'Call quote for the intended product in this conversation, then use its quote_record_id.'}
    if not source:
        return invalid
    payload = source.payload
    product_id = payload['arguments']['product_id']
    if product_id not in service.entities or (args['ids'] and args['ids'] != [product_id]):
        return invalid
    from beta.scoped_rules import permission_denied
    if any(tool not in snapshot['config']['tools'] or
           permission_denied(snapshot,tool,[product_id],session.payload['mode']) for tool in ('quote','present')):
        return {'status':'not_applicable','reason':'tool_permission_denied'}
    from beta.locale_resources import available, language_gap, MissingTranslation
    if not available(snapshot['config'],args['display_language'],session.payload['mode'],
                     session.payload.get('market',''),[product_id]):
        return language_gap(args['display_language'],'locale_scope')
    binding = payload['quote_binding']
    if (binding['source_revision'] != session.revision or
            binding['pricing_context'] != pricing_context(db, session) or
            payload['result'].get('source_as_of') != business_date().isoformat()):
        return {'status':'not_applicable','reason':'quote_context_changed',
                'correction':'The customer turn, pricing-related notes or business date changed. Reassess and query quote again before presenting. The old calculation stays in history.'}
    # A price gap certifies neither a fare nor any action by the desk.
    # Refuse the composite before writing a card. Never edit the agent's prose.
    if payload['result'].get('quote_kind')=='unpriced' and args.get('follow_up','').strip():
        return {'status':'not_applicable','reason':'unpriced_question_outside_receipt',
                'correction':'Nothing displayed. For a sourced gap use reply with quote_source_id and optional approved reply_fields, omitting follow_up and asked_for. For a separate guest decision use consultation. A missing rate proves no desk work.'}
    previous = db.scalar(select(Record).where(Record.kind=='presentation',Record.owner==session.id,
        Record.payload['quote_source_id'].as_string()==source.id,
        Record.payload['display_language'].as_string()==args['display_language']).limit(1))
    if previous:
        return {'status':'success','kind':'quote','already_presented':True,
                'display_language':args['display_language'],
                'quote_source_id':source.id,'presentation_id':previous.id}
    identical = matching_quote(db,session,product_id,payload['result'],args['display_language'])
    if identical and not repeat_requested(db,session,identical,args,job_id):
        return {'status':'success','kind':'quote','already_presented':True,
                'display_language':args['display_language'],'product_id':product_id,
                'quote_source_id':identical.payload['quote_source_id'],'presentation_id':identical.id,
                'reason':'same_quote_already_shown',
                'correction':'Nothing was shown. For an explicit price request copy redisplay_only_if_price_requested_again from quote with its repeat_source_id and repeat_reason, plus other requested reply_fields. Otherwise address the new point without quote_source_id or wait.'}
    query = deepcopy(payload['arguments'])
    party=payload['result'].get('party_context',{})
    if party.get('bound_service_mode'):
        query['group_type']=party['bound_service_mode']
    if timing := party.get('time_basis'):
        # The requested window is audit data. Only retain effective fare
        # dates on the displayed card and in later consultation summaries.
        effective = payload['result']['effective_query']
        for key in ('departure_window','departure'):
            query.pop(key,None)
            if effective.get(key):
                query[key] = deepcopy(effective[key])
        query['time_basis'] = deepcopy(timing)
    comparison = payload['result'].get('party_comparison')
    if comparison:
        # Future turns see the query index, not the whole price record. The
        # hypothetical counts must stay separate from saved customer needs.
        query['party_comparison_scope'] = {
            'status': comparison['status'],
            'priced_adult_examples': [row['adults'] for row in comparison.get('rows', [])],
            'meaning': 'These counts are examples only. Use the guest-sourced trip for actual numbers.'}
    result = {'status':'success','kind':'quote','product_id':product_id,
        'names':deepcopy(service.entities[product_id]['names']),
        'quote_source_id':source.id,'source_as_of':payload['result']['source_as_of'],
        'display_language':args['display_language'],
        'query':query, 'quotation':deepcopy(payload['result']),
        'execution_state':'recorded_for_rehearsal','delivery_confirmed':False,
        'scope':'The guest can see this source-based quotation card in rehearsal. Its conditions and gaps are unchanged. No separate component prices, booking or external delivery have been created.'}
    if identical:
        result.update(repeat_source_id=args['repeat_source_id'],repeat_reason=args['repeat_reason'],
                      previous_presentation_id=identical.id)
    from beta.locale_rendering import extra_pack, fare
    if pack:=extra_pack(snapshot['config'],args['display_language']):
        try:
            result['localized_text']=fare(pack,result['quotation'])
        except MissingTranslation as exc:
            return language_gap(args['display_language'],exc.key)
    row = put(db,'presentation',{**result,'release_id':session.payload['release_id'],
        'source_revision':session.revision},owner=session.id)
    # A lookup, an unresolved fare or an idempotent read does not restart
    # a contact clock. Persist the business instant, not the DB audit clock.
    if (snapshot['config']['modes'][session.payload['mode']].get('contact_followup_minutes')
            and any(payload['result'].get(key) for key in
                    ('offers','references','conditional_offers','conditional_references'))):
        from beta.business_clock import business_now
        session.payload = {**session.payload, 'latest_priced_display':{
            'at': business_now().isoformat(), 'release_id':session.payload['release_id'],
            'presentation_id':row.id}}
    return {**result,'presentation_id':row.id}
