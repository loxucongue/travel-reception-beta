"""Carry source results across turns without treating assistant prose as evidence."""
import json
from copy import deepcopy
from sqlalchemy import select, or_, and_
from beta.db import Record
from beta.evidence_projection import compact_evidence
from beta.business_clock import business_date

SOURCE_TOOLS={'read_catalog','search_catalog','compare_options','quote','load_skill','calculate_dates','present'}
INFORMATIONAL_TOOLS={'read_catalog','search_catalog','compare_options','quote'}
INFORMATIONAL_STATUSES={'insufficient_data','not_applicable','conflict'}
# A sourced 11-day schedule plus its operating qualifications is about 21k
# characters after lossless evidence indexing. Keep that unit together instead
# of retaining only generic facts. Larger results still use bounded projections
# and explicit reload references; this does not enlarge raw message history.
SOURCE_CONTEXT_CHARS=24000
SOURCE_DIRECTORY_CHARS=4000
DATED_SOURCE_TOOLS=SOURCE_TOOLS-{'load_skill','calculate_dates'}


def latest_display(db, session_id):
    """Only the identity of what was shown, independent of quote validity."""
    item = Record.payload
    keys = ('kind', 'release_id', 'product_id', 'next_item_index', 'cards')
    row = db.execute(select(*(item[key] for key in keys)).where(
        Record.kind=='presentation', Record.owner==session_id)
        .order_by(Record.created_at.desc(), Record.id.desc()).limit(1)).first()
    if not row:
        return {}
    kind, release_id, product_id, progress, cards = row
    if kind in ('recommendation', 'itinerary'):
        product_id = cards[0].get('id') if cards and len(cards)==1 else None
    elif kind != 'quote' and not (kind == 'introduction' and progress):
        return {}
    if not product_id or not release_id:
        return {}
    return {'kind':kind, 'product_id':product_id, 'release_id':release_id}


def latest_discussion(db, session_id):
    # Text-only context is tied to its actual message. A newer presentation,
    # even a comparison, supersedes it. No product choice is inferred.
    row = db.scalar(select(Record).where(Record.owner == session_id,
        (Record.kind == 'presentation') | ((Record.kind == 'message') &
        (Record.payload['action'].as_string().in_(['consultation', 'contact_invitation'])) &
        (Record.payload['discussed_route_ids'].as_string().is_not(None))))
        .order_by(Record.created_at.desc(), Record.id.desc()).limit(1))
    if not row or row.kind != 'message' or row.payload.get('role') != 'assistant':
        return {}
    return {'message_id': row.id, 'release_id': row.payload['release_id'],
            'ids': row.payload['discussed_route_ids']}


def visible_product_receipts(db, session):
    """Committed presentation IDs only, independent of the recent-history window."""
    release = session.payload['release_id']
    columns = [Record.payload[key] for key in ('kind', 'product_id', 'items', 'cards')]
    query = select(*columns).where(Record.owner==session.id, Record.kind=='presentation',
                                   Record.payload['release_id'].as_string()==release)
    products = {}
    for kind, pid, items, cards in db.execute(query):
        if kind=='quote' and pid:
            products.setdefault(pid, {})['quoted'] = True
        if kind=='introduction' and pid:
            products.setdefault(pid, {}).setdefault('images', set()).update(
                i['material_id'] for i in items or [] if i.get('material_id'))
        for card in cards or []:
            if card.get('id') and card.get('material_ids'):
                products.setdefault(card['id'], {}).setdefault('images', set()).update(card['material_ids'])
    return {'release_id':release, 'products':products}


