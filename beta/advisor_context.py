"""Prepare current product evidence without interpreting the customer's words.

This is a read-only prompt projection. No selection, price calculation, delivery,
or consent is performed here. Every read uses the same permission/scope path as
the model's tools; complete records remain in the frozen release.
"""
from copy import deepcopy
import json

from beta.catalog_actions import read_call
from beta.business_clock import business_date
from beta.evidence_projection import compact_evidence
from beta.presentation_context import add_charge_coverage, charge_options, followup_search_view, project_age_bounds, focus_party_options, focus_dimensions


def history_message(row):
    """Frame only stored conversation turns. Tool continuations use native roles."""
    role = row.payload['role']
    if role == 'user':
        prefix = f'[event_id={row.id}] '
    else:
        prefix = ''
    return {'role': role, 'content': prefix + row.payload['content']}


def reply_origins(rows):
    """Keep attribution out of the assistant utterances the model may imitate."""
    return [{'position':index, 'source':'advisor' if row.payload.get('actor')=='advisor' else 'assistant'}
            for index,row in enumerate(rows,1) if row.payload['role']=='assistant']


def timing_sources(trip):
    """Only point at recorded claims. Never promote a model note to a guest fact."""
    topics = {**{f'dates.{k}': c for k, c in trip.get('dates', {}).items()},
              'duration': trip.get('duration', {})}
    sources = {}
    for topic, claim in topics.items():
        references = [e['source_id'] for e in claim.get('evidence', [])
                      if e.get('source_kind') == 'customer_event' and e.get('source_id') and e.get('quote')]
        sources[topic] = {'state': claim.get('state', 'unknown'),
                          'guest_quote_event_ids': references}
        if topic.startswith('dates.'):
            sources[topic]['guest_words']=[e['quote'] for e in claim.get('evidence',[])
                              if e.get('source_kind')=='customer_event' and e.get('source_id') in references and e.get('quote')]
    return sources


def _product_view(product, presentation_enabled=True):
    """Factor repeated, identical qualifications only within one public product."""
    if product.get('kind') == 'route':
        add_charge_coverage(product,presentation_enabled)
    facts = product.get('facts', [])
    by_id = {f['id']: f for f in facts}
    for f in facts:
        qualifiers = f.get('qualifying_facts')
        if qualifiers and len(by_id) == len(facts) and all(q.get('id') and by_id.get(q['id']) == q for q in qualifiers):
            f['qualifying_fact_ids'] = [q['id'] for q in f.pop('qualifying_facts')]
    project_age_bounds(product)
    return product


def _conditions_view(product, *, essentials=False):
    """Keep whole topics, including conflicting records and their dependencies."""
    facts = product.get('facts', [])
    keys = {'service', 'reference_scope', 'product_scope', 'arrival_departure',
            'departure_reference', 'departure_schedule', 'operating_conditions', 'included', 'excluded',
            'group_terms', 'room', 'accommodation', 'pricing_condition',
            'price_scope', 'price_status', 'price_availability', 'service_options',
            'age', 'service_scope', 'scope', 'itinerary_precision', 'traveler_eligibility',
            'planning_scope', 'source_service_scope', 'accommodation_spec'}
    if essentials:
        keys={'reference_scope','product_scope','departure_schedule','departure_reference','operating_conditions',
              'arrival_departure','group_terms','service_scope','service','scope','traveler_eligibility'}
    pending = {f['id'] for f in facts if f['key'] in keys}
    keep = set()
    while pending:
        keep.update(pending)
        pending = {ref for f in facts if f['id'] in keep
                   for ref in f.get('qualifying_fact_ids', []) if ref not in keep}
    return {**product, 'facts': [f for f in facts if f['id'] in keep],
            'not_loaded': [*product['not_loaded'],
                           *sorted({f['key'] for f in facts if f['id'] not in keep})]}


def attach_itinerary_anchors(product, schedule):
    """Pair each computed span with its original label or operating fact."""
    from beta.operating_dates import reference_departures, ReferenceDepartureSchedule
    sequence=schedule.get('overnight_sequence',{})
    if sequence.get('status'):
        product['overnight_sequence']=deepcopy(sequence)
        if sequence.get('status')=='success':
            nights=schedule['days'][:-1]
            product['overnight_sequence']['documented_night_count']=len(nights)
            product['overnight_sequence']['night_labels']=[
                [day['day'],day['module_id'],day['overnight']['value']] for day in nights]
        for group in product['overnight_sequence'].get('consecutive_reference_stays',[]):
            days=schedule['days'][group['first_night']-1:group['last_night']]
            group['reference_label']=days[0]['overnight']['value']
            group['source_modules']=[day['module_id'] for day in days]
            # Compare only the two immediate neighbours of this exact span.
            # An absent/unknown night must not be replaced by a more distant stop.
            for key,night in (('previous_night',group['first_night']-1),
                              ('following_night',group['last_night']+1)):
                if not 1 <= night < len(schedule['days']):
                    continue
                row=schedule['days'][night-1]
                stay=row['overnight']
                label=stay.get('value')
                if (row['day']==night and stay.get('state')=='known'
                        and isinstance(label,str) and label.strip()):
                    group[key]=dict(night=night,module_id=row['module_id'],reference_label=label)
    duration=product.get('duration_days') or {}
    schedules=[f for f in product.get('facts',[]) if f['key']=='departure_schedule']
    if duration.get('state')!='known' or len(schedules)!=1:
        return
    spec=ReferenceDepartureSchedule.model_validate(schedules[0]['value'])
    if not spec.weekdays or (spec.end-spec.start).days>62:
        return  # Long seasons need a customer window through read_catalog.
    spans=reference_departures(schedules,dict(start=spec.start,end=spec.end),duration['value'])
    records=spans['records'][0]['matching_reference_dates']
    if records and all('local_itinerary_last_day' in r for r in records):
        product['reference_start_to_local_end']={
            'source':schedules[0]['id'],
            'dates':{r['date']:r['local_itinerary_last_day'] for r in records},
            'scope':'Reference local dates only. Use exact pairs, never infer return travel, inventory or conditions.'}


def _service_view(product):
    # Retain *all* qualifications for each retained value. If even the complete
    # condition set won't fit, expose just the itinerary boundary and reload.
    view = {k: v for k, v in product.items() if k not in ('facts', 'financial_terms', 'charge_coverage','reference_start_to_local_end')}
    view['not_loaded'] = [*view['not_loaded'], 'facts', 'financial_terms']
    return view


def product_references(snapshot, context):
    """Rank same-release objects once for current facts and regional methods."""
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
    for id in context.get('entry_candidates', {}).get('ids', []):
        add(id, 'entry_reference_only')
    discussion = context.get('last_text_discussion', {})
    if discussion.get('release_id') and discussion['release_id']==context.get('active_release_id'):
        for rid in discussion['ids']:
            add(rid,'discussed_in_text_not_selected')
    selected = trip.get('selected_route', {})
    if selected.get('state') == 'known':
        add(selected.get('value'), 'recorded_selection')
    for id in trip.get('discussing_routes', []):
        add(id, 'recorded_discussion')
    for id in trip.get('recommended_routes', []):
        add(id, 'recorded_recommendation')
    # Prefer a fresh inspection or a recorded discussion. A displayed item
    # only supplies a lookup key, never a guest preference or a price.
    shown = context.get('last_single_product_display', {})
    routes = {e['id'] for e in snapshot.get('catalog',{}).get('entities',[]) if e['kind']=='route'}
    if (not routes.intersection(references) and shown.get('release_id')
            and shown['release_id'] == context.get('active_release_id')):
        add(shown.get('product_id'), 'previously_shown_only')

    # When the model inspected several products but recorded no selection,
    # an oversized read may be reduced to a directory while a different
    # product's group limits survive. Restore current public terms only.
    evidence = context.get('retrieved_evidence', {})
    if (not routes.intersection(references) and evidence.get('release_digest') == snapshot['digest']
            and 'quote' in snapshot['config']['tools'] and 'read_catalog' in snapshot['config']['tools']):
        missing = evidence.get('omitted_reload_if_needed', [])
        indexed = {item.get('id') for entry in missing if entry.get('tool') == 'read_catalog'
                   for item in entry.get('previously_read_objects', []) if item.get('kind') == 'route'}
        for entry in [*evidence.get('sources', []), *missing]:
            if entry.get('tool') != 'quote':
                continue
            rid = entry.get('arguments', {}).get('product_id')
            # A prior rate gap can require fresh terms even if no oversized
            # read was saved. This is neither selection nor a current quote.
            gap=entry.get('prior_catalogue_gap')=='no_applicable_rate_for_previous_query'
            if rid in routes and (rid in indexed or gap):
                add(rid, 'previous_price_lookup_only_not_selected')
                if len(routes.intersection(references)) >= 2:
                    break

    return references


