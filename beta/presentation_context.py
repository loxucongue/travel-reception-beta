"""Model-facing display receipts; full rendered data stays in execution records.

Presentation changes what the guest sees, not product knowledge. A following
model call needs the committed display scope/progress; read tools remain the
source for factual reasoning. This projection never changes or edits a reply.
"""
from copy import deepcopy
from typing import get_args

from beta.catalog import FinancialTerm


_TERM_KINDS = get_args(FinancialTerm.model_fields['kind'].annotation)


_RATE_CALENDAR_SCOPE = (
    'Dates match this rate only. Departure, seats and booking or permit deadlines are unverified. '
    'A closer date needs a new check. For a price concern, mention timing only when it affects the choice.')


def rate_calendar(rate):
    """A tariff match never verifies inventory or sets a booking deadline."""
    data = {}
    if dates := rate.get('eligible_departure_dates'):
        data['dates_matching_rate_only'] = list(dates)
    notice = (rate.get('eligibility') or {}).get('minimum_notice_days')
    if notice is not None:
        data['minimum_notice_days_for_this_rate_only'] = notice
    return data


def adult_fare_comparison(quoted):
    """Same public comparison in the lookup, visible receipt and later discussion."""
    from decimal import Decimal
    comparison = quoted.get('party_comparison') or {}
    if (comparison.get('status') not in ('success','partial') or not comparison.get('rows')
            or (quoted.get('party_context') or {}).get('query_scope')=='reference'):
        return
    data = {k:deepcopy(comparison[k]) for k in (
        'status', 'as_of', 'group_type', 'currency', 'departure',
        'valid_from', 'valid_until', 'baseline_adults', 'unpriced_sizes') if k in comparison}
    data['rows'] = [{k:r[k] for k in ('adults','amount','difference_per_adult')}
                    for r in comparison['rows']]
    data['same_unit_fare_for_priced_examples'] = all(Decimal(r['difference_per_adult']) == 0 for r in data['rows'])
    guide = quoted.get('fare_guide_language') or {}
    if guide.get('evidence'):
        data['guide_language'] = guide['value']
    data.update(rate_calendar(comparison), date_scope=_RATE_CALENDAR_SCOPE)
    data['cost_decision'] = (
        ('Same adult rate for these headcounts. More people here do not lower it. '
         if data['same_unit_fare_for_priced_examples'] else
         'Use the signed per-person change against baseline_adults. Adjustments are included. ')
        + 'When cost matters, check whether the budget is each or total and what it covers. '
          'Show the known gap on that basis or offer a cost breakdown for companions. '
          'Unpriced travel and room choices have no proven savings.')
    return data


def displayed_fare_scope(quotation):
    """Index displayed conditions, without another prose rendition of prices.

    Coverage is a statement about the bill. A guest arranging a service themselves,
    or the operator booking it, requires separate evidence. Never widen a date band.
    """
    bands = []
    for key in ('offers','references','conditional_offers','conditional_references'):
        for rate in quotation.get(key, ()):
            segment = {k:rate[k] for k in ('group_type','party_min','party_max',
                       'valid_from','valid_until','departure','unit','currency') if rate.get(k) is not None}
            segment.update(rate_calendar(rate))
            if segment and segment not in bands:
                bands.append(segment)
    covered = [k for k,group in quotation.get('fare_coverage', {}).items()
               if k in ('included','excluded') and group.get('state') == 'documented'
               and any(f.get('status') == 'approved' and f.get('audience') == 'customer'
                       and isinstance(f.get('value'), str) for f in group.get('facts', ()))]
    if bands or covered:
        comparison=quotation.get('party_comparison',{})
        counts=[row['adults'] for row in comparison.get('rows',[])]
        summary=adult_fare_comparison(quotation)
        return {'on_card':covered,'separate_bands':bands,
                **({'shown_adult_comparison':summary} if summary else {'date_scope':_RATE_CALENDAR_SCOPE}),
                **({'adult_comparison_only':counts, 'missing_comparison_sizes':comparison.get('unpriced_sizes',[])}
                   if counts else {}),
                'other_services_confirmed_by_price':[],
                'scope':'Keep each displayed range intact. The card handles the figures. '
                        'For a coverage question say what the price covers. Who arranges it, '
                        'whether optional and who books it are separate questions.'}