def _displayed_adult_fares(db, session, card, snapshot):
    """Read the visible comparison, never transfer a prior calculation to a new turn."""
    from decimal import Decimal
    from beta.quote_presentation import owned_calculation, pricing_context
    from beta.scoped_rules import permission_denied

    quoted = card.get('quotation') or {}
    comparison = quoted.get('party_comparison') or {}
    product = card.get('product_id')
    if (comparison.get('status') not in ('success', 'partial')
            or not session or not snapshot or not snapshot['config'].get('party_comparison')
            or card.get('release_id') != session.payload.get('release_id')
            or card.get('execution_state') != 'recorded_for_rehearsal'
            or not product or product != comparison.get('product_id')
            or card.get('source_as_of') != business_date().isoformat()
            or comparison.get('as_of') != card['source_as_of']):
        return
    mode = session.payload['mode']
    if any(tool not in snapshot['config']['tools'] or permission_denied(snapshot, tool, [product], mode)
           for tool in ('quote', 'present')):
        return
    source = owned_calculation(db, session, snapshot, card.get('quote_source_id'))
    if not source:
        return
    binding = source.payload['quote_binding']
    # A new message alone preserves this receipt. A repricing input, mode,
    # market, calendar day or release change removes its figures entirely.
    if (binding.get('source_revision') != card.get('source_revision')
            or binding.get('pricing_context') != pricing_context(db, session)
            or source.payload.get('result') != quoted
            or source.payload['arguments'] != {k:v for k,v in card['query'].items()
                                               if k != 'party_comparison_scope'}):
        return
    data = {k:deepcopy(comparison[k]) for k in (
        'status', 'as_of', 'group_type', 'currency', 'departure', 'eligible_departure_dates',
        'valid_from', 'valid_until', 'baseline_adults', 'unpriced_sizes') if k in comparison}
    data['date_scope'] = 'Price eligibility only. Departure operation, availability and booking deadline remain unverified.'
    data['rows'] = [{k:r[k] for k in ('adults','amount','difference_per_adult')}
                    for r in comparison['rows']]
    data['same_unit_fare_for_priced_examples'] = all(Decimal(r['difference_per_adult']) == 0 for r in data['rows'])
    guide = quoted.get('fare_guide_language') or {}
    if guide.get('evidence'):
        data['guide_language'] = guide['value']
    notice = (comparison.get('eligibility') or {}).get('minimum_notice_days')
    if notice is not None:
        data['minimum_notice_days_for_this_rate_only'] = notice
    return data


def introduction_context(db, session_id, *, snapshot=None):
    """Keep actual introduction execution independent of other display traffic.

    Filter before bounding the query. These are communication records, not
    product facts or a judgement that a new introduction is appropriate.
    """
    rows=list(db.scalars(select(Record).where(
        Record.kind=='presentation', Record.owner==session_id,
        Record.payload['kind'].as_string()=='introduction')
        .order_by(Record.created_at.desc(), Record.id.desc()).limit(31)))
    quotes = list(db.scalars(select(Record).where(
        Record.kind=='presentation', Record.owner==session_id,
        Record.payload['kind'].as_string()=='quote')
        .order_by(Record.created_at.desc(),Record.id.desc()).limit(3)))
    seen = [{'product_id':q.payload.get('product_id'),'release_id':q.payload.get('release_id'),
             'source_revision':q.payload.get('source_revision'),
             'query':q.payload.get('query'),'presentation_id':q.id,
             'quote_kind':(q.payload.get('quotation') or {}).get('quote_kind'),
             'has_price':any((q.payload.get('quotation') or {}).get(k) for k in
                             ('offers','references','conditional_offers','conditional_references'))} for q in quotes]
    if quotes and snapshot:
        session = db.get(Record, session_id)
        for item, row in zip(seen, quotes):
            if fares := _displayed_adult_fares(db, session, row.payload, snapshot):
                item['shown_adult_comparison'] = fares
    displays = {'recent_quote_displays':seen,
                'quote_history_scope':(
                    'Cards already shown. Do not automatically resend. For what the guest saw, trust '
                    'shown_adult_comparison over old prose. '
                    'Each row is an adult example per person. A zero difference means the same fare, not a discount. '
                    'Only the listed dates and terms apply. A rate notice is not a booking or permit deadline. '
                    'No comparison here means no price difference can be inferred. For new terms or a new price '
                    'request use quote. These receipts cannot authorize a quote, a reservation or a room charge.')} if seen else {}
    discussion = latest_discussion(db,session_id)
    return {**displays,'last_single_product_display':{} if discussion else latest_display(db,session_id),
        'last_text_discussion':discussion,
        'recorded_introductions':[
        {'id':row.id, **{key:row.payload.get(key) for key in (
            'product_id','package_id','package_version','release_id',
            'execution_state','start_item_index','next_item_index','total_items',
            'complete','repeat_source_id','repeat_reason','introduction_variant','shown_indices')}} for row in rows[:30]],
        'introduction_history':{'has_older':len(rows)>30,
            'visible_executions':min(len(rows),30),
            'scope':'Recent introduction executions only, newest first. Quote and recommendation cards do not evict this history. An omitted execution is not proof of no previous introduction. Partial execution is not completion. Release and package versions describe what was shown, not current product truth. The present tool checks full stored execution history for repeat prevention.'}}