def additional_pictures(snapshot, item, context, mode):
    """Suggest only scoped, non-package photos on a completed single-product visit."""
    rid = item['id']
    release = context.get('active_release_id')
    if not release or not any(
            r.get('product_id') == rid and r.get('complete') is True and r.get('release_id') == release
            for r in context.get('recorded_introductions', [])):
        return
    omit = {mid for t in context.get('recent_visible_topics', []) for mid in t.get('media', [])}
    omit.update(context.get('_displayed_media', ()))
    for p in snapshot.get('catalog', {}).get('introductions', []):
        if (p['product_id'] == rid and p['status']=='approved' and
                (not p.get('service_modes') or mode in p['service_modes'])):
            for slot in p['items']:
                if slot['kind']=='material':
                    omit.add(slot['reference_id'])
                    omit.update(slot.get('material_by_language', {}).values())
    # The public read already checked usage permission. Exclude duplicates by hash too.
    blobs = {m['id']:m['sha256'] for m in snapshot.get('catalog',{}).get('materials', [])}
    seen = {blobs[mid] for mid in omit if mid in blobs}
    choices=snapshot.get('config',{}).get('delivery_choices') or {}
    if choices.get('reviewed_photos_only'):
        extra=[{'section':key,'languages':list(row['text'])}
               for key,row in choices.get('sections',{}).items()
               if rid==row['product_id'] and mode in row['modes']
               and all(blobs.get(mid) and blobs[mid] not in seen for mid in row['material_ids'])]
        if extra:
            return {'options':extra,'scope':'Optional new sections via show_detail. Use one only for a real need, or wait.'}
        return
    options = []
    for pic in item.get('material_references', []):
        mid=pic['id']
        if mid in blobs and blobs[mid] not in seen and pic.get('caption'):
            options.append({'id':mid,'caption':pic['caption'][:120]})
            seen.add(blobs[mid])
            if len(options)==3:
                break
    if options:
        return {'options':options, 'scope':'Outside the introduction and recorded displays. A caption helps choose a photo but cannot verify a stop, service or season. Choose one only if it adds something for this guest. Use recommendation with material_ids and reasons, or wait.'}


def _boundary_only(item, relationships, reload):
    """Use the original public rows, including nested dependencies, as one unit."""
    limits = [f for f in item.get('facts', []) if f['key']=='service_scope']
    if not limits or item.get('kind')!='route':
        return None
    return {**{key:item[key] for key in ('id','kind','names','destination_ids','source_version','available_introductions')
               if key in item}, 'facts':limits, 'relationships':relationships, 'reload':reload,
            'not_loaded':['all_other_facts','itinerary','materials','financial_terms']}


def _commercial_boundary(item, minimum, capacity):
    """Prefer whole, applicable sale conditions before falling back to itinerary alone.

    item is already the permission-filtered public read for exactly this route.
    Never slice individual facts or detach the nested qualification records.
    """
    if not minimum or item.get('kind') != 'route':
        return minimum
    rows = item.get('facts', [])
    visible = {f['id'] for f in minimum.get('facts', [])}
    for keys in (('group_terms', 'service'), ('departure_reference', 'departure_schedule')):
        block = [f for f in rows if f['key'] in keys and f['id'] not in visible]
        if not block:
            continue
        proposed = {**minimum, 'facts': [*minimum.get('facts', []), *block]}
        if _view_size(proposed) <= capacity:
            minimum = proposed
            visible.update(f['id'] for f in block)
    return minimum


def _view_size(product):
    return len(json.dumps(compact_evidence(product), ensure_ascii=False))


def _quoted_comparison(context, references):
    """Bind a prior visible quote to its route during a multi-product read.

    query_scope controls the party counts for arithmetic, not which product
    the guest means. Both normal and what-if reads can inspect alternatives.
    """
    if not any(a.get('tool') in ('quote', 'read_catalog', 'compare_options')
               for a in context.get('current_turn_actions', [])):
        return None
    previous = [key for key, links in references.items() if 'discussed_in_text_not_selected' in links]
    if len(previous) == 1:
        sent = previous[0]
    elif not previous and not context.get('last_text_discussion'):
        # A price card may have no accompanying route mention. Its receipt
        # qualifies only when it belongs to the current comparison itself.
        display = context.get('last_single_product_display', {})
        sent = display.get('product_id')
        if (display.get('kind') != 'quote' or display.get('release_id') != context.get('active_release_id')
                or 'inspected_this_turn' not in references.get(sent, [])):
            return None
    else:
        return None
    if any('recorded_selection' in links for key, links in references.items() if key != sent):
        return None
    if not any('inspected_this_turn' in links for key, links in references.items() if key != sent):
        return None
    shown = delivery_progress(context).get('shown_by_product', {})
    return sent if shown.get(sent, {}).get('quote_seen') else None


def advisor_context(snapshot, mode, context, *, max_chars=18000):
    references = product_references(snapshot, context)
    prior_offer = _quoted_comparison(context, references)
    products, omitted, inspected = [], [], []
    remaining = max_chars
    ordered = list(references)
    if prior_offer and len(ordered) > 3:
        # Reserve one of the existing three slots for the displayed route.
        # Other IDs remain available via the ordinary reload path.
        ordered.sort(key=lambda key: key != prior_offer)
    for id in ordered:
        relationships = references[id]
        reload = {'tool': 'read_catalog', 'arguments': {'ids': [id], 'detail_level': 'complete'}}
        if len(inspected) >= 3:
            omitted.append({'id': id, 'relationships': relationships, 'reason': 'context_capacity', 'reload': reload})
            continue
        result = read_call(snapshot, 'read_catalog', reload['arguments'], mode=mode)
        if result.get('status') != 'success' or not result.get('items'):
            omitted.append({'id': id, 'relationships': relationships, 'reason': result.get('reason', 'not_readable')})
            continue
        item = result['items'][0]
        minimal = _boundary_only(item, relationships, reload)
        if prior_offer and not minimal and item['kind'] == 'route':
            # Even when a route has no service-scope note, keep a public
            # identity and reload path. A blank fact list is not a denial.
            minimal = {key: item[key] for key in ('id', 'kind', 'names', 'source_version')}
            minimal.update(relationships=relationships, reload=reload, facts=[],
                           not_loaded=['facts', 'itinerary', 'materials', 'financial_terms'])
        inspected.append((id, relationships, reload, item, minimal, _view_size(minimal) if minimal else 0))

    # A comparison should not let one verbose itinerary displace the other
    # product's complete, short scope. Preserve ranking if even those do not fit.
    reserved = sum(entry[-1] for entry in inspected)
    if prior_offer and reserved <= remaining:
        # Preserve the readable set and every alternate's minimum evidence.
        inspected.sort(key=lambda row: row[0] != prior_offer)
    for id, relationships, reload, item, minimal, floor in inspected:
        fits = reserved <= remaining
        reserved -= floor
        capacity = remaining - reserved if fits else remaining
        product = {k: deepcopy(item[k]) for k in (
            'id', 'names', 'kind', 'supplier_id', 'destination_ids', 'source_version', 'evidence',
            'duration_days', 'start_place', 'end_place', 'facts',
            'applicable_rules', 'financial_terms', 'available_introductions',
            'available_dimensions', 'availability') if k in item}
        schedule = item.get('itinerary', {})
        attach_itinerary_anchors(product,schedule)
        product['relationships'] = relationships
        product['not_loaded'] = ['itinerary', 'materials']
        product['reload'] = reload
        _product_view(product,'present' in snapshot.get('config',{}).get('tools',()))
        charge_options(product,snapshot,mode,product['id'])
        # A passive reminder is not a fee enquiry. Preserve scoped coverage
        # and the route to the full record, not an unsolicited amount or memo.
        if (context.get('conversation_focus',{}).get('progress',{}).get('trigger')=='scheduled_review'
                and len(references)==1 and 'present' in snapshot.get('config',{}).get('tools',())
                and 'read_catalog' in snapshot['config']['tools'] and not context.get('human_control')
                and not context.get('advisor_collaboration')):
            options = additional_pictures(snapshot, item, context, mode)
            if options:
                product['additional_pictures'] = options
        if product.pop('financial_terms', None):
            product['not_loaded'].append('financial_terms')
            product['charge_lookup']={'ids':[id], 'dimensions':['financial_terms']}
        if _view_size(product) > capacity or 'previous_price_lookup_only_not_selected' in relationships:
            product = _conditions_view(product)
        if _view_size(product) > capacity:
            product = _conditions_view(product,essentials=True)
        if id == prior_offer and 'available_dimensions' in product and _view_size(product) > capacity:
            # The reloadable field directory is cheaper to omit than the
            # quoted route's schedule, group terms and overnight evidence.
            product.pop('available_dimensions')
            product['not_loaded'].append('available_dimensions')
        if id == prior_offer and _view_size(product)>capacity:
            # Exact, sourced nights and adjacent stops take precedence over derived
            # counts. The full sequence remains available through read_catalog.
            sequence=product.get('overnight_sequence',{})
            if sequence.get('night_labels'):
                for key in ('different_label_from_previous_night_on_days','reference_label_changes','same_label_after_gap_nights'):
                    sequence.pop(key,None)
                sequence['scope']='Reference only. Unknowns break continuity. Returns possible. Actual hotels and moves unconfirmed.'
        if _view_size(product) > capacity:
            if (snapshot['config'].get('delivery_choices') or {}).get('guided_delivery'):
                minimal = _commercial_boundary(item, minimal, capacity)
                # The oversize product often contains a long sales summary.
                # Never turn its duration into a substitute for the nightly record.
                if minimal and product.get('overnight_sequence'):
                    overnight = {**minimal, 'overnight_sequence':product['overnight_sequence']}
                    if _view_size(overnight) <= capacity:
                        minimal = overnight
            product = minimal or _service_view(product)
        size = _view_size(product)
        if size > capacity:
            omitted.append({'id': id, 'relationships': relationships, 'reason': 'service_boundary_exceeds_capacity', 'reload': reload})
            continue
        products.append(product)
        remaining -= size
    return {'release_digest': snapshot['digest'], 'as_of': business_date().isoformat(),
        'products': products, 'omitted': omitted,
        'scope': 'Read-only product records. qualifying_fact_ids refer to facts within the same product. Check not_loaded before drawing conclusions. Use reload for missing details. Days and endpoints describe the route, not ticket coverage, nights or operating season. Guest departure, joining, leaving and arriving home differ. Shown does not mean chosen. Use quote for fares. Party size alone cannot establish a supplement.'}