def add_charge_coverage(view, presentation_enabled=True):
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
        product=view.get('product_id') or view.get('id')
        if presentation_enabled and product and 'room_supplement' in missing:
            view['charge_coverage']['unconfirmed_room_reply'] = {
                'kind':'reply','ids':[product],'reply_fields':['room_supplement']}
            view['charge_coverage']['allocation_scope'] = 'Occupancy, fees and waivers remain open. A possible bedding arrangement cannot settle the charge.'
        if presentation_enabled and product and 'tip' in missing:
            view['charge_coverage']['unconfirmed_tip_reply']={
                'kind':'reply','ids':[product],'reply_fields':['tip']}
            view['charge_coverage']['use']='For this charge alone the tool explains what needs checking. The guest cannot establish how a supplier collects a fee. Leave follow_up empty for unresolved fees.'
        if supplements:
            view['charge_coverage']['room_supplement'] = {
                'term_ids': supplements,
                'verify_against': 'Actual room occupancy and each term’s conditions',
                'not_established_by_party_size': ['number of single rooms', 'amount due', 'room availability']}


def focus_party_options(product, party):
    """Limit unsolicited suggestions to a single evidenced band. Full reads stay intact."""
    headcount = party.get('value')
    confirmed = (party.get('state') == 'known' and type(headcount) is int and headcount > 0
                 and any(e.get('source_kind')=='customer_event' and e.get('source_id') and e.get('quote')
                         for e in party.get('evidence', [])))
    for fact in product.get('facts', []):
        value = fact.get('value')
        if not isinstance(value, dict) or value.get('applies_by') != 'party_size' or not product.get('id') or not fact.get('key'):
            continue
        rows = value.get('options')
        if not isinstance(rows, list):
            continue
        matches = [row for row in rows if confirmed and isinstance(row, dict)
                   and type(row.get('min_guests')) is int and type(row.get('max_guests')) is int
                   and row['min_guests'] <= headcount <= row['max_guests']]
        # Omit the whole table if two bands overlap. Never narrow a guest's range.
        value['options'] = matches if len(matches)==1 else []
        value['projection'] = {
            'purpose': 'Scheduled follow-up only. An empty list gives no applicable suggestion.',
            'guest_count': headcount if confirmed else None,
            'reload': {'tool':'read_catalog','arguments':{'ids':[product['id']], 'dimensions':[fact['key']]}}}


def focus_dimensions(product_id, dimensions, party):
    # Search results and cards store the same fact under a dimension key.
    for key, block in (dimensions or {}).items():
        rows = block.get('items') if isinstance(block, dict) else block
        if isinstance(rows, list):
            focus_party_options({'id':product_id, 'facts':[
                {**row, 'key':key} for row in rows if isinstance(row,dict)]}, party)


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


def fare_path(snapshot, mode, product_id):
    """Capability only. The quote tool alone checks live applicability and amounts."""
    if not snapshot or not product_id or 'quote' not in snapshot.get('config',{}).get('tools',[]):
        return None
    from beta.scoped_rules import permission_denied
    if permission_denied(snapshot,'quote',[product_id],mode):
        return None
    route=next((e for e in snapshot['catalog']['entities'] if e['id']==product_id
                and e.get('kind')=='route' and e.get('status')=='approved'),None)
    if not route:
        return None
    kinds={p['kind'] for p in snapshot['catalog'].get('prices',[])
           if p['product_id']==product_id and p['id'] in route.get('offer_ids',[])
           and p['status']=='approved' and p['audience']=='customer'}
    if 'retail' in kinds:
        return 'Conditional tariff. For a requested fare use quote for scope, amount and terms. Minimum group size is not confirmed availability.'
    if 'reference' in kinds:
        return 'Reference only. For a requested estimate use quote. A party detail by itself is not a price request.'
    return ('No linked public tariff. If requested, check alternatives that fit the dates and priorities. Give a '
            'relevant cost distinction once. Recording a need does not start a check.')


