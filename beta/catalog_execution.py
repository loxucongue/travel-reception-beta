"""Version-checked state changes. Reads run outside this transaction and are recorded centrally."""
from sqlalchemy import select
from beta.catalog import PlanItem, TravelPlan
from beta.catalog_actions import CONTRACTS, PURE_READS, NeedReference, read_call
from beta.catalog_service import CatalogService
from beta.db import Job, Record, put, uid
from beta.consultation import event_time
from beta.domain import Claim, CountRange, Evidence, TripNeeds, GROUPED_TRIP_FIELDS
from beta.communication import CommunicationState, followup_block_reason


class SourceExcerptMismatch(ValueError):
    """A recoverable argument error, constructed only after source ownership checks."""
    def __init__(self, source):
        super().__init__('Source excerpt does not match')
        content=source.payload['content']
        self.tool_result={'status':'invalid_arguments','code':'source_excerpt_mismatch',
            'retryable':True,'state_changed':False,'source_id':source.id,
            'source_excerpt':content[:2000],'source_excerpt_truncated':len(content)>2000,
            'correction':'Use an exact span of this customer message, preserving its characters and line breaks. If another message supports the need, use that message ID; read_history can retrieve earlier statements. A matching quote verifies provenance, not whether your interpretation is correct.'}


class InvalidCustomerSource(ValueError):
    def __init__(self):
        super().__init__('Source must be a customer message in this conversation')
        # Identical result for nonexistent, foreign and assistant IDs. Never
        # disclose whether another conversation's record exists.
        self.tool_result={'status':'invalid_arguments','code':'invalid_customer_source',
            'reason':str(self),
            'retryable':True,'state_changed':False,
            'correction':'Copy a customer event_id from the supplied conversation or read_history. Do not invent an ID or use an assistant/tool record. No state was changed.'}


def recorded_need(trip, ref):
    value=getattr(TripNeeds.model_validate(trip.payload), ref['field'])
    return value.get(ref['topic'],Claim()) if ref['topic'] else value


def plan_need_changes(plan, trip):
    changes=[]
    for key, before in plan['constraints'].items():
        field, _, topic=key.partition(':')
        try:
            ref=NeedReference(field=field,topic=topic).model_dump()
        except ValueError:
            changes.append({'field':key,'status':'unmapped','saved':before})
            continue
        current=recorded_need(trip,ref).model_dump(mode='json')
        # Exact data comparison, not a judgment about whether an itinerary satisfies a preference.
        same=(type(before['value']) is type(current['value']) and before['value']==current['value']
              and before['state']==current['state'])
        changes.append({'field':key,'status':'unchanged' if same else 'changed',
                        'saved':before,'current':current})
    return changes


def article_scope(snapshot, trip, args):
    """A title or FAQ belongs to its declared destination, not every trip.

    Only canonical known IDs qualify. A named comparison supplies its own
    scope. A guest correction supersedes an older saved route.
    """
    entities = {e['id']: e for e in snapshot['catalog']['entities'] if e.get('status') == 'approved'}
    explicit = set(args.get('destination_ids', ()))
    for key in args.get('ids', ()):
        entry = entities.get(key, {})
        if entry.get('kind') == 'destination':
            explicit.add(key)
        elif entry.get('kind') == 'route':
            explicit.update(entry.get('destination_ids', ()))
    if explicit:
        return explicit
    place = trip.get('destination', {})
    route = trip.get('selected_route', {})
    destination = place.get('value')
    selected = route.get('value')
    if (route.get('state') == 'known' and isinstance(selected, str)
            and entities.get(selected, {}).get('kind') == 'route'
            and route.get('updated_event_revision', 0) >= place.get('updated_event_revision', 0)
            and entities[selected].get('destination_ids')):
        return set(entities[selected]['destination_ids'])
    if (place.get('state') == 'known' and isinstance(destination, str)
            and entities.get(destination, {}).get('kind') == 'destination'):
        return {destination}
    return set()


def scoped_catalog_read(snapshot, mode, trip, name, args, prepared, hint=None):
    if name == 'search_catalog' and args['kinds'] and 'knowledge' not in args['kinds']:
        return prepared if prepared is not None else read_call(snapshot, name, args, mode=mode)
    scope = article_scope(snapshot, trip, args) or ({hint} if hint else set())
    if scope and name == 'search_catalog':
        # Re-rank before limiting. A speculative unscoped search can lose
        # all relevant rows to unrelated FAQs, even in excluded_examples.
        service = CatalogService(snapshot['catalog'], mode=mode)
        result = service.search(**args, knowledge_scope=scope)
        result['query_scope']['article_destinations'] = sorted(scope)
        result['query_scope']['article_scope_note'] = (
            'Unscoped searches include company-wide and matching regional articles. '
            'For a new destination, specify destination_ids. Article titles are not product terms.')
        return {**result, 'source_as_of': service.today.isoformat()}
    if scope and name in ('read_catalog', 'compare_options'):
        if any(e['id'] in args['ids'] and e['kind'] == 'knowledge' and e.get('destination_ids')
               and not scope.intersection(e['destination_ids']) for e in snapshot['catalog']['entities']
               if e.get('status') == 'approved'):
            return {'status':'not_applicable', 'reason':'knowledge_destination_mismatch',
                    'destination_ids':sorted(scope),
                    'next':'Use a matching article or include its destination or route ID in a separate read for a different trip. Never transfer regional conditions.'}
    return prepared if prepared is not None else read_call(snapshot, name, args, mode=mode)


def _repeated_outreach_question(db, session, delivery, args):
    """Under the session lock, compare one approved question across its translations."""
    variants = {text for item in delivery['short_replies'].values()
                if item.get('topic') and args.get('asked_for') == [item['topic']]
                and args['customer_message'] in item['text'].values()
                for text in item['text'].values()}
    # Only committed conversation messages count. Progress and tool attempts
    # cannot suppress the first actual question. put() orders session messages.
    history = select(Record.payload['role'].as_string(), Record.payload['content'].as_string()).where(
        Record.kind == 'message', Record.owner == session.id).order_by(Record.created_at.desc(), Record.id.desc())
    for role, text in db.execute(history):
        if role == 'user':
            break
        if role == 'assistant' and text in variants:
            return True
    return False