def delivery_progress(data):
    """Join visible receipts by product and release, never by similarity or intent."""
    release = data.get('active_release_id')
    if not release:
        return {}
    progress = {}
    for item in data.get('recorded_introductions', []):
        product = item.get('product_id')
        if not product or item.get('release_id') != release:
            continue
        row = progress.setdefault(product, {})
        if 'latest_intro' not in row:
            row['latest_intro'] = {k:item[k] for k in
                ('execution_state','next_item_index','total_items','complete','introduction_variant','shown_indices') if k in item}
        if item.get('complete') is True:
            row['full_intro_seen'] = True
    for item in data.get('recent_quote_displays', []):
        if item.get('release_id') == release and item.get('product_id') and item.get('presentation_id'):
            record=progress.setdefault(item['product_id'], {})
            # Cards with a missing tariff explain a gap. No paid figure was
            # shown. Preserve previously displayed prices separately.
            if item.get('has_price') is False or item.get('quote_kind')=='unpriced':
                record['unpriced_notice_seen'] = True
            else:
                record['quote_seen'] = True
    if not progress:
        return {}
    return {'shown_by_product':dict(list(progress.items())[:33]),
            'scope':'Visible history only. An older complete introduction and a later partial repeat can coexist. '
                    'Check new conditions before reusing a price. Missing receipts do not prove absence.'}


def consultation_options(focus, products, tools):
    """Show only scoped packages and receipts. Deciding to show one is a model action."""
    if 'present' not in tools or 'read_catalog' not in tools:
        return
    if focus.get('progress', {}).get('trigger') != 'guest_message':
        return
    shown = focus['current_guest'].get('delivery', {}).get('shown_by_product', {})
    choices = []
    for product in products:
        if product.get('kind') != 'route' or not product.get('available_introductions'):
            continue
        record = shown.get(product['id'], {})
        if record.get('full_intro_seen'):
            continue
        choices.append({'product_id':product['id'], 'relationships':product['relationships'],
                        'ordered_package_sizes':[p['item_count'] for p in product['available_introductions']],
                        'latest_execution':record.get('latest_intro')})
    if choices:
        focus['available_introductions'] = {
            'options':choices,
            'scope':'No complete receipt in this window. Inspection or pricing alone is not selection. '
                    'Check the guest request and introduction method before ending this turn. '
                    'present(kind=introduction, ids=[product_id]) shows the ordered material and allows a follow-up answer.'}
        # Link a newly supplied headcount to the complete guest message. A tool
        # lookup may have been initiated by the agent, not requested by the guest.
        latest=next(iter(focus.get('customer_statements_newest_first',[])),None)
        for claim in focus['current_guest'].get('guest_sources',[]):
            if (latest and claim.get('field')=='party_size' and claim.get('state')=='known'
                    and claim['guest_evidence']['event_id']==latest['event_id']):
                focus['available_introductions']['party_context']={
                    'read_whole_event':latest['event_id'],
                    'party_words':claim['guest_evidence']['words'],
                    'scope':'The headcount establishes neither a fare request nor a selection. '
                            'If the guest chose this tour and supplied a party size, show the introduction '
                            'once before a requested estimate. For price-only or comparison, answer that need.'}
                break


def separate_date_estimates(data):
    """A place absent from the cited words may be a translation or an old assumption.

    Flag its provenance only in the model view. Preserve the original key and
    interpretation for corrections, and leave the stored claim untouched.
    """
    for claim in data.get('trip', {}).get('dates', {}).values():
        value = claim.get('value')
        if not isinstance(value, dict) or not value.get('place'):
            continue
        words = [e['quote'] for e in claim.get('evidence', [])
                 if e.get('source_kind')=='customer_event' and e.get('source_id') and e.get('quote')]
        if not words or value['place'] in words[-1]:
            continue
        claim['place_evidence'] = {
            'verbatim_in_latest_quote':False, 'recorded_interpretation':value['place'],
            'scope':'Check the original guest event for a translation or context. An old place may no longer apply. '
                    'A return bound by itself establishes neither where to arrive nor when to leave. '
                    'For planning, give the local itinerary end separately and clarify any needed connection.'}
        if value.get('meaning')=='return' or value.get('relation')=='not_after':
            claim['value']={**value,'place':''}


def introduction_choice(name, arguments, result, context, tools, inspected=()):
    """Attach an available action, never turn a read or a quote into a selection."""
    focus=context.get('conversation_focus',{})
    if (name not in ('read_catalog','quote') or 'present' not in tools or 'read_catalog' not in tools
            or focus.get('progress',{}).get('trigger')!='guest_message' or context.get('advisor_collaboration')
            or context.get('human_control')
            or result.get('status') not in ('success','insufficient_data')):
        return {}
    options=[]
    shown=delivery_progress(context).get('shown_by_product',{})
    if name=='read_catalog':
        ids=[item['id'] for item in result.get('items',[]) if item.get('kind')=='route'
             and item.get('available_introductions')]
    else:
        pid=arguments.get('product_id')
        ids=[pid] if pid and pid in inspected else []
    for pid in ids:
        delivery=shown.get(pid,{})
        if not delivery.get('full_intro_seen'):
            options.append({'kind':'introduction','ids':[pid]})
    if not options:
        return {}
    return {'presentation_choice':{
        'present_if_selected':options,
        'scope':'A lookup or calculated fare is not a display. No complete introduction receipt in this window. '
                'For a newly selected tour, present the ordered pictures first, then answer remaining questions. '
                'A party size can accompany a selection. For one picture, use a listed picture option in its supported language. For price-only, comparison or a detail, just answer it.'}}


def days_from_consultation(dates):
    """Calculate from the replay clock. No guessing a missing year or travel leg."""
    from datetime import date
    today=business_date()
    facts=[]
    for claim in dates.values():
        value=claim.get('value')
        if claim.get('state') not in ('known','inferred') or not isinstance(value,dict):
            continue
        source=next((e for e in reversed(claim.get('evidence',[]))
                     if e.get('source_kind')=='customer_event' and e.get('source_id') and e.get('quote')),None)
        if not source:
            continue
        event=source['source_id']
        place=value.get('place')
        if place and place not in source['quote']:
            place=None
        for option in value.get('alternatives',[]):
            parts=[option.get(key) for key in ('year','month','day')]
            if any(type(p) is not int for p in parts):
                continue
            try:
                target=date(*parts)
            except ValueError:
                continue
            facts.append(dict(event_id=event,state=claim['state'],meaning=value.get('meaning'),
                relation=value.get('relation'),place=place,date=target.isoformat(),
                written_date=f'{target.year}年{target.month}月{target.day}日',
                days_from_today=(target-today).days))
    if not facts:
        return {}
    return {'today':today.isoformat(),'by_event':facts,
            'scope':'Elapsed calendar days. Compare a lead time only to its matching event. If even the latest possible date falls short, flag urgent verification. No approval or refusal can be inferred.'}


def changed_dates(before, current):
    """Signed shift of comparable calendar anchors, not travel feasibility.

    Topic labels alone are not a match. Do not compare two travel legs,
    different event kinds, windows or a day inferred by the assistant.
    """
    changes=[]
    for key, prior in before.items():
        now=current.get(key)
        if not now or prior==now:
            continue
        arms=[prior,now]
        values=[claim.get('value') or {} for claim in arms]
        if not all(claim.get('state')=='known' and isinstance(value,dict)
                   and len(value.get('alternatives',[]))==1 for claim,value in zip(arms,values)):
            continue
        if (not values[0].get('meaning') or values[0]['meaning']=='unspecified'
                or any(values[0].get(k)!=values[1].get(k) for k in ('meaning','place','relation'))):
            continue
        records=days_from_consultation({'before':prior,'current':now}).get('by_event',[])
        if len(records)!=2 or records[0]['event_id']==records[1]['event_id']:
            continue
        old, new=records
        shift=new['days_from_today']-old['days_from_today']
        if not shift:
            continue
        changes.append({
            'meaning':new['meaning'],'relation':new['relation'],
            'earlier_statement':old,'current_statement':new,
            'shift_days':shift,'calendar_lead_change':'less time' if shift < 0 else 'more time',
            'scope':'Stated calendar anchors only. A change to a train date does not move the flight. '
                    'Check the original guest event for other legs before assuming any connection.'})
    return changes


def party_scope(trip):
    """Attach only current, sourced components. A request for rooms is not a guest breakdown."""
    parts = {}
    for field in ('party_size', 'composition', 'travel_party'):
        claim = trip.get(field) or {}
        if claim.get('state') != 'known':
            continue
        sources = [row['source_id'] for row in claim.get('evidence', ())
                   if row.get('source_kind') == 'customer_event' and row.get('source_id') and row.get('quote')]
        if sources:
            parts[field] = {'value': claim.get('value'), 'sources': list(dict.fromkeys(sources))}
    if not parts.keys() & {'party_size', 'composition'}:
        return None
    composition = parts.get('composition', {}).get('value') or {}
    if not isinstance(composition, dict):
        return None
    count = parts.get('party_size', {}).get('value')
    return {'guest_claims': parts,
            **({'bounds':count, 'final_count':None} if isinstance(count, dict) else {}),
            'unknown': [key for key in ('adults', 'children') if composition.get(key) is None]
                       + ([] if 'travel_party' in parts else ['relationship']),
            'scope': 'A range or minimum is not a final count. Party size alone establishes neither ages, family ties, room occupancy nor a mandatory supplement.'}