def charge_options(view, snapshot, mode, product_id, market=''):
    # Route dimensions already reflect this release, permission scope and market.
    # A narrow read may have omitted the actual package terms.
    if view.get('kind')=='route' and 'available_dimensions' in view:
        available=set(view['available_dimensions'])
        keys=available & {'included','excluded','service_scope','source_service_scope','included_reference'}
        visible={f.get('key') for f in view.get('facts',[])}
        omitted=sorted(keys-visible)
        if omitted:
            view['read_package_terms']={'ids':[product_id], 'dimensions':omitted}
        if not available.intersection({'included','excluded'}):
            view['package_coverage']={
                'published_inclusions_and_exclusions':None,
                'scope':'Confirm only specific entitlements stated by an applicable service record. '
                        'If asked whether meals, flights or lodging are covered, missing terms leave each item unconfirmed. '
                        'The ability to request a change is independent of the standard package.',
                'offer':'Note a guest preference without assuming they must arrange anything themselves.'}
    path=fare_path(snapshot,mode,product_id)
    if path:
        view['fare_path']=path
    # Pair unresolved charges with *approved* coverage options in this exact
    # language and market. The agent chooses relevance; exclusion is never
    # inferred by scanning the text for a charge name.
    scope=view.get('charge_coverage',{})
    if not snapshot or 'unconfirmed_tip_reply' not in scope or not product_id:
        return
    from beta.scoped_rules import permission_denied
    cfg=snapshot['config']
    if any(k not in cfg['tools'] or permission_denied(snapshot,k,[product_id],mode)
           for k in ('read_catalog','present')):
        scope.pop('unconfirmed_tip_reply',None)
        scope.pop('use',None)
        return
    if not any(a['product_id']==product_id and a['mode']==mode for a in cfg.get('direct_text_approvals',[])):
        return
    from beta.catalog_service import CatalogService
    from beta.source_reply import approved_coverage
    product=CatalogService(snapshot['catalog'],mode=mode).entities.get(product_id)
    if not product:
        return
    from beta.locale_resources import BUILTIN, available
    from beta.locale_rendering import extra_pack
    for lang in cfg.get('locale_resources') or BUILTIN:
        if not available(cfg,lang,mode,market,[product_id]):
            continue
        pack=extra_pack(cfg,lang)
        coverage=approved_coverage(cfg,mode,product,lang)
        for key,fact in coverage.items():
            if pack and not {key,'tip'}<=pack['messages'].keys():
                continue
            scope.setdefault('documented_options',[]).append({
                'when_relevant':fact['value'],'fact_id':fact['id'],
                'arguments':{'kind':'reply','ids':[product_id],'display_language':lang,
                             'reply_fields':[key,'tip']}})
    if scope.get('documented_options'):
        scope['use']='If a coverage option directly names the charge, prefer the matching combined reply to show the known coverage and what still needs checking together. No free text, fare or inferred recipient required.'