class CatalogExecutor:
    def __init__(self, db, session, snapshot, expected_revision, origin_job_id=None):
        self.db, self.session, self.snapshot = db, session, snapshot
        self.expected_revision = expected_revision
        self.origin_job_id = origin_job_id

    def execute(self, name, arguments, call_id, prepared_read=None, *, article_hint=None):
        db, session = self.db, self.session
        db.refresh(session, with_for_update=True)
        from beta.human_control import permitted_followup, ADVISOR_TOOLS
        origin=db.get(Job,self.origin_job_id) if self.origin_job_id else None
        limited=permitted_followup(db,session,origin)
        if session.revision != self.expected_revision or (session.payload.get('handoff') and not limited):
            return {'status':'not_applicable','reason':'conversation_superseded_or_handed_off'}
        if limited and (name not in ADVISOR_TOOLS or (name=='present' and arguments.get('kind')=='introduction')):
            return {'status':'not_applicable','reason':'advisor_followup_permission_only'}
        previous = db.get(Record, call_id)
        if previous:
            if previous.kind != 'tool' or previous.owner != session.id or previous.payload['name'] != name or previous.payload['arguments'] != arguments:
                raise ValueError('Idempotency key conflict')
            return previous.payload['result']
        if name not in self.snapshot['config']['tools']:
            return {'status':'not_applicable','reason':'capability_disabled'}
        contract = CONTRACTS[name][0]
        delivery=self.snapshot['config'].get('delivery_choices') or {}
        guided=bool(delivery.get('guided_delivery'))
        if (name=='wait' and delivery.get('closings') and not limited and
                not (origin and (origin.kind=='followup' or origin.payload.get('trigger')=='advisor_supplement'))):
            from beta.answer_scope import ClosingWait
            contract=ClosingWait
            social=arguments.get('acknowledgement') if isinstance(arguments,dict) else None
            if social is not None:
                if (not isinstance(social,dict) or not isinstance(social.get('choice'),str)
                        or social['choice'] not in delivery['closings']):
                    return dict(status='not_applicable', reason='choose_social_closing', displayed=False,
                                correction='Nothing sent. For your own response choose consult_guest. '
                                           'Use wait for a listed social closing or for silence.')
        if guided and name=='update_trip' and self.snapshot['config'].get('connection_review'):
            from beta.catalog_actions import ConnectionUpdate
            contract=ConnectionUpdate
        if name=='present' and self.snapshot['config'].get('delivery_choices'):
            from beta.advisor_delivery import DeliveryPresent, GuidedPresent, SinglePresent
            contract=GuidedPresent if guided else DeliveryPresent
            if delivery.get('single_delivery'):
                contract=SinglePresent
            if (guided and isinstance(arguments,dict) and arguments.get('kind')=='introduction'
                    and (arguments.get('follow_up') or arguments.get('asked_for'))):
                return {'status':'invalid_arguments','reason':'introduction_requires_separate_reply',
                        'retryable':True,'state_changed':False,'displayed':False,
                        'correction':'Nothing shown. Retry the introduction with its product and language only. '
                                     'Read the display receipt first. Then use consult_guest for any question.'}
        if name=='present' and self.snapshot['config'].get('locale_resources'):
            from beta.locale_resources import localized_present
            contract=localized_present(contract)
        validation=arguments
        if (name=='present' and self.snapshot['config'].get('delivery_choices')
                and isinstance(arguments,dict) and arguments.get('kind')=='reply'
                and arguments.get('ids',[])==[] and arguments.get('quote_source_id')):
            from beta.quote_presentation import owned_calculation
            source=owned_calculation(db,session,self.snapshot,arguments['quote_source_id'])
            if source:
                validation={**arguments,'ids':[source.payload['arguments']['product_id']]}
        args = contract.model_validate(validation).model_dump()
        verification = args.pop('verification', None) if name == 'present' else None
        if verification:
            from beta.verification_delivery import verify_request
            error = verify_request(db, session, self.snapshot, origin, args, verification)
            if error:
                return error
        if args.get('attached_quote') and (
                len(args['ids'])!=1 or not args.get('display_language') or args.get('invitation')
                or limited or (origin and origin.kind=='followup')):
            return dict(status='not_applicable',reason='separate_quote_delivery',displayed=False,
                        state_changed=False,retryable=True,
                        correction='Nothing shown. Use a current fare for one matching route in ids and a display_language. '
                                   'A quote card cannot share a consultation with an invitation or a timed follow-up.')
        if (delivery.get('self_service') and origin and origin.kind=='followup'
                and origin.payload.get('purpose')=='contact_invitation' and name not in ('wait','load_skill')):
            from beta.advisor_delivery import edition
            lang=edition(self.snapshot['config'],session.payload['mode'],args)
            offers=[x['text'].get(lang) for x in delivery.get('short_replies',{}).values() if x.get('after_quote')]
            if not (name=='present' and args.get('kind')=='consultation' and args.get('invitation')
                    and (not delivery.get('single_delivery') or args.get('reviewed_offer'))
                    and args.get('customer_message') in offers and not args.get('follow_up')):
                return dict(status='not_applicable',reason='choose_reviewed_offer_or_wait',displayed=False)
        if name=='present' and origin and delivery.get('reviewed_service_actions'):
            from beta.advisor_service import reviewed_outreach, outreach_allowed
            if reviewed_outreach(self.snapshot['config'],origin):
                if not outreach_allowed(self.snapshot['config'],arguments,
                        product_id=(origin.payload.get('opportunity') or {}).get('product_id'),
                        mode=session.payload['mode']):
                    return dict(status='not_applicable',reason='choose_available_service_or_wait',
                                displayed=False,state_changed=False,retryable=True,
                                correction='Choose one offered reviewed field, section or question, or wait.')
                if args['kind']=='consultation' and _repeated_outreach_question(db,session,delivery,args):
                    return dict(status='success',kind='consultation',already_presented=True,turn_complete=False,
                                reason='same_question_since_guest',displayed=False,state_changed=False,
                                correction='Already asked since the last guest message. Nothing shown. Wait or offer a new service.')
        if name=='present' and delivery.get('reviewed_photos_only') and args.get('material_ids'):
            return dict(status='not_applicable',reason='reviewed_photo_required',displayed=False,
                        state_changed=False,retryable=True,
                        correction='No image shown. Use an available show_detail section or the ordered introduction. '
                                   'For a text-only recommendation omit material_ids.')
        if name=='present' and args.get('detail_key') and (
                not delivery.get('self_service') or limited or 'read_catalog' not in self.snapshot['config']['tools']):
            return dict(status='not_applicable',reason='detail_unavailable',displayed=False)
        if name=='present' and delivery.get('self_service') and (
                args.get('commitment') or args.get('other_commitments') or
                (args.get('invitation') and args['kind']!='consultation')):
            return dict(status='not_applicable',reason='separate_immediate_service',state_changed=False,
                        correction='Nothing shown. Offer what you can do here now. Only use a permitted consultation for a voluntary contact request.')
        if name=='present' and args.get('introduction_variant')=='full':
            args.pop('introduction_variant')
        if name == 'present' and 'related_advice' in args:
            if not args['related_advice']:
                args.pop('related_advice')
            elif not self.snapshot['config']['delivery_choices'].get('combined_answers'):
                raise ValueError('Related advice is not enabled in this release')
        if name=='update_trip' and arguments.get('party_composition') is not None:
            # Preserve omitted-vs-null for a partial customer correction.
            from beta.party_composition import PartyComposition
            args['party_composition']=PartyComposition.model_validate(arguments['party_composition']).model_dump(exclude_unset=True)
        from beta.scoped_rules import permission_denied
        ids=args.get('ids',args.get('entity_ids',args.get('module_ids',[]))) or ([args['product_id']] if args.get('product_id') else [])
        if args.get('plan_id'):
            plan=db.get(Record,args['plan_id'])
            if not plan or plan.kind!='travel_plan' or plan.owner!=session.id:
                raise ValueError('Plan outside conversation or missing')
            ids=[*ids,*(item['module_id'] for item in plan.payload['items'])]
        permitted = not permission_denied(self.snapshot,name,ids,session.payload['mode'])
        if not permitted:
            result={'status':'not_applicable','reason':'tool_permission_denied'}
        elif name == 'read_history':
            from beta.context import read_history
            result=read_history(db,session.id,**args)
        elif name == 'check_timing':
            from beta.timing_check import check_timing
            trip=db.get(Record,session.payload['trip_id'])
            if not trip or trip.kind!='trip':raise ValueError('Missing trip')
            # Session-dependent read: use current saved corrections, never a
            # prefetched result from an earlier turn or an untrusted caller.
            result=check_timing(db,session,trip,args['proposals'],journey=args['journey'])
        elif name == 'quote':
            from beta.price_prerequisites import validate_acknowledgements
            from beta.party_composition import bind_quote_party
            trip=db.get(Record,session.payload['trip_id'])
            if not trip or trip.kind!='trip':raise ValueError('Missing trip')
            effective,party_context,error=bind_quote_party(trip,args)
            if not error and delivery.get('single_delivery') and delivery.get('self_service'):
                from beta.timing_check import bind_quote_timing
                service_mode=trip.payload.get('service_mode',{})
                if (effective['query_scope']=='current_trip' and service_mode.get('state')=='known'
                        and service_mode.get('value') in ('shared','private','custom')):
                    if effective.get('group_type') not in (None,service_mode['value']):
                        error=dict(status='invalid_arguments',reason='quote_group_not_bound_to_customer',
                                   retryable=True,state_changed=False,
                                   correction='Use the saved service type or save a sourced change. '
                                              'Use query_scope=reference for an alternative group type.')
                    effective['group_type']=service_mode['value']
                    party_context['bound_service_mode']=service_mode['value']
                if not error:
                    error=bind_quote_timing(db,session,trip,effective,party_context)
            if error:
                result=error
            else:
                tokens=validate_acknowledgements(db,session,self.snapshot,effective) if effective['acknowledgements'] else ()
                # This read depends on preceding customer updates. Never prefetch
                # it against an older party or trust a caller-prepared result.
                result={**read_call(self.snapshot,name,effective,mode=session.payload['mode'],verified_acknowledgements=tokens,
                                   party_bounds=party_context.get('party_bounds')),
                        'party_context':party_context,
                        'effective_query':CONTRACTS['quote'][0].model_validate(effective).model_dump(mode='json')}
        elif name in ('search_catalog', 'read_catalog', 'compare_options'):
            trip = db.get(Record, session.payload['trip_id']) if session.payload.get('trip_id') else None
            result = scoped_catalog_read(self.snapshot, session.payload['mode'], trip.payload if trip else {},
                                         name, args, prepared_read, article_hint)
        elif name in PURE_READS:
            result = prepared_read if prepared_read is not None else read_call(self.snapshot, name, args, mode=session.payload['mode'])
        else:
            from beta.consultation import question_error,record_reply
            result=None
            if name in ('present','handoff'):
                lines=[delivery['answers'].get(key[7:],{}) for key in args.get('reply_fields',[])
                       if guided and key.startswith('answer.')]
                if limited and (args.get('commitment') or args.get('other_commitments') or
                                any(line.get('promise_here') for line in lines)):
                    return {'status':'not_applicable','reason':'advisor_followup_permission_only'}
                if guided and name=='present' and args.get('invitation') and 'channel' in (args.get('asked_for') or []):
                    if delivery.get('single_delivery'):
                        return dict(status='not_applicable',reason='duplicate_contact_question',
                                    state_changed=False,retryable=True,displayed=False,
                                    correction='The invitation already tags the contact question. Omit channel from asked_for.')
                    return {'status':'not_applicable','reason':'duplicate_contact_question',
                            'state_changed':False,'retryable':True,
                            'correction':'Nothing shown. Choose one action. For an invitation, supply the offer only '
                                         'and its invitation ID. It adds and records the contact question. '
                                         'For an ordinary reply leave the invitation out.'}
                questions=[line['ask_for'] for line in lines if line.get('ask_for')]
                if questions and (len(questions)>1 or args.get('follow_up') or args.get('invitation')):
                    return {'status':'not_applicable','reason':'multiple_closing_questions',
                            'correction':'Nothing shown. Keep a single question or invitation.'}
                if questions and args.get('asked_for') and args['asked_for']!=questions:
                    return {'status':'not_applicable','reason':'question_tag_mismatch',
                            'correction':'Nothing shown. The question field already records its topic. Omit asked_for.'}
                result=question_error(db,session,args.get('answer_to'),ids)
            if result is None:
                payload={k:v for k,v in args.items() if k not in ('answer_to','remaining','commitment','other_commitments','asked_for')}
                if name=='present' and (args.get('calendar_source_id') or args.get('local_span')):
                    payload['calendar_questions']=args.get('asked_for',[])
                from beta.locale_resources import MissingTranslation, language_gap
                try:
                    result = self._write(name, payload)
                except MissingTranslation as exc:
                    result = language_gap(args['display_language'], exc.key)
            if name=='present' and result.get('status')=='success' and not result.get('already_presented'):
                if verification:
                    from beta.verification_delivery import attach_receipt
                    result = attach_receipt(db, session, self.snapshot, args, verification, result)
                record_reply(db,session,args,result.get('message_id') or result.get('presentation_id'),guided=guided)
                if delivery.get('self_service') and result.get('message_id') and args.get('display_language'):
                    from beta.advisor_delivery import edition
                    message=db.get(Record,result['message_id'])
                    if message and message.owner==session.id and message.kind=='message':
                        message.payload={**message.payload,'reply_locale':edition(self.snapshot['config'],session.payload['mode'],args),
                            **({'scheduled_service':True} if origin and origin.kind=='followup' else {})}
        binding={}
        if (name=='calculate_dates' and result.get('status')=='success' and
                (result.get('operation')=='transit_estimate' or
                 (result.get('operation') in ('difference','shift','local_itinerary') and result.get('inclusive_calendar_days')))):
            from beta.source_reply import calendar_binding
            binding={'calendar_binding':calendar_binding(db,session)}
            result={**result,'calendar_record_id':call_id}
        if name=='quote' and 'quote_kind' in result:
            from beta.quote_presentation import pricing_context
            binding={'quote_binding':{'source_revision':session.revision,'pricing_context':pricing_context(db,session)}}
            result={**result,'quote_record_id':call_id}
        # A validated business outcome can need its method most when no answer
        # exists yet (for example a missing tariff). This is not successful
        # execution evidence and never promotes tool text into instructions.
        method_eligible = permitted and result.get('reason') != 'tool_permission_denied' and result.get('status') in {
            'success','insufficient_data','needs_customer_confirmation','conflict','not_applicable'}
        put(db, 'tool', {'name':name,'arguments':arguments,'result':result,'release_digest':self.snapshot['digest'],
                        'method_eligible':method_eligible,**binding},owner=session.id,id=call_id)
        return result

    def _write(self, name, args):
        delivery=self.snapshot['config'].get('delivery_choices') or {}
        db, session = self.db, self.session
        # Most receipts, waits and sourced field corrections have no
        # product dependency. No service is cached across writes.
        from functools import cache

        @cache
        def service():
            return CatalogService(self.snapshot['catalog'],mode=session.payload['mode'])

        if name == 'update_trip':
            trip = db.scalar(select(Record).where(Record.id == session.payload['trip_id'], Record.kind == 'trip').with_for_update())
            if not trip: raise ValueError('Missing trip')
            source = db.get(Record, args['source_id'])
            if not source or source.kind != 'message' or source.owner != session.id or source.payload.get('role') != 'user':
                raise InvalidCustomerSource()
            if source.payload.get('guest_image'):
                raise ValueError('An unparsed attachment cannot establish a travel fact')
            if args['quote'] not in source.payload['content']: raise SourceExcerptMismatch(source)
            if (delivery.get('single_delivery') and delivery.get('self_service')
                    and args['field'] in ('party_size','composition') and args['state'] in ('known','inferred')):
                from beta.reception_entry import entry_label_evidence
                if entry_label_evidence(self.snapshot,session,source,args['quote']):
                    return dict(status='insufficient_data',reason='party_evidence_is_entry_label',
                                state_changed=False,retryable=True,
                                correction='The cited text is a configured product label. Keep party size open '
                                           'unless the guest separately states their own number. '
                                           'Conditional fares remain available without guessing it.')
            grouped = args['field'] in GROUPED_TRIP_FIELDS
            value = args['date_choices'] if args.get('date_choices') is not None else args['value']
            if args.get('duration_details') is not None:
                value=args['duration_details']
            # Evidence is for this update only. A previous departure point,
            # or a translated guess, cannot establish a new return endpoint.
            uncertain_endpoint = (args['field']=='dates' and value
                                  and (value.get('meaning')=='return' or value.get('relation')=='not_after')
                                  and value.get('place') and value['place'] not in args['quote'])
            if uncertain_endpoint:
                # A deadline remains useful even if the proposed location was
                # inferred. Keep the original proposal in the tool trace only.
                value={**value,'place':''}
                if value.get('meaning')!='return':
                    value['meaning']='unspecified'
            if args['state'] == 'known':
                if args['field'] == 'party_size':
                    if isinstance(value,dict):
                        value = CountRange.model_validate(value).model_dump()
                    elif type(value) is not int or not 1 <= value <= 365:
                        raise ValueError('Known counts require an integer or explicit min/max bounds')
                if args['field'] == 'budget' and (not isinstance(value,dict) or set(value) != {'amount','currency','unit'}):
                    raise ValueError('Budget needs amount, currency and unit')
                if args['field'] == 'selected_route' and (value not in service().entities or service().entities[value]['kind'] != 'route'):
                    raise ValueError('Selected route must be a published route')
            old = trip.payload.get(args['field'], {})
            if grouped: old = old.get(args['topic'], {})
            for evidence in old.get('evidence', []):
                old_source = db.get(Record, evidence['source_id'])
                if old_source and event_time(old_source) > event_time(source):
                    raise ValueError('Older evidence cannot overwrite newer needs')
            if 'replaces_event_id' in args:
                from beta.connection_review import event_collision
                collision = event_collision(args,old,value)
                if collision:
                    return collision
            review_dates = (args['field']=='dates' and delivery.get('single_delivery')
                            and delivery.get('self_service'))
            if review_dates:
                from beta.timing_check import date_update_review
                if issue := date_update_review(db,session,args,source,old,value):
                    return issue
            evidence=[Evidence(source_id=source.id,source_kind='customer_event',quote=args['quote'])]
            if args.get('party_composition') is not None:
                from beta.party_composition import merge_party
                previous=old.get('value') if old.get('state')==args['state'] else None
                value=merge_party(previous,args['party_composition'])
                if previous:
                    evidence=[*(Evidence.model_validate(e) for e in old.get('evidence',[])),*evidence]
            claim = Claim(value=value, state=args['state'], evidence=evidence,
                          updated_event_revision=session.revision).model_dump(mode='json')
            updated = {**trip.payload,args['field']:({**trip.payload.get(args['field'],{}),args['topic']:claim} if grouped else claim)}
            if args['field']=='concerns':
                from beta.consultation import question_change
                if args['concern_product'] and service().entities.get(args['concern_product'],{}).get('kind')!='route':
                    raise ValueError('Unknown product for this concern')
                if args['state']=='known':
                    question_change(db,session,updated,args,source)
            TripNeeds.model_validate(updated)
            put(db,'need_change',{'trip_id':trip.id,'field':args['field'],'topic':args['topic'],'before':old,'after':claim},owner=session.id)
            trip.payload=updated; trip.revision+=1
            result={'status':'success','claim':claim}
            if review_dates:
                from beta.timing_check import timing_review
                if pending := timing_review(db,session,trip):
                    result['timing_review']=pending
            if args['field'] in ('dates','party_size','composition','selected_route','duration','service_mode') and (
                    old.get('value')!=value or old.get('state')!=claim['state']):
                from beta.consultation import rows
                for task in rows(db,session.id,'deliverable'):
                    if (task.payload.get('purpose')=='verify_request' and task.payload.get('source_id')!=source.id
                            and task.payload.get('status') in ('checking','claimed','pending')):
                        task.payload={**task.payload,'status':'needs_review','review_source':source.id,'last_event':None}
                        task.revision+=1
            if args['field']=='concerns' and args['state']=='known' and not args['feedback']:
                result['answer_to_if_addressed']=args['topic']
                if args['request_review']:
                    from beta.consultation import desk_request
                    result['desk_request']=desk_request(db,session,source,args['topic'],args['quote'])
            if uncertain_endpoint:
                result['missing']=['return_endpoint_in_latest_source' if value['meaning']=='return'
                                   else 'deadline_endpoint_in_latest_source']
                result['scope']='Deadline saved. Endpoint left open. Use the exact place as spoken in the corrected clause, or leave it unknown.'
            return result
        if name == 'update_communication':
            source = db.get(Record, args['source_id'])
            if not source or source.kind != 'message' or source.owner != session.id or source.payload.get('role') != 'user':
                raise InvalidCustomerSource()
            if source.payload.get('guest_image'):
                raise ValueError('Use the guest words for contact preferences, not an attachment marker')
            if args['quote'] not in source.payload['content']:
                raise SourceExcerptMismatch(source)
            state = CommunicationState.model_validate(session.payload.get('communication', {})).model_dump(mode='json')
            old = state[args['field']]
            if old.get('value')=='declined' and args['value']!='declined':
                if args['value']!='allowed' or any(e['source_id']==source.id for e in old['evidence']):
                    raise ValueError('Only later explicit customer permission can replace a refusal')
            for evidence in old['evidence']:
                old_source = db.get(Record, evidence['source_id'])
                if old_source and event_time(old_source) > event_time(source):
                    raise ValueError('Older evidence cannot overwrite newer communication state')
            claim = Claim(value=args['value'], state='known', evidence=[Evidence(source_id=source.id,
                source_kind='customer_event', quote=args['quote'])], updated_event_revision=session.revision).model_dump(mode='json')
            state[args['field']] = claim
            session.payload = {**session.payload, 'communication': state}
            put(db, 'communication_change', {'field':args['field'], 'before':old, 'after':claim}, owner=session.id)
            for pending in db.scalars(select(Job).where(Job.owner == session.id, Job.kind == 'followup',
                                                        Job.status.in_(['waiting_response', 'scheduled', 'queued', 'running', 'evaluation_pending']))):
                reason = followup_block_reason(session.payload, pending.payload['purpose'],self.snapshot['config']['policy'])
                if reason:
                    from beta.followup_schedule import cancel
                    cancel(db,pending,reason)
            result={'status':'success','claim':claim}
            if args['field']=='contact_status' and args['value']=='provided':
                from beta.consultation import desk_request
                result['desk_request']=desk_request(db,session,source,'','',contact=True)
            return result
        if name == 'present':
            from beta.locale_resources import available, language_gap
            from beta.locale_rendering import extra_pack, message as translated
            pack=None
            lang=args['display_language']
            requested_script=args.get('chinese_script')
            if self.snapshot['config'].get('locale_resources'):
                lang=args['display_language']
                rendered=args['kind'] in ('introduction','reply','quote','work_status','contact_receipt')
                if lang or rendered or args.get('invitation'):
                    if not available(self.snapshot['config'],lang,session.payload['mode'],
                                     session.payload.get('market',''),args['ids']):
                        return language_gap(lang,'locale_scope' if lang else 'display_language')
                    pack=extra_pack(self.snapshot['config'],lang)
                    if pack and args['kind'] in ('itinerary','comparison','recommendation'):
                        return language_gap(lang,'original_catalogue_card')
            if self.snapshot['config'].get('delivery_choices'):
                from beta.advisor_delivery import contact_action
                error=contact_action(self.snapshot['config'],session.payload['mode'],args)
                if error:
                    return error
                if args.get('chinese_script') is None or args['kind'] not in ('reply','contact_receipt','work_status'):
                    args.pop('chinese_script',None)
            work_id=args.pop('work_id')
            if args['kind']=='contact_receipt':
                from beta.consultation import rows
                from beta.source_reply import simplified
                latest=next(rows(db,session.id,'message'),None)
                claim=CommunicationState.model_validate(session.payload.get('communication',{})).contact_status
                if (not latest or latest.payload.get('role')!='user' or claim.value!='provided' or not claim.evidence
                        or claim.evidence[-1].source_id!=latest.id):
                    return dict(status='not_applicable',reason='no_new_contact_receipt')
                content=(translated(pack,'contact_receipt') if pack else
                         'Thanks, I’ve got it 😊' if args['display_language']=='en' else
                         '收到，记下啦😊' if simplified(self.snapshot,session.payload['mode'],args) else '收到，記下來囉😊')
                message=put(db,'message',dict(role='assistant',content=content,job_id=self.origin_job_id,
                    release_id=session.payload['release_id'],model=self.snapshot['config']['provider'],
                    completion_scope='ordinary',action='contact_receipt',contact_source_id=latest.id),owner=session.id)
                return dict(status='success',turn_complete=True,message_id=message.id,delivery_confirmed=False)
            if args['kind']=='work_status':
                from beta.consultation import render_work_status
                from beta.source_reply import simplified
                rendered=render_work_status(db,session,work_id,args['display_language'],
                                            hans=simplified(self.snapshot,session.payload['mode'],args))
                if not rendered:
                    return {'status':'not_applicable','reason':'no_open_task_in_current_release'}
                content,receipt=rendered
                if pack:
                    content=translated(pack,'work_'+receipt['stage'])
                message=put(db,'message',dict(role='assistant',content=content,job_id=self.origin_job_id,
                    release_id=session.payload['release_id'],model=self.snapshot['config']['provider'],
                    completion_scope='ordinary',action='work_status',work_receipt=receipt,rendered_language=args['display_language']),owner=session.id)
                return dict(status='success',turn_complete=True,message_id=message.id,
                            work_receipt=receipt,delivery_confirmed=False)
            if args['kind']!='reply':
                args.pop('follow_up',None)
                if args['kind']!='consultation':
                    args.pop('invitation',None)
                args.pop('calendar_source_id',None)
                args.pop('timing_requirements_only',None)
                args.pop('local_span',None)
                args.pop('reply_fields',None)
            if args['kind']=='consultation':
                ids=list(dict.fromkeys(args['ids']))
                if ids:
                    from beta.scoped_rules import permission_denied
                    mode=session.payload['mode']
                    if ('read_catalog' not in self.snapshot['config']['tools']
                            or permission_denied(self.snapshot,'read_catalog',ids,mode)
                            or any(service().entities.get(i,{}).get('kind')!='route' for i in ids)):
                        return {'status':'not_applicable','reason':'unavailable_discussion_route',
                                'correction':'Reference only visible routes in this reply, or omit ids for general help.'}
                if args.get('invitation'):
                    if not self.snapshot['config'].get('consultation_closing'):
                        return {'status':'not_applicable','reason':'consultation_closing_unavailable',
                                'correction':'Nothing displayed. Retry the answer without invitation.'}
                    from beta.communication import first_invitation_error, present_invitation
                    error=first_invitation_error(db,session,self.snapshot['config'],self.origin_job_id)
                    if error:
                        return error
                    text=args['customer_message']
                    if not args.get('contact_choice'):
                        text+='\n'+args['invitation']
                    return present_invitation(db,session,self.snapshot,text,self.origin_job_id,
                                              discussed_route_ids=ids,choice=args.get('contact_choice'))
                receipt={}
                if args.get('attached_quote'):
                    from beta.quote_presentation import present_quote
                    card=present_quote(db,session,self.snapshot,service(),{
                        'quote_source_id':args['attached_quote'],'ids':ids,'display_language':lang,
                    },self.origin_job_id)
                    if card.get('status')!='success' or card.get('already_presented'):
                        return dict(status='not_applicable',reason=card.get('reason','quote_already_shown'),
                                    state_changed=False,displayed=False,retryable=True,
                                    correction=card.get('correction') or
                                    'No new display or reply. Use the earlier card and answer without attaching it again.')
                    receipt={'quote_source_id':card['quote_source_id'],'presentation_id':card['presentation_id'],
                             'product_id':card['product_id'],'source_revision':session.revision,
                             'release_digest':self.snapshot['digest'],'display_language':lang}
                reply=put(db,'message',{'role':'assistant','content':args['customer_message'],'job_id':self.origin_job_id,
                    'release_id':session.payload['release_id'],'model':self.snapshot['config']['provider'],
                    'completion_scope':'ordinary','action':'consultation',
                    **({'source_receipt':receipt} if receipt else {}),
                    **({'discussed_route_ids':ids} if ids else {})},owner=session.id)
                return {'status':'success','message_id':reply.id,'turn_complete':True,'delivery_confirmed':False,
                        **receipt}
            if args['kind']=='contact_invitation':
                from beta.communication import present_invitation
                return present_invitation(db,session,self.snapshot,args['customer_message'],self.origin_job_id)
            if args['kind']=='reply':
                from beta.source_reply import present_reply
                return present_reply(db,session,self.snapshot,service(),args,self.origin_job_id)
            args.pop('customer_message','')
            if args['kind']=='quote':
                from beta.quote_presentation import present_quote
                return present_quote(db,session,self.snapshot,service(),args,self.origin_job_id)
            args.pop('quote_source_id','')
            if args['kind']!='introduction':
                args.pop('display_language')
            introduction_limit=args.pop('introduction_limit',None)
            variant=args.pop('introduction_variant','full')
            repeat_source=args.pop('repeat_source_id','');repeat_reason=args.pop('repeat_reason','')
            if repeat_source or repeat_reason:
                source=db.get(Record,repeat_source)
                if args['kind']!='introduction' or not repeat_reason.strip() or not source or source.kind!='message' or source.owner!=session.id or source.payload.get('role')!='user':
                    raise ValueError('Repeat requires a customer message in this conversation and a reason')
            if section:=args.pop('detail_key',None):
                from beta.advisor_service import show
                from beta.scoped_rules import permission_denied
                if permission_denied(self.snapshot,'read_catalog',args['ids'],session.payload['mode']):
                    return dict(status='not_applicable',reason='tool_permission_denied')
                if group := self.snapshot['config'].get('service_groups',{}).get(section):
                    from beta.service_groups import show as show_group
                    task = db.get(Job,self.origin_job_id) if self.origin_job_id else None
                    if task and task.kind=='followup':
                        return dict(status='not_applicable',reason='guest_request_only',displayed=False)
                    mode = session.payload['mode']
                    market = session.payload.get('market','')
                    profile = self.snapshot['config']['modes'][mode]
                    style = profile.get('markets',{}).get(market,{})
                    spelling = requested_script or style.get('chinese_script') or profile.get('chinese_script')
                    result=show_group(service(),args['ids'][0],lang,section,group,market,spelling)
                else:
                    result=show(service(),args['ids'][0],lang,section,self.snapshot['config']['delivery_choices'].get('sections'))
                if result.get('status')=='success':
                    if requested_script:
                        # A preference cannot change the approved source text, media or dedup key.
                        result['requested_script']=requested_script
                        result['copy_form']='original_reviewed'
                    for prev in db.scalars(select(Record).where(Record.kind=='presentation',Record.owner==session.id)):
                        if (prev.payload.get('release_id')!=session.payload['release_id']
                                or prev.payload.get('source_revision')!=session.revision):
                            continue
                        prior=prev.payload.get('detail') or {}
                        if group:
                            # Translations share the same approved passages and photos.
                            if (prior.get('key')!=section or prior.get('version')!=group['basis']
                                    or not any(c.get('id')==group['product_id'] for c in prev.payload.get('cards') or [])):
                                continue
                            if prior.get('locale')!=result['detail']['locale']:
                                return dict(status='not_applicable',reason='group_already_presented_this_turn',
                                            already_presented=True,kind='recommendation',cards=[],displayed=False,
                                            previous_locale=prior.get('locale'),
                                            correction='No new display or translation. Continue without repeating this group.')
                        elif prior!=result['detail']:
                            continue
                        return dict(status='success',already_presented=True,kind='recommendation',cards=[])
            else:
                result=service().present(**args)
            result={**result,'source_as_of':service().today.isoformat()}
            if result['status']!='success':return result
            if self.origin_job_id and result.get('cards'):
                from beta.consultation import prior_display
                task=db.get(Job,self.origin_job_id)
                if task and task.kind=='followup' and prior_display(db,session,result):
                    return {'status':'success','kind':args['kind'],'already_presented':True,'cards':[],
                            'reason':'same_catalogue_display_in_silence','correction':'No new display. Choose a new contribution or wait.'}
            if args['kind']=='introduction' and result['status']=='success':
                previous=db.scalars(select(Record).where(Record.kind=='presentation',Record.owner==session.id)).all()
                matches=[r for r in previous if r.payload.get('kind')=='introduction'
                            and r.payload.get('package_id')==result['package_id']
                            and r.payload.get('package_version')==result['package_version']
                            and r.payload.get('repeat_source_id','')==repeat_source
                            and r.payload.get('release_id')==session.payload['release_id']]
                from beta.reception_entry import introduction_slice
                result=introduction_slice(result,self.snapshot['config'],session.payload['release_id'],
                                          previous,matches,variant,introduction_limit)
                if result.get('already_presented') or result['status']!='success':
                    return result
                result={**result,'execution_state':'recorded_for_rehearsal',
                        'repeat_source_id':repeat_source,'repeat_reason':repeat_reason,
                        'delivery_confirmed':False}
            receipt=put(db,'presentation',{**result,'release_id':session.payload['release_id'],'source_revision':session.revision},owner=session.id)
            return {**result,'presentation_id':receipt.id}
        if name in ('revise_plan','check_plan'):
            trip=db.get(Record,session.payload['trip_id'])
            if not trip or trip.kind!='trip':raise ValueError('Missing trip')
            plan = db.get(Record,args['plan_id']) if args['plan_id'] else None
            if plan and (plan.kind != 'travel_plan' or plan.owner != session.id): raise ValueError('Plan outside conversation')
            if args['plan_id'] and not plan: raise ValueError('Unknown plan')
            if name == 'check_plan':
                if not plan: return {'status':'insufficient_data','missing':['plan']}
                result=service().check_plan(plan.payload,args['holiday_days'])
                changes=plan_need_changes(plan.payload,trip)
                return {**result,'customer_conditions':changes,
                        'needs_reassessment':any(c['status']!='unchanged' for c in changes),
                        'condition_coverage':'Only explicitly bound needs compared. Unchanged data does not verify itinerary suitability.'}
            if plan: db.refresh(plan,with_for_update=True)
            version = plan.payload['version'] if plan else 0
            if version != args['expected_version']: raise ValueError('Plan version changed')
            if (args['operation'] == 'create') != (plan is None): raise ValueError('Create requires a new plan; edits require an existing plan')
            for id in args['module_ids']:
                if id not in service().entities or service().entities[id]['kind'] != 'module': raise ValueError('Unknown approved module')
            items = list(plan.payload['items']) if plan else []
            replacement = [PlanItem(module_id=id).model_dump() for id in args['module_ids']]
            position = args['position']
            if args['operation'] == 'create': items = replacement
            elif args['operation'] == 'insert':
                if position > len(items): raise ValueError('Position beyond plan')
                items[position:position] = replacement
            elif args['operation'] in ('replace','remove'):
                if position >= len(items): raise ValueError('Position beyond plan')
                if args['operation'] == 'remove' and replacement: raise ValueError('Remove does not accept replacement modules')
                items[position:position+1] = replacement
            if not items: raise ValueError('Reference plan must contain at least one module')
            id = plan.id if plan else uid()
            assumptions = args['assumptions']
            if assumptions is None:
                assumptions = list(plan.payload['assumptions']) if plan else []
            constraints = dict(plan.payload['constraints']) if plan else {}
            for ref in args['bind_needs']:
                claim=recorded_need(trip,ref)
                key=ref['field']+(':'+ref['topic'] if ref['topic'] else '')
                if not claim.evidence:
                    return {'status':'insufficient_data','missing':['recorded_need:'+key]}
                for evidence in claim.evidence:
                    source=db.get(Record,evidence.source_id)
                    if (evidence.source_kind!='customer_event' or not source or source.kind!='message'
                            or source.owner!=session.id or source.payload.get('role')!='user'
                            or not evidence.quote or evidence.quote not in source.payload['content']):
                        raise ValueError('Plan needs require customer evidence from this conversation')
                constraints[key]=claim.model_dump(mode='json')
            unconfirmed = list(plan.payload['unconfirmed']) if plan else []
            unconfirmed = list(dict.fromkeys([*unconfirmed,'inventory and final price not confirmed']))
            value = TravelPlan(id=id,trip_id=session.payload['trip_id'],version=version+1,source_event_revision=session.revision,
                               items=items,constraints=constraints,assumptions=assumptions,
                               unconfirmed=unconfirmed).model_dump(mode='json')
            if plan:
                put(db,'plan_history',plan.payload,owner=session.id)
                plan.payload=value; plan.revision+=1
            else: put(db,'travel_plan',value,owner=session.id,id=id)
            return {'status':'success','plan':value}
        if name == 'schedule_followup':
            from beta.followup_schedule import arrange
            return arrange(db,session,self.snapshot,args,self.origin_job_id)
        if name == 'handoff':
            from beta.consultation import handoff_evidence
            proof=handoff_evidence(db,session,self.snapshot,args)
            if not proof:
                return dict(status='not_applicable',reason='no_current_transfer_authority',
                            correction='Stay here. For a check use concerns request_review. For contact details record contact_status.')
            session.payload={**session.payload,'handoff':args['reason'],'followup':None,'handoff_evidence':proof}
            from beta.consultation import transfer
            from beta.human_control import ACTIVE
            transfer(db,session)
            for task in db.scalars(select(Job).where(Job.owner==session.id,Job.kind=='followup',Job.status.in_(ACTIVE))):
                if task.id!=self.origin_job_id:
                    task.status='cancelled'
                    task.result={'sent':False,'reason':'advisor_control'}
            return {'status':'success','rehearsal_only':True,'reason':args['reason']}
        if name == 'wait':
            origin=db.get(Job,self.origin_job_id) if self.origin_job_id else None
            review=origin and (origin.kind=='followup' or origin.payload.get('trigger')=='advisor_supplement')
            if not review:
                from beta.consultation import rows
                messages=rows(db,session.id,'message')
                latest=next(messages,None)
                previous=next((m for m in messages if m.payload.get('role')=='assistant'),None)
                if (not latest or latest.payload.get('role')!='user' or latest.payload.get('guest_image')
                        or not previous or previous.id!=args['close_after_reply_id']):
                    return dict(status='not_applicable',reason='no_matching_prior_reply',
                                correction='Answer the guest. Only a redundant closing may reference advisor_side.last_reply_id.')
            if args['acknowledgement'] is not None:
                from beta.scoped_rules import permission_denied
                mode=session.payload['mode']
                if review or 'present' not in self.snapshot['config']['tools'] or permission_denied(self.snapshot,'present',[],mode):
                    return dict(status='not_applicable',reason='inbound_reaction_only')
                reaction=args['acknowledgement']
                if 'choice' in reaction:
                    closing=self.snapshot['config']['delivery_choices']['closings'][reaction['choice']]
                    reaction={'text':closing[reaction['locale']],'language':reaction['locale'].replace('_','-'),
                              'choice':reaction['choice']}
                message=put(db,'message',dict(role='assistant',content=reaction['text'],
                    reaction_language=reaction['language'],
                    **({'social_choice':reaction['choice']} if 'choice' in reaction else {}),
                    job_id=self.origin_job_id,release_id=session.payload['release_id'],
                    model=self.snapshot['config']['provider'],completion_scope='ordinary',
                    action='acknowledgement',in_reply_to=latest.id),owner=session.id)
                return dict(status='success',reason=args['reason'],turn_complete=True,
                            message_id=message.id,delivery_confirmed=False)
            return {'status':'success','wait':True,'reason':args['reason']}
        raise ValueError('Unknown action')