def service_evidence(name, arguments, result, trip, focus):
    """Join trusted turn state to the point where the agent uses a result.

    Work from committed claims (including earlier writes in a tool batch).
    Never rewrite a tool outcome, determine intent or authorize an action.
    """
    if result.get('status') not in ('success','insufficient_data') and not (
            name=='check_timing' and result.get('status') in ('conflict','needs_customer_confirmation')):
        return {}
    progress = focus.get('progress', {})
    asked = progress.get('already_asked', {})
    evidence = {}
    if (name=='quote' or (name=='update_trip' and arguments.get('field') in ('party_size','composition'))):
        party = party_scope(trip)
        if party:
            evidence['party_scope'] = party
            if name=='quote' and 'children' not in party['unknown'] and party['guest_claims']['composition']['value']['children']:
                if arguments.get('query_scope')=='reference' or result.get('quote_kind')=='unpriced':
                    evidence['fare_scope'] = ('For a family total, stay with the recorded mix and explain what is missing. '
                                              'Another party’s price is only useful if the guest asks for a separate comparison.')
    if name=='update_trip':
        note=result.get('desk_request',{})
        if note.get('status') in ('pending','needs_review','claimed'):
            evidence['desk_note']={'status':note['status'],'checking_started':False,
                                   'scope':'Local note only. State what needs checking, not activity. No update or future contact is due from this note.'}
        elif arguments.get('field') in ('party_size','dates','travel_party','duration'):
            evidence['change_scope']='This saved one detail. Read the rest of the same guest message before deciding what helps. A group size is not a confirmed departure or room assignment.'
        field=arguments.get('field')
        if field=='concerns' and not arguments.get('feedback'):
            evidence['guest_reference']={
                'event':arguments.get('source_id'),'words':arguments.get('quote'),
                'authority':'The guest’s exact words establish only what they said. Your question '
                            'does not make their response a booking choice. If they mention a past '
                            'experience, treat it as a comparison point. Find out what to keep or change '
                            'before proposing the same service. Only sourced details can describe it.'}
        if field in ('party_size','travel_party','decision_participants','budget'):
            if (progress.get('trigger')=='guest_message' and progress.get('inbound_event')
                    and arguments.get('source_id')==progress['inbound_event']):
                previous=progress.get('advisor_side',{}).get('recent_replies') or [{}]
                previous_subjects=previous[0].get('questions',[])
                evidence['exchange']={
                    'current_message':arguments['source_id'],
                    'answered_topic':field if field in previous_subjects else None,
                    'asked_by_me_before':list(asked),
                    'next':'Read the rest of this reply. Answering my question alone can be brief. '
                           'If they also want time to decide, consider what they will need to compare '
                           'or share, using what we have already discussed. Respect their contact choice.'}
            evidence['confirmed_by_this_write']={
                'recorded_field':field,'message':arguments.get('source_id'),
                'scope':{
                    'party_size':'Headcount only. It supplies no booking, hotel brand, room assignment, departure '
                                 'status or likelihood. A short acknowledgment can be enough when the guest pauses.',
                    'travel_party':'Who travels. No new request to forward anything is implied.',
                    'decision_participants':'Who decides. Look for a practical way to make sharing easier. If they need time, leave space.',
                    'budget':'Amount only. Whether it includes fares is a separate question. Compare the known subtotal first.'
                }[field]}
    if progress.get('trigger')=='scheduled_review' and name in ('read_catalog','present','quote'):
        evidence['review_scope']='The timer found no new service result. Start with a useful new detail itself, with its conditions. No progress preamble. Wait if there is nothing new.'
    if name=='check_timing' and result.get('journey'):
        journey=result['journey']
        evidence['journey_scope']={
            'calendar_status':journey['status'],'unverified':journey.get('missing',[]),
            'transport_verified':False,
            'scope':'Only a calendar calculation. Give any shortfall or missing condition first. '
                    'No verified timetable, usable spare time or return connection.'}
    if name=='calculate_dates' and result.get('operation') in ('difference', 'transit_estimate', 'local_itinerary'):
        from beta.search_evidence import local_request
        if result.get('operation')=='transit_estimate':
            from beta.connection_review import suggested_connection
            check = suggested_connection(trip, result.get('assumed_departure'))
            if check and check not in progress.get('asked_connections',[]):
                evidence['arrival_to_check'] = check
        stay = local_request(trip)
        if stay:
            evidence['local_request'] = {
                **stay, 'calculation': result['operation'],
                'calendar_inclusive_only':result.get('inclusive_calendar_days'),
                'service_start_confirmed_by_calculation':False,
                'available_route_days_confirmed_by_calculation':None,
                'scope':'Use the guest words for their requested stay. A travel date can answer '
                        'when they arrive without changing this stay. Check a proposed longer trip separately.'}
    if name=='calculate_dates' and result.get('operation')=='local_itinerary':
        from beta.source_reply import local_start_sources, LOCAL_START_GAP
        anchors=list(local_start_sources(trip,result['start']))
        evidence['local_start_sources']=anchors
        if not anchors:
            evidence['presentation_gap']=LOCAL_START_GAP
            if 'local_request' in evidence:
                evidence['local_request'].pop('calendar_inclusive_only',None)
    if name in ('quote','calculate_dates','check_timing') or (name=='update_trip' and arguments.get('field')=='dates'):
        timing=days_from_consultation(trip.get('dates',{}))
        if timing:
            evidence['calendar_distances']=timing
        bounds = []
        for claim in trip.get('dates', {}).values():
            value = claim.get('value')
            if claim.get('state') not in ('known','inferred') or not isinstance(value,dict):
                continue
            source = next((e for e in reversed(claim.get('evidence',[]))
                           if e.get('source_kind')=='customer_event' and e.get('source_id') and e.get('quote')),None)
            if not source:
                continue
            words = source['quote']
            place = value.get('place')
            if value.get('meaning')!='return':
                if value.get('relation')=='not_after' and (not place or place not in words):
                    evidence['connection_evidence']=connection_evidence()
                    evidence.setdefault('unresolved_deadlines',[]).append({
                        'guest_event':source['source_id'],'guest_words':words if len(words)<=240 else None,
                        'endpoint_in_excerpt':None,'event_interpretation':'verify against the original words'})
                    evidence['open_connection']={
                        'missing':'Which event and place the deadline refers to',
                        'offer':'Use the neutral return_endpoint question alone if the guest is asking about getting back. The record may retain an earlier action or place.'}
                continue
            bounds.append({'guest_event':source['source_id'], 'guest_words':words if len(words)<=240 else None,
                           'state':claim['state'], 'relation':value.get('relation'),
                           'endpoint_in_excerpt':place if place and place in words else None})
        if bounds:
            evidence['return_constraints'] = bounds
            evidence['connection_evidence'] = connection_evidence()
            if any(not b['endpoint_in_excerpt'] for b in bounds):
                evidence['open_connection']={
                    'missing':'Where the guest needs to be by the return date',
                    'offer':'Confirm the local dates only. If the guest needs the round trip checked, ask '
                            'what place they must reach. The outbound duration gives no return timetable.'}
            evidence['scope'] = (
                'A return constraint does not establish a local departure date. Check guest words for the endpoint, '
                'including translations. With an open endpoint, give only local start and finish under the guest’s '
                'assumptions. No verified route back or spare days follow from a calendar interval or a fare window.')
    if name in ('quote','calculate_dates','present','read_catalog') and asked:
        evidence['recent_question_topics'] = list(asked)
        evidence['question_scope'] = (
            'Questions I already asked, not confirmed answers. Use the range already available. '
            'If the guest left one open, answer their latest point without another request for it.')
    return evidence


def connection_evidence():
    return {'verified_by_calendar':False,
            'unresolved_by_dates':['actual arrival at tour start','return connection','usable spare days'],
            'answer_scope':'A local finish needs a sourced local start and its own calculation. '
                           'A connection needs separate transport evidence for the actual endpoint. '
                           'This remains open even if there is a calendar gap.'}