def followup_search_view(result, arguments, scope):
    """Show unrelated destination articles as lookup pointers for a scheduled review.

    The tool query, exact matches and audit trail stay intact. A model can
    deliberately inspect another region, including by repeating a scoped search.
    """
    if not scope or arguments.get('destination_ids') or result.get('status')!='success':
        return result
    local, elsewhere = [], []
    for match in result.get('matches', []):
        item = match.get('entity', {})
        destinations = match.get('destination_ids', [])
        if (item.get('kind')=='knowledge' and destinations and
                scope['destination_id'] not in destinations and item.get('id')):
            elsewhere.append({'id':item['id'], 'destination_ids':destinations})
        else:
            local.append(match)
    if not elsewhere:
        return result
    return {**result, 'matches': local,
            'other_destination_index': {'entries':elsewhere, 'detail_count':len(local), 'current_product_id':scope['product_id'],
                'meaning':'Search also matched other regions. Their details do not establish terms '
                          'for this product. For an intentional comparison read those IDs or search '
                          'with explicit destination_ids. A missing local term is unknown.'}}


def manual_quote_evidence(snapshot, mode, product_id):
    """Small public evidence for explaining a manual estimate. No inferred extras."""
    if not snapshot or not mode or not product_id:
        return None
    from beta.catalog_actions import read_call
    from beta.evidence_projection import compact_evidence
    from json import dumps
    query={'ids':[product_id],'dimensions':['included','excluded']}
    read=read_call(snapshot,'read_catalog',query,mode=mode)
    if read.get('status')!='success':
        return None
    product=next((p for p in read.get('items',[]) if p['id']==product_id and p['kind']=='route'),None)
    if not product:
        return None
    facts=[f for f in product.get('facts',[]) if f['key'] in query['dimensions'] and f.get('evidence')]
    if not facts:
        return None
    # Preserve all qualifications together. On overflow, point to the scoped read.
    compact=compact_evidence({'facts':facts})
    if len(dumps(compact,ensure_ascii=False))>2800:
        return {'read_catalog':query}
    return {'product_id':product_id,'source_as_of':read.get('source_as_of'),**compact}


def manual_fare_option(result, config, payload, *, timed, invited):
    """A tool affordance, not a decision. Execution rechecks live permissions."""
    if (timed or invited or 'present' not in config['tools'] or
            result.get('quote_kind')!='unpriced' or
            'applicable_recorded_price_band' not in result.get('missing',[])):
        return None
    from beta.communication import invitation_block_reason
    if invitation_block_reason(payload,config):
        return None
    if (config.get('delivery_choices') or {}).get('single_delivery'):
        return {'tool':'consult_guest',
                'scope':'Discuss an unconfirmed fare here. For a first contact request use invitation '
                        'with the actual excerpt of your own question. No price or contact is confirmed.'}
    if config.get('delivery_choices'):
        return {'tool':'present','kind':'consultation',
                'scope':'Offer to clarify a cost that matters. When a first channel request would help, '
                        'select an invitation ID from contact_choices separately. No price or contact is confirmed.'}
    return {'tool':'present','kind':'contact_invitation',
            'scope':'For a personal quotation consider offering one shareable cost breakdown. A price question by itself does not select a channel. '
                    'Give one concrete, sourced cost detail now. Explain what changes the price in guest language. '
                    'If this helps, use present(kind=contact_invitation) with the answer and a single channel question together in customer_message. Leave dates open. '
                    'Check the conversation for refusal, an earlier offer, contact already given or a wish to stay here. '
                    'If any apply, keep helping here. No estimate, booking, contact or delivery has been made.'}


def concern_evidence(claim):
    """A topic is a pointer, not a guest-authored version of the model's note."""
    # The arbitrary note may even contain calculations from an earlier plan.
    # Keep it in the execution log. The planner receives the verified excerpt
    # and the question status, regardless of the note's serialization.
    return {k: claim[k] for k in ('state', 'evidence', 'updated_event_revision') if k in claim}