def read_history(db, session_id, before_event_id='', limit=10):
    query=select(Record).where(Record.owner==session_id,Record.kind=='message')
    if before_event_id:
        cursor=db.get(Record,before_event_id)
        if not cursor or cursor.owner!=session_id or cursor.kind!='message':
            raise ValueError('History cursor must be a message in this conversation')
        query=query.where(or_(Record.created_at<cursor.created_at,
                             and_(Record.created_at==cursor.created_at,Record.id<cursor.id)))
    rows=list(db.scalars(query.order_by(Record.created_at.desc(),Record.id.desc()).limit(limit+1)))
    more=len(rows)>limit
    page=rows[:limit]
    return {'status':'success','messages':[
        {'event_id':r.id,'role':r.payload['role'],'content':r.payload['content'],
         **({'actor':r.payload['actor']} if r.payload.get('actor')=='advisor' else {}),
         **({'occurred_at':r.payload['occurred_at']} if r.payload.get('occurred_at') else {}),
         'created_at':r.created_at.isoformat()} for r in reversed(page)],
        'has_older':more,'next_before_event_id':page[-1].id if more else None,
        'scope':'Current conversation messages only. Assistant statements prove prior communication, not product truth or completed external actions. Customer corrections take precedence over earlier needs.'}


def consultation_state(trip, communication):
    """Project stored needs, not storage defaults, into model context.

    Only an untouched unknown claim is omitted. An explicit undecided/refused
    answer, false value, source revision or correction remains visible. The
    original records are never mutated and remain the authoritative history.
    """
    from copy import deepcopy
    from beta.domain import Claim
    empty_claim = Claim().model_dump(mode='json')

    def project(value):
        result = {}
        for key, item in value.items():
            if key in ('schema_version', 'customer_id', 'conversation_ids'):
                continue
            if item == empty_claim or item == [] or item == {}:
                continue
            result[key] = deepcopy(item)
        return result

    return {'trip': project(trip), 'communication': project(communication),
            'state_note': 'These are persisted notes as of their evidence and revision, not an interpretation of the latest dialogue. Reconcile new customer statements and active alternatives with update_trip before describing them as recorded. A product year is not a customer-confirmed year. Omitted fields have no recorded information. Undecided, declined and inferred claims remain explicit; do not infer a customer preference from missing data.'}