def calendar_options(view, service, focus, enabled, *, connection_review=False):
    """Offer the agent a bounded, usable alternative to extrapolating from a day count."""
    if (not enabled or focus.get('progress',{}).get('trigger')!='guest_message'
            or not view.get('calendar_record_id')):
        return {}
    if view.get('status')!='success' and not (
            view.get('status')=='insufficient_data' and view.get('arithmetic_status')=='success'
            and view.get('operation')=='local_itinerary' and service.get('presentation_gap')):
        return {}
    if view.get('operation')=='transit_estimate':
        # Never suggest the local-service action with an outbound record. An
        # end date, return ticket and slack cannot be derived from this tool.
        plain={'kind':'reply','calendar_source_id':view['calendar_record_id']}
        result={'presentation':plain, 'confirmed_return':None, 'spare_days':None,
                'first_day_of_service':None, 'endpoint_unverified':bool(service.get('open_connection')),
                'scope':'Use this estimate for an arrival question. The journey does not establish '
                        'the first touring day, a return, or any available time. Choose the plain estimate '
                        'or one offered clarification. No related_advice, promises or follow_up. '
                        'Show a separate price card or photo section first if another question needs one.'}
        pair=service.get('arrival_to_check') if connection_review else None
        if pair:
            result['if_arrival_must_precede_departure']={
                **pair, 'presentation':dict(plain, asked_for=['dates']),
                'use':'First check whether this departure needs that earlier arrival. If so, '
                      'resolve their order before offering a return. earliest_only is the lower bound '
                      'of a window, never an exact arrival. For a change of '
                      'departure that conflicts with an earlier arrival plan, this one action explains '
                      'the conflict, asks if the earlier leg is changing and gives the conditional '
                      'estimate. For arrival at the destination use the estimate alone.'}
        if connection_review and service.get('open_connection') and 'return_endpoint' not in focus['progress'].get('already_asked',{}):
            result['if_asking_about_return']={
                'presentation':dict(plain, asked_for=['return_endpoint']),
                'use':'Gives the estimate and asks which place they need to reach. '
                      'If you already asked, leave it open and just give the outward estimate.'}
        return {'outbound_only':result}
    missing_start=bool(service.get('presentation_gap'))
    open_return=bool(service.get('open_connection'))
    if not (missing_start or open_return or view.get('operation')=='local_itinerary'):
        return {}
    asked=focus['progress'].get('already_asked',{})
    data={'scope':'A tentative date supplied to a calculator is not a confirmed connection. '
                  'Use a count only for a question about duration. For a changed departure or disputed arrival, address the disputed leg before comparing any return.'}
    if missing_start:
        if view.get('operation')=='local_itinerary':
            data['explain_missing_connections']={'kind':'reply','calendar_source_id':view['calendar_record_id'],
                                                 'timing_requirements_only':True}
            data['scope']='Use this action to explain why the trip cannot yet be checked without showing guessed dates. Optionally add one question in follow_up with its asked_for topic.'
        data['verified']='No customer-supported start for this calculation. No conclusion on time available.'
        data['next_step']='Use local_service for a guest-supplied start of touring only. For travel estimates explain the departure premise, keeping local dates open.'
    elif view.get('presentation_arguments'):
        data['conditional_calendar_reply']=view['presentation_arguments']
    if view.get('operation')=='local_itinerary' and not missing_start and view.get('presentation_arguments'):
        data['scope']='Local finish only. For a disputed estimate, answer the correction itself in consultation.'
        if open_return and 'return_endpoint' not in asked:
            data['ask_endpoint_instead']={**view['presentation_arguments'],'asked_for':['return_endpoint']}
        return data
    if missing_start and open_return and view.get('operation')=='local_itinerary':
        # A real existing action: no invented day one or inferred spare days
        # reach the chat. Do not add a second question the customer skipped.
        action = dict(data['explain_missing_connections'])
        if 'return_endpoint' not in asked:
            action['asked_for']=['return_endpoint']
        data['connection_check'] = {
            'local_start_confirmed':False, 'return_endpoint_confirmed':False,
            'fits':None, 'spare_days':None, 'presentation':action,
            'scope':'Both ends remain open. For feasibility, choose this reply with display_language. '
                    'For a potential connection conflict use the outward estimate and check which leg changes.'}
    if open_return and 'return_endpoint' not in asked:
        data['clarification']={'asked_for':['return_endpoint'],
            'examples':['您說最晚回，是指那天離開當地，還是要在那天前到家呢？',
                        'Is that the day you want to leave, or the day you need to be home?']}
    elif missing_start and 'transport' not in asked and 'dates' not in asked:
        data['clarification']={'asked_for':['transport'],
            'examples':['我先把交通時間跟當地行程分開看。您抵達當地的時間定了嗎？',
                        'Do you have an arrival time yet? That will tell us when the local tour can start.']}
    else:
        data['next_step_if_asked_before']='Keep the connection open without repeating the question.'
    return data


def guest_focus(data, config, mode):
    """Project active guest evidence next to the request, without assigning intent."""
    from beta.communication import invitation_block_reason
    trip=data.get('trip',{})
    evidence=[]
    claims=[(key,trip.get(key) or {}) for key in
            ('party_size','travel_party','current_priority','duration','decision_participants','accessibility','budget','origin')]
    # A correction may create a different event instead of replacing an
    # existing one. Preserve both meanings, newest first before truncation.
    dates=sorted(trip.get('dates',{}).items(),
                 key=lambda item:item[1].get('updated_event_revision') or 0,reverse=True)
    claims.extend(('dates.'+topic,c) for topic,c in dates)
    for key,claim in claims:
        quotes=[{'event_id':e['source_id'],'words':e['quote']} for e in claim.get('evidence',[])
                if e.get('source_kind')=='customer_event' and e.get('source_id') and e.get('quote')
                and len(e['quote'])<=240]
        if not quotes:
            continue
        row={'field':key,'state':claim['state'],'guest_evidence':quotes[-1]}
        if key == 'origin':
            row['scope'] = ('Check what the guest actually chose. An alternative departure can be compared '
                            'without changing their starting city or assuming their return destination.')
        if key == 'budget':
            row['scope'] = ('The amount and what it covers are separate. Compare known costs directly. '
                            'Only count flights or other extras inside the guest’s limit if they said so.')
        if claim['state']=='known' and key=='party_size':
            row['whole_party_or_range']=claim.get('value')
            if isinstance(claim.get('value'),dict):
                row['settled_headcount']=None
                row['for_reply_and_handoff']=(
                    'Still open. Preserve both bounds or the guest’s latest wording, including “at least”. '
                    'If the final count is irrelevant, say “your group”. Room sharing and any extra cost remain open.')
        if key.startswith('dates.') and claim['state'] in ('known','inferred'):
            value=claim.get('value')
            if isinstance(value,dict):
                # Topic is a mutable storage key. After a correction its name
                # may describe an earlier event, e.g. a departure vs a return.
                row['field']='dates'
                row['recorded_at_revision']=claim.get('updated_event_revision')
                row['event']=value.get('meaning')
                if claim.get('place_evidence'):
                    row['place_evidence']=claim['place_evidence']
                if value.get('relation')=='not_after' and (not value.get('place') or claim.get('place_evidence')):
                    row['open_deadline']={'stated':quotes[-1]['words'],'usable_spare_days':None,
                                          'next':'Quote the deadline as stated. Travel to the unknown endpoint may take the whole interval.'}
                if row['event']=='return' and (not value.get('place') or claim.get('place_evidence')):
                    row['unconfirmed']=['return endpoint','local departure day','arrival home']
                    row['for_reply_and_handoff']='Preserve the guest’s return wording. If feasibility depends on the endpoint, ask what they must reach by then.'
                row['place']=value.get('place','')
                row['relation']=value.get('relation')
                row['scope']='Recorded interpretation. Use the quoted action, place and uncertainty. A return deadline alone does not specify when the guest must leave the destination.'
                row['alternatives']=value.get('alternatives')
        evidence.append(row)
    reason=invitation_block_reason({'mode':mode,'communication':data.get('communication',{}),
        'verified_contact':data.get('contact_review',{}),'unreviewed_images':data.get('image_review_pending',False)},config)
    # Prefer the current turn, then preserve the existing date/party evidence.
    # Keep older secondary facts behind dates and party evidence.
    newest = next(iter(data.get('conversation_focus',{}).get('customer_statements_newest_first',[])), {})
    evidence.sort(key=lambda e:(e['guest_evidence']['event_id']!=newest.get('event_id'),
                                e['field'] in ('decision_participants','accessibility','budget','origin')))
    progress={'guest_sources':evidence[:11],
              'scope':'Keep the entire range. A product year or departure is not a guest date. Companions do not establish occupancy. Check more recent speech and superseding claims.'}
    frame = data.get('conversation_focus', {}).get('progress', {})
    if (frame.get('trigger') == 'guest_message' and frame.get('inbound_event')
            and newest.get('event_id') == frame['inbound_event']):
        # A complete latest quote is already present in conversation_focus. Link
        # its *parts* to current claims, preserving anything the model didn't log.
        fields = [{'field':row['field'], 'state':row['state']}
                  for row in evidence if row['guest_evidence']['event_id'] == newest['event_id']]
        advisor = frame.get('advisor_side', {})
        progress['exchange'] = {
            'read_whole_event':newest['event_id'],
            'previous_reply_position':advisor.get('last_reply_position'),
            'previous_question_topics':advisor.get('recent_replies',[{}])[0].get('questions',[]),
            'claims_from_this_event':fields,
            'scope': ('Read the full reply. Who travels, who decides and what help they want are separate. '
                      'A comparison question about another departure, date or party size leaves the trip open. '
                      'Answer it as an option. Only replace a trip fact when the guest changes it.')}
    if any(row.get('event')=='return' or row.get('open_deadline') for row in evidence):
        progress['connection_evidence']=connection_evidence()
    party = party_scope(trip)
    if party:
        progress['party_scope'] = party
    timing=days_from_consultation(trip.get('dates',{}))
    if timing:
        from beta.search_evidence import local_request
        progress['calendar_distances']=timing
        local = local_request(trip)
        if local:
            progress['local_stay'] = {**local,
                'scope':'Local stay requested separately from transit. Use the guest’s current words '
                        'to distinguish a question about arrival from an actual change of plan.'}
    questions=trip.get('pending_questions',[])
    delivery = delivery_progress(data)
    if delivery:
        progress['delivery'] = delivery
    if questions:
        progress['concerns_to_review']=[
            {k:q[k] for k in ('topic','source_id','quote','status','product_id','remaining') if q.get(k)}
            for q in questions[:3]]
        progress['concern_scope']='Compare the topic label against the quoted words. Labels are interpretations. A detail about a companion alone is not a concern. Answered means I replied, not guest agreement.'
    if data.get('unfinished_help'):
        # One utterance may promise more than one thing. A staff action
        # acknowledges a particular task, never every promise in that message.
        previous = frame.get('advisor_side', {}).get('last_reply_id')
        tasks = sorted(data['unfinished_help'],
                       key=lambda t: not (previous and t.get('source_id') == previous))
        progress['outstanding_promises']=[
            {'status':t.get('status','pending'),**{k:t[k] for k in ('task_id','purpose','topic','source_id') if k in t}}
            for t in tasks[:3]]
        progress['checks_started_task_ids']=[t['task_id'] for t in tasks
                                            if t.get('status')=='checking' and t.get('task_id')]
        if previous and 'exchange' in progress:
            latest = [t for t in tasks if t.get('source_id') == previous and t.get('task_id')]
            if latest:
                progress['exchange']['previous_reply_work'] = [
                    {'work_id': t['task_id'], 'receipt': t.get('status','pending'),
                     'checking_evidenced': t.get('status') == 'checking'} for t in latest]
        progress['promise_scope']=(
            'pending = note only, needs_review = request changed, claimed = assigned only. '
            'Only a matching task ID with checking has evidence of work in progress. '
            'For a status question use present kind=work_status with that task ID. '
            'Keep any promise in first person and use the actual receipt for its status.')
    if data.get('closed_help'):
        progress['closed_scope']='Desk closure only. No public terms or confirmation of guest delivery follow from closure.'
    if data.get('conversation_focus', {}).get('progress', {}).get('trigger') == 'scheduled_review':
        progress['review_evidence'] = {
            'new_guest_message':False,
            'room_allocation':'A party size is not a rooming list. Offer a fresh experience or a rest stop rather than assigning rooms and supplements during silence.',
            'external_verification_results_reported_by_timer':False,
            'outstanding_task_count':len(data.get('unfinished_help', [])),
            'scope':'No answer to a previous question can be inferred from silence. '
                    'A task note has no external progress evidence. Check for a different useful detail or wait.'}
        previous = data['conversation_focus']['progress'].get('work_shown')
        if previous and any(task.get('task_id') == previous['task_id'] and
                            task.get('status') == previous['stage'] for task in data.get('unfinished_help', [])):
            progress['review_evidence']['unchanged_work'] = {
                'last_stage_shown':previous['stage'], 'has_new_status':False,
                'scope':'The latest answer already gave this status. Wait unless an independent, concrete detail now helps. '
                        'Share that detail alone. An unanswered progress request is not evidence of supplier action.'}
        shown=data['conversation_focus']['progress'].get('recent_sourced_replies_newest_first',[])
        if any(item.get('calendar_shown') for item in shown):
            progress['review_evidence']['previous_calendar']={
                'new_connection_evidence':False,
                'scope':'The earlier conditional date calculation has already been shared. '
                        'An earlier departure, a later return requirement and a hypothetical arrival '
                        'are separate statements, not a verified itinerary or free days. '
                        'Consider one new route detail unrelated to available time, or wait.'}
    permission = data.pop('_invitation_permission', {})
    if reason:
        progress['contact']={'blocked':reason}
        if reason=='customer_declined_proactive_contact':
            progress['contact']['service']='Acknowledge a stop request briefly and end there. Answer fresh inbound questions here without restarting outreach.'
        elif reason=='customer_prefers_current_platform':
            progress['contact']['service']='Provide the requested help in this chat, including estimates and checks.'
    elif permission.get('blocked'):
        progress['contact']=permission
    elif any((data.get('communication',{}).get(key) or {}).get('state')=='known'
             and data['communication'][key].get('value')==choice
             for key,choice in [('channel_preference','alternate_channel'),('external_consent','allowed')]):
        progress['contact']={'continuation':'Follow the latest guest choice. Check consent separately from channel. '
                             'If the guest is fetching contact details, acknowledge and give them time. '
                             'If they chose the channel, ask only for the missing contact detail. Channel choice alone schedules no external delivery.'}
    elif data.get('recorded_contact_invitations'):
        progress['contact']={'invitation_on_record':True}
        receipt=data['recorded_contact_invitations'][0]
        if receipt.get('source_revision') is not None:
            progress['contact'].update(
                last_offer_revision=receipt['source_revision'],
                scope='I already asked. Continue here, including in plain replies. Acknowledgement alone leaves the offer open. If the guest takes it up, help with their chosen channel.')
    elif 'present' in config['tools']:
        progress['contact']={'first_invitation':'No invitation receipt on file. Check the exchange for earlier offers. Permission alone does not make an invitation useful.'}
    return progress