def localized_previews(view,key,snapshot,mode,market,result,product_id=None):
    """Expose only applicable previews and avoid injecting every translation."""
    from beta.locale_resources import BUILTIN, MissingTranslation, available
    from beta.locale_rendering import calendar, extra_pack, fare
    from beta.source_reply import calendar_text, fare_text, simplified
    cfg=(snapshot or {}).get('config',{})
    previews={}
    for lang in cfg.get('locale_resources') or BUILTIN:
        if not available(cfg,lang,mode,market,[product_id] if product_id else []):
            continue
        pack=extra_pack(cfg,lang)
        if pack:
            try:
                text=(fare if product_id else calendar)(pack,result)
                if len(previews)<2:
                    previews[lang]=text
                else:
                    view.setdefault('other_display_languages',[]).append(lang)
            except MissingTranslation as exc:
                view.setdefault('missing_translation',{})[lang]=exc.key
        else:
            render=fare_text if product_id else calendar_text
            previews[lang]=render(result,lang=='en',simplified(snapshot,mode))
    view[key]=previews


def model_tool_result(name, arguments, result, *, presentation_enabled=True, prior_display=None, snapshot=None, mode=None, market='', followup_scope=None, fare_option=None, missing_local_start=False):
    delivery=((snapshot or {}).get('config',{}).get('delivery_choices') or {})
    if (name == 'update_trip' and result.get('status') == 'success'
            and arguments.get('field') == 'concerns' and isinstance(result.get('claim'), dict)):
        return {**result, 'claim': concern_evidence(result['claim'])}
    if name=='update_communication' and result.get('status')=='success':
        field=arguments.get('field')
        value=result.get('claim',{}).get('value')
        # Only use committed preferences. Never infer intent from message text.
        cue={
            ('proactive_permission','declined'):'When this is a stop request, a brief acknowledgement completes the turn. No sales question. Answer any explicit open question here.',
            ('channel_preference','current_platform'):'Keep the next step and any estimate in this chat.',
            ('channel_preference','alternate_channel'):'Respond to the channel choice alone. If an identifier is still needed and welcome, one short request is enough. If they are getting it, acknowledge and wait. Keep dates, quotes and desk work out of this exchange.',
            ('external_consent','allowed'):'Permission is not contact details. If the guest is taking the next step now, a simple acknowledgement is enough. Keep unresolved trip questions for later.',
            ('contact_status','provided'):'Use present(kind=contact_receipt,display_language=guest language) if no other question remains. Contact review is internal. No work or outbound contact has begun.',
        }.get((field,value))
        if cue:
            response = {**deepcopy(result),'service_now':cue}
            if presentation_enabled and not delivery.get('self_service') and field == 'channel_preference' and value == 'alternate_channel':
                response['if_promising_later_delivery'] = {
                    'tool':'present', 'kind':'consultation',
                    'commitment':{'channel':'external','excerpt':'Copy the promise verbatim from customer_message.'},
                    'scope':'Only for a real promise, never an optional offer. Channel choice alone is not consent.'}
            return response
    if name=='search_catalog':
        return deepcopy(followup_search_view(result,arguments,followup_scope))
    if name == 'read_catalog' and result.get('status') == 'success':
        view = deepcopy(result)
        for item in view.get('items', []):
            project_age_bounds(item)
            if item.get('kind') != 'route':
                continue
            from beta.operating_dates import documented_windows
            if windows := documented_windows(item.get('facts', [])):
                item['calendar_limits'] = windows
            add_charge_coverage(item,presentation_enabled)
            charge_options(item,snapshot,mode,item.get("id"),market)
            if presentation_enabled and snapshot and snapshot['config'].get('delivery_choices'):
                from beta.advisor_delivery import service_options
                choices=service_options(item,snapshot,mode)
                if choices:
                    item['direct_answers']=choices
            if (presentation_enabled and snapshot and snapshot['config'].get('service_groups')
                    and not followup_scope and item.get('id')):
                from beta.service_groups import menu
                if groups := menu(snapshot,item['id'],mode,market):
                    item['service_groups'] = {'tool':'show_detail', 'sections':groups}
            if presentation_enabled and len(item.get('available_introductions', [])) == 1:
                item['introduction_arguments_if_requested'] = {'kind':'introduction','ids':[item['id']]}
            if delivery.get('reviewed_photos_only'):
                item.pop('material_ids',None)
                item.pop('material_references',None)
                if presentation_enabled and item.get('id') and 'materials' in arguments.get('dimensions',[]):
                    from beta.catalog_service import CatalogService
                    from beta.advisor_service import picture_menu
                    from beta.scoped_rules import permission_denied
                    if not any(permission_denied(snapshot,t,[item['id']],mode) for t in ('present','read_catalog')):
                        service=CatalogService(snapshot['catalog'],mode=mode)
                        item['picture_sections']=picture_menu(service,item['id'],delivery.get('sections',{}))
            elif (presentation_enabled and item.get('id') and item.get('material_references')
                    and 'materials' in arguments.get('dimensions',[])):
                item['single_image_option']={
                    'tool':'present','kind':'recommendation','ids':[item['id']],
                    'choose':'Pick one exact material_id from material_references by caption. Pass material_ids=[that ID] and reasons keyed by product ID. For one map or translation prefer this to a full introduction. The package language describes the package, not the requested picture. Keep speaking the guest’s language.'}
            item['itinerary_scope'] = {
                'covers':'Itinerary days and endpoints describe the local route. They establish neither '
                         'ticket inclusion nor exclusion, overnight count, operating season or return home.',
                'fare_evidence_in_view':sorted({f['key'] for f in item.get('facts', [])
                                                if f.get('key') in ('included','excluded')}),
                'fare_scope':'Check explicit terms for the item asked about. Missing evidence leaves it open.'}
            days=item.get('itinerary',{}).get('days',[])
            sequence=item.get('itinerary',{}).get('overnight_sequence',{})
            if sequence.get('reason')=='overnight_span_unconfirmed':
                item['itinerary_scope']['overnights']=sequence
            elif days:
                item['itinerary_scope']['overnights']={
                    'reference_days':[d['day'] for d in days if d.get('overnight',{}).get('state')=='known'],
                    'scope':'Use the overnight field with its qualifications. A documented arrangement is not a reservation. Names and visit locations alone establish neither overnight altitude ranking nor hotel changes.'}
        if snapshot and snapshot['config'].get('delivery_choices'):
            from beta.advisor_delivery import distinct_evidence
            distinct_evidence(view)
        return view
    if name == 'calculate_dates' and result.get('status') == 'success':
        if result.get('operation')=='transit_estimate':
            view=deepcopy(result)
            if presentation_enabled and result.get('calendar_record_id'):
                view['presentation_arguments']={'kind':'reply','calendar_source_id':result['calendar_record_id']}
                localized_previews(view,'automatic_text_preview',snapshot,mode,market,result)
            view['response']=('For an arrival question use the outward estimate. For any connecting legs '
                              'check the guest’s dates and the available response_options first. '
                              'The return journey has not been calculated.')
            return view
        if missing_local_start and result.get('operation')=='local_itinerary':
            # The original calculation stays on the trace. Exposing the agent's
            # own speculative dates as tool evidence creates a false source.
            return {**{key:result[key] for key in ('operation','calendar_record_id') if key in result},
                    'status':'insufficient_data','arithmetic_status':'success',
                    'itinerary_status':'missing_arrival_evidence',
                    'model_proposal_only':{'local_days':arguments.get('local_days')},
                    'scope_of_result':'The calculator cannot confirm this proposal. No sourced touring start. '
                                      'For an arrival question, use only the outbound estimate. '
                                      'Day of month, local duration and return connection are separate.'}
        view=deepcopy(result)
        if presentation_enabled and result.get('calendar_record_id'):
            view['presentation_arguments']={'kind':'reply','calendar_source_id':result['calendar_record_id']}
            localized_previews(view,'automatic_text_preview',snapshot,mode,market,result)
            if result.get('operation')=='local_itinerary':
                view['reply_contract']='Use this preview only for a local end-date question. Explain corrections and travel assumptions in consultation. Add a question with follow_up and a single matching asked_for tag. Alternatively asked_for=["return_endpoint"] alone renders the endpoint question.'
        return {**view, 'scope_of_result': {
            'calculated': 'Calendar dates only, under the supplied assumptions.',
            'assumptions_from_caller': {k:arguments[k] for k in ('start','end','offset_days','local_days')
                                        if arguments.get(k) is not None},
            'feasibility': 'Unchecked. State the calendar result conditionally on these endpoints. Check separately what the end date means to the guest.',
            'not_verified': ['transport timetable', 'arrival home', 'leave needed', 'connection feasibility']}}
    if name == 'quote' and ('financial_terms' in result or result.get('quote_kind')=='unpriced'):
        view = deepcopy(result)
        from beta.operating_dates import documented_windows
        if windows := documented_windows(result.get('operating_conditions') or []):
            view['calendar_limits'] = windows
        # Missing price bands can short-circuit before fee evidence is loaded.
        if 'financial_terms' in result:
            add_charge_coverage(view,presentation_enabled)
            charge_options(view,snapshot,mode,arguments.get("product_id"),market)
        if presentation_enabled and result.get('quote_record_id') and arguments.get('product_id') and any(
                result.get(k) for k in ('offers','references','conditional_offers','conditional_references')):
            localized_previews(view,'automatic_text_preview',snapshot,mode,market,result,arguments['product_id'])
            view['presentation_arguments'] = {'kind':'reply', 'ids':[arguments['product_id']],
                                              'quote_source_id':result['quote_record_id']}
        if (presentation_enabled and snapshot and snapshot['config'].get('delivery_choices')
                and result.get('quote_record_id')):
            from beta.advisor_delivery import quote_answers
            options = quote_answers(snapshot, mode, arguments.get('product_id'))
            if options:
                view['direct_answers'] = options
            from beta.advisor_delivery import guide_quote
            guide_quote(view, result, snapshot, mode, arguments.get('product_id'))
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
        if result.get('query_party_bounds'):
            view['party_scope']={'final_count':None,'bounds':deepcopy(result['query_party_bounds']),
                                 'meaning':'Compare the range as requested. Neither endpoint confirms attendance or room occupancy.'}
        if result.get('quote_kind')=='unpriced' and result.get('quote_record_id') and arguments.get('product_id') and presentation_enabled and not prior_display:
            view['gap_reply']={'kind':'reply','ids':[arguments['product_id']],'quote_source_id':result['quote_record_id']}
            localized_previews(view,'gap_preview',snapshot,mode,market,result,arguments['product_id'])
            view['gap_scope']='Display gap_reply with optional approved reply_fields. Leave follow_up and asked_for empty. A desk note records the need only.'
            if (snapshot or {}).get('config',{}).get('delivery_choices'):
                view['gap_scope']=('This closes the conversation turn. Only use it if it answers the entire enquiry. '
                    'For a broader request, consult_guest can address the itinerary and other questions '
                    'together, mentioning that a price still needs checking. A note does not start work.')
            choices=(snapshot or {}).get('config',{}).get('delivery_choices') or {}
            if choices.get('guided_delivery') and arguments.get('compare_party_sizes'):
                # present_reply excludes unsourced additions even when no
                # comparable price was calculated. Use the nonterminal card.
                view['gap_scope']=(
                    'Check every request in the guest message. For another question outside direct_answers, '
                    'present kind=quote with these IDs and language, then answer the remaining needs via '
                    'consult_guest this turn. Only use gap_reply (terminal) when the price gap and any '
                    'selected reply_fields cover everything. No free additions or promise of future work.')
            elif choices.get('guided_delivery'):
                view['gap_scope'] = (
                    'No confirmed fare. For a single reply use gap_reply with optional approved reply_fields. '
                    'For another answer, add related_advice if permitted by the fields. No questions, '
                    'follow_up, asked_for, price or promise. For a separate answer or question instead, display '
                    'kind=quote with these IDs and language, then consult_guest this turn.')
            elif choices.get('combined_answers'):
                view['gap_scope'] = ('For a missing fare and other needs, use gap_reply with related_advice '
                                     'for the rest of the answer. The fare line explains the gap. '
                                     'A note alone does not start work.')
        if result.get('quote_kind')=='unpriced' and not result.get('supplement_scenarios'):
            view['room_cost_status']={'payable':None,'verify':'Actual room allocation and applicable terms, even for odd-sized parties.'}
        comparison = adult_fare_comparison(result)
        if comparison:
            view['adult_fare_comparison'] = comparison
        view['fare_options'] = [
            {'basis':key, 'offer_id':o['offer_id'], 'group_type':o.get('group_type'), **rate_calendar(o),
             'applies_when':deepcopy(o.get('applies_when')),
             'unresolved_inputs':deepcopy(o.get('unresolved_customer_inputs', []))}
            for key in ('offers','references','conditional_offers','conditional_references')
            for o in result.get(key, []) if o.get('offer_id')]
        view['fare_scope'] = {
            **({'date_scope':_RATE_CALENDAR_SCOPE} if not comparison and view['fare_options'] else {}),
            'base': 'Use the offer currency. No exchange rate was verified. Each option belongs to its own group type. A calculation does not confirm the guest has chosen it or that alternatives are unavailable. Keep reference and conditional amounts labelled with their party, service and eligibility.',
            'coverage': 'Use the included/excluded terms for what is priced. An exclusion alone never establishes self-booking, self-arrangement or a mandatory charge.',
            'charges': 'Each financial term applies under its own conditions. Party size does not establish room allocation or willingness to pay. Only supplement_scenarios records conditional combined calculations; this is not a booking.'}
        if result.get('quote_kind')=='unpriced' and 'applicable_recorded_price_band' in result.get('missing',[]):
            evidence=manual_quote_evidence(snapshot,mode,arguments.get('product_id'))
            if evidence:
                view['cost_items_to_explain']=evidence
            view['meaning_for_guest']=(
                'A personal quote still needs checking. Repeating questions about dates, group size or guide language cannot create a missing rate. '
                'For a price question alone choose gap_reply when offered. If already covered, answer just the new part. '
                'For a comparison use only sourced cost items. A desk note establishes no work in progress.')
            if fare_option and presentation_enabled and not prior_display:
                view['optional_next_step']=fare_option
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
            receipt['meaning'] += ' The complete introduction is on screen. Move on to an unanswered guest question or one unknown preference. Repeating the route summary may contradict the displayed plan. If the guest requested just this itinerary, close with one short personal question only, via present(kind=consultation, asked_for=[the topic]).'
        receipt['shown_items'] = [
            {key: deepcopy(item[key]) for key in ('id', 'kind', 'material_id') if key in item}
            for item in result.get('items', [])
        ]
    elif result.get('kind') == 'quote':
        scope = displayed_fare_scope(result.get('quotation') or {})
        if scope and not result.get('already_presented'):
            receipt['displayed_fare_scope'] = scope
        if (result.get('quotation') or {}).get('quote_kind')=='unpriced':
            receipt['meaning'] += (' The card only explains the price gap. Address the other questions now. '
                                   'No amount or action to verify the price is confirmed.')
        else:
            receipt['meaning'] += (' Use the displayed card for dates, prices, conditions and gaps. '
                                   'Continue with only the guest-specific implication or unanswered question.')
    else:
        receipt['shown_cards'] = [
            {'id': card['id'], 'names': deepcopy(card['names']),
             'dimensions': list(card.get('details', {})),
             'material_ids': deepcopy(card.get('material_ids', []))}
            for card in result.get('cards', [])
        ]
    return receipt