def comparison_context(entry):
    """Keep the complete comparison summary; mark omitted day tables explicitly.

    This is a context view, not a modified tool result. No row, source, qualifier
    or option inside the retained comparison is truncated or reinterpreted.
    """
    if entry['tool'] != 'compare_options' or not entry['result'].get('itinerary_comparison'):
        return None
    view=deepcopy(entry)
    omitted=[]
    for index,option in enumerate(view['result'].get('options',[])):
        dimensions=option.get('dimensions',{})
        if 'itinerary' in dimensions:
            del dimensions['itinerary']
            omitted.append({'path':['options',index,'dimensions','itinerary'],
                            'reload':{'tool':'read_catalog','arguments':{'ids':[option['id']],'dimensions':['itinerary']}}})
    if not omitted:return None
    view['context_view']={'kind':'comparison_summary','omitted':omitted,
        'meaning':'The full shared/different comparison and other dimensions are retained with their source evidence and unknowns. '
        'Detailed day schedules at the listed paths are NOT in this context; omission does not mean no itinerary or service. '
        'Use the reload calls when day-level detail is needed. The original complete tool result remains recorded under source_call_id.'}
    return view


def presentation_source(entry):
    """Reuse displayed catalogue evidence, never generated recommendation reasons.

    This is a view of the successful execution, not a new rendering. Retain
    exactly the shown partial items, their scope and source quotations.
    """
    view=deepcopy(entry)
    for field in ('reasons','follow_up','customer_message'):
        view['arguments'].pop(field,None)
    for card in view['result'].get('cards',[]):
        card.pop('reason',None)
    view['context_view']={'kind':'displayed_catalogue_evidence',
        'meaning':'Source fields already shown in rehearsal, not a new presentation. Generated recommendation reasons are excluded. Display does not establish customer selection, booking or external delivery.'}
    return view


def catalogue_fact_context(entry, *, retain_itinerary=False):
    """Retain complete per-product facts before large media/day collections.

    This is a projection of the actual read, never a fresh catalogue lookup.
    All returned facts (including conflicting values and their qualifications),
    availability and operating conditions remain together. Omitted collections
    have explicit reload paths; neither omission nor display proves absence.
    """
    if entry['tool'] != 'read_catalog' or not entry['result'].get('items'):
        return None
    view = deepcopy(entry)
    omitted = []
    for index, item in enumerate(view['result']['items']):
        if retain_itinerary and isinstance(item.get('itinerary'), dict):
            # Keep every structured day and its evidence together. Source-text
            # excerpts can be very large; removing those duplicates must not
            # also remove the day/activity/overnight associations. Unknowns,
            # qualifiers and transport data are copied without interpretation.
            outline = deepcopy(item['itinerary'])
            outline.pop('source_text', None)
            for day in outline.get('days', []):
                if isinstance(day, dict):
                    day.pop('source_text', None)
            item['itinerary_outline'] = outline
        for dimension, fields in (
            ('materials', ('material_ids', 'material_references')),
            ('itinerary', ('itinerary',)),
            ('financial_terms', ('financial_terms',)),
            ('introduction', ('available_introductions',)),
        ):
            removed = [field for field in fields if field in item]
            for field in removed:
                del item[field]
            if removed:
                omitted.append({'paths': [['items', index, field] for field in removed],
                    'reload': {'tool': 'read_catalog', 'arguments': {'ids': [item['id']], 'dimensions': [dimension]}}})
        item['view'] = 'retained_facts'
        item['coverage'] = 'All facts from this specific read are retained, not all facts in the catalogue. Consult context_view.omitted for collections not retained here.'
    if not omitted:
        return None
    view['context_view'] = {'kind': 'catalogue_facts', 'omitted': omitted,
        'meaning': 'Complete returned fact records, source qualifications and applicability are retained together. When present, itinerary_outline retains every structured day, its activities, overnight, transport, evidence and unknowns; only source_text excerpts are omitted. It is a source reference, not the customer plan or a confirmed booking. Other listed collections remain in the original tool record and can be reloaded. Omission is not absence. This view does not select a customer preference or validate a new conclusion.'}
    return view