def public_service_limits(products):
    """Keep short, qualified service boundaries close to the decision.

    Use the same permitted projection as the model. Never isolate the value
    of a qualified record or shorten a condition to make it fit.
    """
    result = []
    for product in products:
        if product['kind'] != 'route':
            continue
        limits = [f for f in product.get('facts', []) if f['key']=='service_scope']
        if not limits:
            continue
        item = {'product_id':product['id'], 'fact_ids':[f['id'] for f in limits]}
        values = [f['value'] for f in limits]
        simple = all(isinstance(v, str) or (isinstance(v, dict) and v and all(
            isinstance(text, str) for text in v.values())) for v in values)
        if (simple and all(not f.get('qualifying_fact_ids')
                and not f.get('qualifying_facts') and not f.get('valid_from') and not f.get('valid_until')
                for f in limits) and sum(len(v) if isinstance(v, str) else len(json.dumps(v,ensure_ascii=False))
                                         for v in values) <= 420):
            item['conditions'] = values
        else:
            item['see_full_conditions'] = 'Read these facts and their qualifiers in current_product_evidence.'
        result.append(item)
    return result


def service_continuity(focus, products, snapshot, mode, data):
    """Summarize what could be offered next without classifying an utterance.

    Use only committed, same-release receipts. Omit uninspected routes and
    previously suggested alternatives; a display never proves agreement.
    """
    guest = focus['current_guest']
    records = guest.get('delivery', {}).get('shown_by_product', {})
    routes = [p for p in products if p['kind']=='route' and p['id'] in records
              and set(p.get('relationships',[])) - {'recorded_recommendation','previous_price_lookup_only_not_selected'}]
    if not routes:
        return
    trigger = focus.get('progress', {}).get('trigger')
    active = data.get('active_release_id')
    introductions = data.get('recorded_introductions', [])
    summaries = []
    for route in routes:
        rid = route['id']
        receipt = records[rid]
        summary = {'product_id': rid, 'intro_seen': bool(receipt.get('full_intro_seen')),
                   'quote_card_seen': bool(receipt.get('quote_seen'))}
        # Do not mistake planned or interrupted steps for completed displays.
        sent = set()
        for package in snapshot['catalog'].get('introductions', []):
            if (package['product_id']!=rid or package['status']!='approved' or
                    package.get('service_modes') and mode not in package['service_modes']):
                continue
            if any(r.get('complete') is True and r.get('product_id')==rid and r.get('release_id')==active
                   and r.get('package_id')==package['id'] and r.get('package_version')==package['version']
                   and r.get('execution_state') == 'recorded_for_rehearsal'
                   and r.get('next_item_index') == r.get('total_items') == len(package['items'])
                   for r in introductions):
                sent.update(i['reference_id'] for i in package['items'] if i['kind']=='fact')
                # Counts describe a completed sequence, never an existing PDF or an external send.
                summary.setdefault('completed_packages', []).append({
                    'package_id': package['id'],
                    'pictures': sum(i['kind'] == 'material' for i in package['items']),
                    'text_parts': sum(i['kind'] == 'fact' for i in package['items'])})
        for topic in data.get('recent_visible_topics', []):
            if topic.get('product')==rid:
                sent.update(topic.get('media',[]))
        if sent:
            summary['previously_presented_refs'] = sorted(sent)
        summaries.append(summary)
    guest['consultation_progress']={'receipts':summaries,
        'use':('If they need help deciding, give one verifiable detail based on their own words. Look at additional_pictures. Avoid inferring benefits from a schedule or repeating earlier questions. Otherwise wait.'
               if trigger=='scheduled_review' else
               'These are materials already shown here, not a guest choice. If the guest is deciding with others, consider what they would otherwise have to sort out themselves.')}
    guest['consultation_progress']['price_scope'] = (
        'Only cards are counted. Check earlier chat for figures already discussed. Recheck their applicability before quoting.')


def scheduled_product_scope(data, prepared):
    '''A current, single displayed route can focus background research only.'''
    if (data.get('conversation_focus', {}).get('progress', {}).get('trigger') != 'scheduled_review'
            or data.get('advisor_collaboration') or data.get('human_control') or prepared['omitted']):
        return
    shown = data.get('last_single_product_display', {})
    routes = [p for p in prepared['products'] if p['kind'] == 'route']
    if (not shown.get('release_id') or shown['release_id'] != data.get('active_release_id')
            or len(routes) != 1 or routes[0]['id'] != shown.get('product_id')
            or len(routes[0].get('destination_ids', [])) != 1):
        return
    product = routes[0]
    scope = {'product_id': product['id'], 'destination_id': product['destination_ids'][0],
             'meaning': 'Previously shown, not necessarily chosen. Use only applicable evidence for new value or wait.'}
    sequence = product.get('overnight_sequence', {})
    if sequence.get('consecutive_reference_stays'):
        scope['stay_scope']={'status':'reference_only','unknown':['actual hotel','same room','luggage moves'],
                             'meaning':'Only the location labels repeat. If useful, show stay_pattern using a sourced reply.'}
    elif sequence.get('status') == 'insufficient_data':
        scope['stay_scope'] = {'status': 'unverified', 'unknown': ['same hotel', 'number of hotel changes']}
        scope['stay_scope']['meaning'] = 'The gap itself is not new information. Check prior answers before deciding whether to follow up.'
    return scope


def _previous_candidates(result):
    """Rejoin the two parts of one discovery page without reviving sales text."""
    page = list(result.get('matches', []))
    # The index is created in search order. Its positions refer to the original
    # page, so putting back one entry restores the offset for the next.
    for item in result.get('route_index', {}).get('entries', []):
        page.insert(item.get('position', len(page)), {
            'entity': {**item, 'kind': 'route'}, 'destination_ids': item.get('destination_ids')})
    pointers = {}
    for match in page:
        entity = match.get('entity') or {}
        key = entity.get('id')
        if not key or key in pointers:
            continue
        pointer = {'id': key, 'kind': entity.get('kind')}
        if entity.get('kind') != 'knowledge' and entity.get('names'):
            pointer['names'] = entity['names']
        if match.get('destination_ids'):
            pointer['destination_ids'] = match['destination_ids']
        pointers[key] = pointer
    return list(pointers.values())


def prepare_advisor_context(snapshot, mode, context):
    """Pure hook also used by isolated controlled experiments."""
    data = deepcopy(context)
    data.pop('_displayed_media', None)  # only for filtering suggestions in advisor_context
    # Current tool messages remain in the running conversation. Prior calendars
    # refer to a past turn and cannot be reused as current display receipts.
    retrieved=data.get('retrieved_evidence',{})
    if retrieved.get('release_digest')==snapshot['digest'] and 'sources' in retrieved:
        for old in retrieved['sources']:
            if old.get('source_call_id') and old.get('tool') in ('calculate_dates','check_timing'):
                old.pop('result',None)
                old.pop('arguments',None)
                old['scope']='Past calculation only. Recalculate from the current guest constraints if needed.'
    separate_date_estimates(data)
    # Preserve the exact promise in the transcript and desk. Don't repeat
    # future-tense promises as if they were current execution evidence.
    for item in data.get('unfinished_help',[]):
        item.pop('excerpt',None)
        if item.get('status')=='pending':
            item['verified_progress']='Promise recorded only. No work receipt. Acknowledge pauses briefly; mention this again only to answer a status question.'
    # Rebuild from current claims on each pass, including after a correction.
    # The same calendar date may refer to multiple different events.
    dated = {topic: {k: claim[k] for k in ('state', 'value') if k in claim}
             for topic, claim in data.get('trip', {}).get('dates', {}).items()
             if claim.get('state') in ('known', 'inferred') and claim.get('value')}
    if data.get('trip', {}).get('dates') or data.get('trip', {}).get('duration'):
        data['timing_scope'] = {
            'events': dated,
            'claim_sources': timing_sources(data['trip']),
            'use': 'Use current event meaning and original words. Topic names are update keys which may predate corrections. No duration record means no saved trip length. A date window applies to one event. Check the same event with check_timing. Calendar math cannot verify transfers, onward departure or arrival home.'}
        if snapshot.get('config', {}).get('connection_review'):
            from beta.connection_review import connection_questions
            pending = connection_questions(data['trip'])
            if pending:
                data['timing_scope']['connection_review'] = {
                    'pairs': pending,
                    'scope': 'If these are connecting legs in that order, they cannot both hold. '
                             'A previous question does not resolve the order. Keep alternatives separate. '
                             'For a recap, omit unsettled legs or explain the open point once. '
                             'A source excerpt may include other, replaced dates. Only use it for the listed event.'}
    # An invitation receipt proves an action, not the factual claims in the
    # surrounding free-form reply. Keep that reply in conversation history and
    # read_history; do not duplicate it in the system-level state projection.
    for receipt in data.get('recorded_contact_invitations', []):
        receipt.pop('content', None)
        receipt.pop('content_omitted', None)
        receipt['content_location'] = 'Original assistant message in conversation history; use read_history when outside the visible window.'
    if data.get('conversation_focus'):
        data['conversation_focus']['current_guest']=guest_focus(data,snapshot['config'],mode)
    if data.get('trip', {}).get('concerns'):
        from beta.presentation_context import concern_evidence
        trip = data['trip']
        trip['concerns'] = {key: concern_evidence(claim) for key, claim in trip['concerns'].items()}
    discussion = data.pop('last_text_discussion', {})
    prepared = advisor_context(snapshot, mode, context)
    delivery = snapshot['config'].get('delivery_choices') or {}
    if delivery.get('advisor_decision'):
        # Keep the whole released condition with any shorter service summary.
        # No number is parsed from prose, and a party count remains separate.
        for product in prepared['products']:
            if product['kind'] != 'route':
                continue
            terms = [f['id'] for f in product.get('facts', []) if f['key'] == 'group_terms']
            if not terms and 'group_terms' not in product.get('available_dimensions', []):
                continue
            product['group_evidence'] = {
                'condition_ids': terms,
                'live_departure': {'confirmed': None, 'places_remaining': None, 'likelihood': None},
                'scope': 'Sign-up, group minimum and maximum are separate terms. Neither a stated headcount '
                         'nor a capacity limit predicts a particular departure. Use the full conditions only '
                         'for a relevant question.' if terms else
                         'Incomplete group summary. Read group_terms for this product before using a threshold.'}
    if data.get('conversation_focus'):
        consultation_options(data['conversation_focus'], prepared['products'], snapshot['config']['tools'])
        service_continuity(data['conversation_focus'], prepared['products'], snapshot, mode, data)
        limits = public_service_limits(prepared['products'])
        if limits:
            data['conversation_focus']['product_limits_for_reply'] = limits
    discussed = [p['id'] for p in prepared['products'] if 'discussed_in_text_not_selected' in p['relationships']]
    if discussed and data.get('conversation_focus'):
        data['conversation_focus']['previous_route_discussion'] = {
            'ids': discussed, 'message_id': discussion['message_id'],
            'scope': 'For a follow-up price or service question, use the variant in this message. '
                     'A similarly named product can be compared separately with its own terms. '
                     'If several routes are possible, clarify the variant. Discussion is not selection.'}
    if data.get('conversation_focus') and len(prepared['products']) > 1:
        routes = {p['id']: p for p in prepared['products'] if p['kind'] == 'route'}
        offer = _quoted_comparison(context, product_references(snapshot, context))
        if offer in routes and any(k != offer and 'inspected_this_turn' in v['relationships']
                                   for k, v in routes.items()):
            # Bind each route by ID and public name. Nothing from the lookup
            # changes the customer record or confirms an alternative.
            prior = data['conversation_focus'].setdefault(
                'previous_route_discussion', {'ids': [offer], 'source': 'quote_display'})
            prior['displayed_quote_product'] = {'id': offer, 'names': routes[offer]['names']}
            prior['separately_inspected'] = [
                {'id': k, 'names': p['names']} for k, p in routes.items()
                if k != offer and 'inspected_this_turn' in p['relationships']]
            prior['scope'] = (
                'The guest saw a quote for the displayed product. Each other itinerary, stay, fare and inclusion '
                'belongs to its own ID. Name alternatives separately when useful. A lookup alone does not '
                'change the prior offer or establish a selection.')
    if prepared['products'] or prepared['omitted']:
        data['current_product_evidence'] = prepared
    trigger = data.get('conversation_focus', {}).get('progress', {}).get('trigger')
    if (retrieved.get('release_digest')==snapshot['digest'] and trigger
            and (prepared['products'] or trigger=='scheduled_review'
                 or data.get('trip',{}).get('destination',{}).get('state')=='known')):
        # Older discovery results only nominate records for inspection. Cached
        # answers may belong to a different service, region or party. Fresh
        # tool responses are already in this turn's messages.
        for old in retrieved.get('sources', []):
            if not old.get('source_call_id') or old.get('requested_now'):
                continue
            tool = old.get('tool')
            if tool=='search_catalog' and (pointers := _previous_candidates(old.get('result', {}))):
                old['result'] = {'previous_candidates':pointers,
                                 'scope':'Previous lookup only. Inspect the relevant ID to use it.'}
            elif tool in ('read_catalog','quote','compare_options'):
                old.pop('result',None)
                if tool=='quote':
                    old['arguments']={k:v for k,v in old.get('arguments',{}).items() if k=='product_id'}
                old['scope']='Earlier lookup only. Read current terms for this product and party if needed.'
    if data.get('conversation_focus', {}).get('progress', {}).get('trigger') == 'scheduled_review':
        party = data.get('trip', {}).get('party_size') or {}
        for product in prepared['products']:
            focus_party_options(product, party)
        evidence = data.get('retrieved_evidence', {})
        if evidence.get('release_digest') == snapshot['digest']:
            for entry in evidence.get('sources', []):
                result = entry.get('result') or {}
                if entry.get('tool') == 'read_catalog':
                    for product in result.get('items', []):
                        focus_party_options(product, party)
                if entry.get('tool') not in ('search_catalog', 'present', 'compare_options'):
                    continue
                for match in result.get('matches', []):
                    entity = match.get('entity') or {}
                    focus_party_options(entity, party)
                    focus_dimensions(entity.get('id'), match.get('planning_conditions'), party)
                for card in result.get('cards', []):
                    focus_dimensions(card.get('id'), card.get('details'), party)
    scope = scheduled_product_scope(data, prepared)
    if scope:
        data['conversation_focus']['scheduled_product_scope'] = scope
        evidence = data.get('retrieved_evidence', {})
        if evidence.get('release_digest') == snapshot['digest']:
            for entry in evidence.get('sources', []):
                if entry.get('tool') == 'search_catalog' and 'result' in entry:
                    entry['result'] = followup_search_view(entry['result'], entry.get('arguments', {}), scope)
    from beta.advisor_dialogue import focus_consultation
    focus_consultation(data)
    return data