def read_result_directory(result):
    """Directory of a prior read, without promoting prose or inventing availability.

    When a large read is evicted, preserve enough to discover and reload it.
    Material zero is known only when that dimension was actually returned.
    """
    entries=[]
    for item in result.get('items',[]):
        if not isinstance(item,dict) or not item.get('id'):continue
        entry={key:deepcopy(item[key]) for key in ('id','names','kind','available_dimensions') if key in item}
        entry['reload']={'tool':'read_catalog','arguments':{'ids':[item['id']]}}
        if 'material_references' in item:
            entry['materials']={'state':'previously_read','count':len(item['material_references']),
                'reload':{'tool':'read_catalog','arguments':{'ids':[item['id']],'dimensions':['materials']}}}
        else:entry['materials']={'state':'not_loaded'}
        entries.append(entry)
    return entries


def source_context(db,session_id,snapshot,max_chars=SOURCE_CONTEXT_CHARS,*,mode=None):
    # Most recent value per tool arguments; bounded indexed per-session query.
    rows=list(db.scalars(select(Record).where(Record.kind=='tool',Record.owner==session_id)
        .order_by(Record.created_at.desc(),Record.id.desc()).limit(100)))
    # Loaded methods remain active across turns. New price tables must not
    # silently evict them. Within each group keep recency order; this does not
    # infer relevance or select a product on the model's behalf.
    # Product reads precede display copies. A long introduction must not evict
    # the very source qualifications needed to answer the next question.
    rows.sort(key=lambda row: (0 if row.payload.get('name') == 'load_skill' else
                              2 if row.payload.get('name') == 'present' else 1))
    seen=set();entries=[];omitted=[];directory_chars=0
    from beta.evidence_projection import reference_configured_rules
    from beta.scoped_rules import resolve_rules
    configured_rules=resolve_rules(snapshot.get('rules',[]),mode=mode) if mode is not None else []
    session=db.get(Record,session_id)

    def fits(entry):
        # The runtime uses this exact lossless source projection, not the much
        # larger raw storage shape. Count the combined list (including its index).
        return len(json.dumps(compact_evidence([*entries,entry]),ensure_ascii=False))<=max_chars

    for row in rows:
        p=row.payload
        status=p.get('result',{}).get('status')
        if p.get('name') not in SOURCE_TOOLS:continue
        # Rejected calls are retained verbatim for auditing (including raw
        # JSON strings). Only a validated invocation can establish a missing
        # fare or an inapplicable service. Never reload an unexecuted request.
        if not isinstance(p.get('arguments'),dict) or p['result'].get('reason')=='action_not_open':
            continue
        # A completed lookup can establish a gap or an inapplicable condition.
        # Keep that evidence across turns instead of restoring only earlier
        # success. Technical/permission failures are not catalogue evidence.
        if status!='success' and not (p['name'] in INFORMATIONAL_TOOLS and status in INFORMATIONAL_STATUSES):continue
        if p.get('release_digest')!=snapshot['digest']:continue
        if p['name']=='present' and not (p['result'].get('items') or p['result'].get('cards') or p['result'].get('quotation')):continue
        # Identical arguments can show disjoint parts of one introduction.
        # A later empty/idempotent call must not erase previously shown facts.
        key=row.id if p['name']=='present' else json.dumps([p['name'],p['arguments']],sort_keys=True)
        if key in seen:continue
        seen.add(key)
        price_source=row if p['name']=='quote' else (
            db.get(Record,p['result'].get('quote_source_id',''))
            if p['name']=='present' and p['result'].get('kind')=='quote' else None)
        reload=({'reload':{'tool':'quote','arguments':price_source.payload['arguments']},
                 'reload_scope':'Previous query only; reassess its parameters against the current customer request.'}
                if price_source else {'reload':{'tool':'read_catalog','arguments':{'ids':p['arguments'].get('ids',[])}}}
                if p['name']=='present' else {})
        if price_source and session:
            from beta.quote_presentation import pricing_context
            binding=price_source.payload.get('quote_binding',{})
            if (binding.get('source_revision')!=session.revision or
                    binding.get('pricing_context')!=pricing_context(db,session)):
                old=price_source.payload['result']
                missing_band=(p['name']=='quote' and old.get('quote_kind')=='unpriced'
                              and 'applicable_recorded_price_band' in old.get('missing',[]))
                boundary={'reason':'historical_quote_context; figures remain in original history, not current pricing evidence. Query current conditions before sharing a price.'}
                if missing_band:
                    # No stale amounts or previous party counts used as current evidence.
                    boundary={'prior_catalogue_gap':'no_applicable_rate_for_previous_query',
                              'reason':'historical_quote_context; no recorded price for the prior request. '
                                       'Answer using current product terms. Asking the same question or rerunning '
                                       'unchanged inputs will not supply the missing rate. Recheck changed conditions.'}
                omitted.append({'tool':p['name'],'arguments':p['arguments'],'source_call_id':row.id,**reload,**boundary})
                continue
        if p['name'] in DATED_SOURCE_TOOLS and p['result'].get('source_as_of')!=business_date().isoformat():
            omitted.append({'tool':p['name'],'arguments':p['arguments'],'source_call_id':row.id,**reload,
                'reason':'business_date_changed_or_unknown; reload to check current validity and price notice conditions'})
            continue
        entry={'tool':p['name'],'arguments':p['arguments'],'result':p['result'],'source_call_id':row.id}
        if p['name']=='present':entry=presentation_source(entry)
        if p['name']=='search_catalog' and mode is not None and session and session.payload.get('trip_id'):
            from beta.search_evidence import discovery_view
            trip=db.get(Record,session.payload['trip_id'])
            if trip and trip.kind=='trip':
                entry['result']=discovery_view(p['result'],p['arguments'],trip.payload,snapshot,mode)
        entry=reference_configured_rules(entry,configured_rules)
        if p['name']=='load_skill':
            # system_context reloads the authorized frozen method; saved text
            # is never policy. Preserve selection without duplicating its body.
            entry={**entry,'result':{'status':'success'},'context_view':{'kind':'method_selection',
                'meaning':'Instructions are reloaded from the current frozen configuration with permission and mode checks.'}}
        if fits(entry):
            entries.append(entry)
            continue
        views=(catalogue_fact_context(entry, retain_itinerary=True),
               catalogue_fact_context(entry), comparison_context(entry))
        view=next((candidate for candidate in views if candidate is not None and fits(candidate)),None)
        if view is not None:
            entries.append(view)
        else:
            missing={'tool':p['name'],'arguments':p['arguments'],'source_call_id':row.id,**reload,
                'reason':'context_capacity; repeat a focused source query when needed'}
            if p['name']=='read_catalog':
                directory=read_result_directory(p['result'])
                kept=[]
                for item in directory:
                    size=len(json.dumps(item,ensure_ascii=False))
                    if directory_chars+size>SOURCE_DIRECTORY_CHARS:continue
                    kept.append(item);directory_chars+=size
                missing['previously_read_objects']=kept
                missing['directory_incomplete']=len(kept)<len(directory)
                missing['directory_meaning']='Index of the actual prior read, not retained product facts. Material counts describe returned catalogue references, not new display, rights or availability. Reload the indicated dimension to use its facts or images; omitted detail is not absent information.'
            omitted.append(missing)
    # Selection metadata comes from recorded executions, not product text.
    # Keep it even when the large data result did not fit the context budget.
    successful_tools=sorted({row.payload['name'] for row in rows
        if row.payload.get('release_digest')==snapshot['digest']
        and row.payload.get('result',{}).get('status')=='success'})
    # Explicit load_skill selections persist as sources. Automatic operation
    # activation belongs to the current turn, not this historical evidence.
    return {'release_digest':snapshot['digest'],'sources':entries,'omitted_reload_if_needed':omitted,
            'successful_tools':successful_tools}