def candidate_boundaries(snapshot, mode, context, history):
    """Recover lookup hints for unindexed conversations without asserting a selection."""
    if not {'read_catalog','search_catalog'}.issubset(snapshot['config']['tools']):
        return {}
    if ((context.get('last_text_discussion',{}).get('release_id')
            and context['last_text_discussion']['release_id']==context.get('active_release_id'))
            or context.get('last_single_product_display') or
            context.get('trip',{}).get('selected_route',{}).get('state')=='known'):
        return {}
    # Search only guest originals in the active window. Seller statements cannot
    # nominate a product. A lexical match authorizes no action or service promise.
    guests=[m for m in history[-40:] if m.payload.get('role')=='user']
    query=' '.join(m.payload['content'][:400] for m in guests[-12:]).strip()
    if not query:
        return {}
    from beta.catalog_service import terms
    words={w for w in terms(query) if len(w)>1 and not w.isnumeric()}
    if not words:
        return {}
    found=read_call(snapshot,'search_catalog',{'query':query,'kinds':['route'],'limit':3},mode=mode)
    limits=[]
    for row in found.get('matches',[]):
        entity=row['entity']
        if not words.intersection(terms(' '.join(entity['names'].values()))):
            continue
        lookup={'ids':[entity['id']],'detail_level':'complete'}
        data=read_call(snapshot,'read_catalog',lookup,mode=mode)
        if data.get('status')!='success' or not data.get('items'):
            continue
        item=data['items'][0]
        project_age_bounds(item)
        facts=[f for f in item.get('facts',[]) if f['key'] in (
            'reference_scope','group_terms','age','traveler_eligibility','service_scope')]
        if not facts:
            continue
        entry=compact_evidence({'id':entity['id'],'names':entity['names'],'limits':facts})
        if len(json.dumps(entry,ensure_ascii=False))>6800:
            entry={'id':entity['id'],'reload':lookup}
        limits.append(entry)
        if len(limits)==2:
            break
    if not limits:
        return {}
    return {'candidates':limits,'release_digest':snapshot['digest'],'as_of':business_date().isoformat(),
            'scope':'Unconfirmed title matches to guest speech only. Do not transfer promises from the old conversation. '
                    'A detail missing from the source is unverified; group size alone never confirms a departure. '
                    'Check the exact product before offering a benefit. If the guest has not said what concerns them, first listen.'}


def progress(history, timed):
    """Receipt metadata only. Never promote prior seller language to factual context."""
    shown = []
    unindexed = 0
    questions = {}
    later_guest_turns = 0
    positions = {}
    asked_connections = []
    for position, message in reversed(list(enumerate(history[-40:], 1))):
        p = message.payload
        if p.get('role') == 'user':
            later_guest_turns+=1
        if p.get('role') != 'assistant':
            continue
        for subject in dict.fromkeys(p.get('asked_for',[])):
            positions.setdefault(subject,position)
            entry=questions.setdefault(subject,{'latest_message':message.id,
                'later_guest_messages':later_guest_turns,'times_in_recent_history':0})
            entry['times_in_recent_history']+=1
        receipt = p.get('source_receipt') or {}
        if receipt.get('calendar_question')=='dates' and receipt.get('chronology_check'):
            asked_connections.append(receipt['chronology_check'])
        if receipt and len(shown)<3:
            shown.append({'product_id':receipt.get('product_id'),
                          'fields':list(receipt.get('fields',{})),
                          'quote_shown':bool(receipt.get('presentation_id')),
                          'extra_question_appended':receipt.get('extra_question_appended'),
                          'calendar_shown':bool(receipt.get('calendar_source_id') or receipt.get('local_span')) and not receipt.get('timing_requirements_only')})
        elif not receipt and p.get('action')!='contact_invitation':
            unindexed += 1
    result = {'trigger':'scheduled_review' if timed else 'guest_message',
              'recent_sourced_replies_newest_first':shown,
              'other_seller_messages_without_receipts':unindexed}
    if asked_connections:
        result['asked_connections']=asked_connections
    if timed and history:
        last = history[-1].payload
        receipt = last.get('work_receipt') or {}
        if (last.get('role')=='assistant' and last.get('action')=='work_status'
                and receipt.get('task_id') and receipt.get('stage')):
            result['work_shown'] = {'task_id':receipt['task_id'], 'stage':receipt['stage']}
    if questions:
        result['already_asked']=questions
        result['question_positions_in_visible_history']=positions
        result['asked_without_any_subsequent_guest_message']=[
            key for key, q in questions.items() if q['later_guest_messages']==0]
        # Give the model a verifiable link between a question and the guest's
        # subsequent words. Do not label a later message as an answer.
        recent = history[-40:]
        result['subsequent_guest_positions_by_question']={
            key:[i for i,m in enumerate(recent[position:],position+1) if m.payload.get('role')=='user']
            for key,position in positions.items()}
        result['question_scope']=(
            'Positions count from 1 in the visible message window. A later guest message might address another topic. '
            'Only the actual guest words establish a condition, never my question or a short acknowledgment of another detail. '
            'If the guest skipped a question or left it undecided, work with what is known and give a useful detail instead of asking again. '
            'Missing labels do not prove a topic is new.')
    if unindexed:
        result['conversation_scope'] = (
            'Check prior seller speech for what was already asked or offered, including invitations without receipts. '
            'Treat seller claims as unverified. For a service promise use the specific product record, not a general FAQ.')
    return result


def conversation_focus(history, *, max_chars=10000, timed=False):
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
    current=progress(history,timed)
    if statements and not timed and history[-1].payload.get('role')=='user' and statements[0]['event_id']==history[-1].id:
        current['inbound_event']=statements[0]['event_id']
        from datetime import datetime
        # One decision can follow several consecutive bubbles. Retain only
        # references to whole visible statements from this unanswered group.
        pending=[]
        for message in reversed(history):
            if message.payload.get('role')!='user':
                break
            pending.append(message.id)
        # Measure a return from the start of this unanswered group. A
        # second bubble seconds later cannot erase days away. Only reference
        # delivered questions from the immediately preceding exchange.
        if len(history)>len(pending):
            previous_guest=next((m for m in reversed(history[:-len(pending)])
                                 if m.payload.get('role')=='user'),None)
            if previous_guest:
                try:
                    first=datetime.fromisoformat(history[-len(pending)].payload.get('occurred_at'))
                    prior=datetime.fromisoformat(previous_guest.payload.get('occurred_at'))
                    if first.tzinfo and prior.tzinfo and first>prior:
                        current['guest_interval_hours']=int((first-prior).total_seconds()//3600)
                except (TypeError,ValueError):
                    pass  # Missing clocks cannot establish a return.
        if len(pending)>1:
            current['inbound_group']=[s['event_id'] for s in statements if s['event_id'] in pending]
            current['first_group']=len(pending)==len(history)
        # Point back into the visible transcript. Never duplicate seller text
        # (including stale claims or invitations) in the model's system context.
        recent=history[-40:]
        previous=next((i for i in range(len(recent),0,-1) if recent[i-1].payload.get('role')=='assistant'),None)
        if previous:
            current['advisor_side']={
                'last_reply_id':recent[previous-1].id,
                'last_reply_position':previous,
                'my_question_topics':list(current.get('already_asked',{})),
                'end_exchange_option':{'tool':'wait','close_after_reply_id':recent[previous-1].id,
                    'acknowledgement':'Optional {language, text} social reply. Use the guest’s own language. A second goodbye can be silent. Answer new questions first.'},
                'recent_replies':[dict(position=i,action=m.payload.get('action','text'),
                    questions=m.payload.get('asked_for',[])) for i,m in reversed(list(enumerate(recent,1)))
                    if m.payload.get('role')=='assistant'][:4],
                'scope':'See my previous reply in the visible history (1-based). My questions are not guest needs or homework. '
                        'Do not reintroduce my earlier topics just because I left them open. If we already '
                        'wrapped up, a redundant goodbye can use wait with close_after_reply_id=last_reply_id. Keep any actual question or request for help first.'}
        # Link, never reinterpret, the guest's next move after an actual question.
        recent={key:q['times_in_recent_history'] for key,q in current.get('already_asked',{}).items()
                if q['later_guest_messages']==len(pending)}
        if recent:
            current['last_exchange']={
                'asked_before_this_guest_message':recent,'guest_event':statements[0]['event_id'],
                'scope':'Counts of my questions. Follow this guest message. If the guest moved to another '
                        'topic, resolve it and finish there. A related need can stay open for later.'}
    return {'progress':current,
        'customer_statements_newest_first':statements,
        'omitted_customer_event_ids':omitted,
        'older_customer_count':older_count,
        'meaning':'Original customer speech, not an extracted intent. Use the newest guest request with earlier guest facts. For a scheduled review there is no new request: consider only new value or wait. An assistant interpretation in the dialogue does not establish the guest dates, budget or consent. Read earlier originals if needed; this focus neither changes saved needs nor confirms a product.'}
