"""Compose guest-visible facts from owned records in the same transaction as their receipts."""
from datetime import date

from beta.db import Job, Record, put
from beta.config import digest
from beta.quote_presentation import present_quote
from beta.scoped_rules import permission_denied
from beta.locale_rendering import calendar, extra_pack, message, stay, term


def simplified(snapshot, mode, args=None):
    if (args or {}).get('chinese_script') in ('Hans','Hant'):
        return args['chinese_script']=='Hans'
    return (snapshot or {}).get('config',{}).get('modes',{}).get(mode,{}).get('chinese_script')=='Hans'


def _fare_notice_text(days, en, hans):
    if en:
        unit = 'day' if days == 1 else 'days'
        return f'This rate applies at least {days} {unit} before departure. Closer dates need a separate quote.'
    return (f'此团费限提前至少 {days} 天，临近出发另核价。' if hans else
            f'此團費限提前至少 {days} 天，臨近出發另核價。')


def fare_text(quote, en, hans=False):
    from beta.sales_quote_options import comparison_text
    if comparison := comparison_text(quote, en, hans):
        return comparison
    # Only summarize simple adult bands. Show the applicable fare notice in chat
    # too. The unabridged card keeps the full eligibility and calculation.
    rows = [row for key in ('offers','references','conditional_offers','conditional_references')
            for row in quote.get(key, [])]
    if not rows:
        check=quote.get('departure_check') or {}
        if (check.get('status')=='success' and check.get('evidence') and check.get('departure')
                and any(match.get('field')=='unavailable_ranges' for match in check.get('matches',[]))):
            day=check['departure']
            return (f'This tour does not operate on {day}.' if en else
                    f'这条线路 {day} 不开团。' if hans else f'這條行程 {day} 不開團。')
        if 'child_price' in quote.get('missing',[]):
            return ('I still need to check the child fare. I can’t assume the adult fare applies.' if en else
                    '孩子的费用还需要单独确认，不能直接按成人价算。' if hans else
                    '孩子的費用還要另外確認，不能直接按成人價算喔。')
        if 'applicable_recorded_price_band' in quote.get('missing',[]):
            return ('I don’t have a matching fare for this trip. The price needs a separate check.' if en else
                    '这个行程目前没有能直接套用的团费，需要单独核价。' if hans else
                    '這趟目前沒有能直接套用的團費，需要另外核價喔。')
        return ('I still need to confirm the fare.' if en else
                '团费还需要确认。' if hans else '團費還需要確認喔。')
    detail = 'Please see the fare details and applicable conditions on the attached card.' if en else '各項費用和適用條件，幫您列在報價明細裡了。'
    groups = {'shared':('拼團','shared tour'), 'private':('包團','private tour')}
    if hans and not en:
        detail='各项费用和适用条件，帮您列在报价明细里了。'
        groups={'shared':('拼团','shared tour'), 'private':('包团','private tour')}
    if (quote.get('party_context') or {}).get('query_scope') == 'reference':
        return ('The card is a separate example. It does not price your party or any of its members.' if en else
                '明细是另一种人数安排的试算，您这组的团费和个人费用还需单独核对。' if hans else
                '明細是另一種人數安排的試算，您這組的團費和個人費用還需單獨核對。')
    guide = quote.get('fare_guide_language') or {}
    if guide.get('evidence') and guide.get('value')=='Mandarin':
        note = ('Mandarin guide only. English or bilingual guiding needs a separate quote.' if en else
                '限中文导游，英文或双语导游另核。' if hans else '限中文導遊，英文或雙語導遊另核。')
        detail = note + (' ' if en else '') + detail
    else:
        note = ''
    lines = []
    notices = []
    for row in rows:
        conditions = row.get('applies_when') or {}
        group = row.get('group_type')
        lo, hi = row.get('party_min'), row.get('party_max')
        dates = row.get('eligible_departure_dates')
        exact = row.get('departure')
        if (dates is not None or exact or (row.get('valid_from') and row.get('valid_until'))) and row.get('children') == 0 and row.get('party_size'):
            # A confirmed query headcount is narrower than the tariff band.
            lo = hi = row['party_size']
            children = 0
        else:
            children = conditions.get('children')
            # Narrow the adult-only example to the recorded bounds without
            # asserting that children or actual party composition are known.
            context = quote.get('party_context') or {}
            count = (context.get('bound_counts') or {}).get('party_size')
            bounds = quote.get('query_party_bounds') or context.get('party_bounds') or {}
            if lo and hi:
                lo, hi = max(lo, count or bounds.get('min') or lo), min(hi, count or bounds.get('max') or hi)
                if lo > hi:
                    return detail
        if (group not in groups or row.get('unit')!='person' or not lo or not hi or
                children!=0 or not row.get('currency') or not row.get('amount')):
            return detail
        # Use this fare's own rule, never an operating date or permit deadline.
        notice = (row.get('eligibility') or {}).get('minimum_notice_days', 0)
        calculated = (row.get('notice_calculation') or {}).get('minimum_notice_days', notice)
        if type(notice) is not int or notice < 0 or calculated != notice:
            return detail
        notices.append(notice)
        prefix = ''
        if dates is not None:
            if not dates:
                return detail
            if len(dates)>12:
                interval = f'{dates[0]} – {dates[-1]}'
                prefix = (f'{len(dates)} matching dates within {interval}, departures unconfirmed' if en else
                          f'{interval} 内有{len(dates)}个匹配日期，成团待确认' if hans else
                          f'{interval} 內有{len(dates)}個符合日期，成團待確認') + ' · '
            else:
                prefix = (', ' if en else '、').join(dates)+' · '
        elif exact:
            prefix = str(exact)+' · '
        elif row.get('valid_from') and row.get('valid_until'):
            interval = f"{row['valid_from']} – {row['valid_until']}"
            prefix = (f'Fare period {interval}, dates to check' if en else
                      f'价格适用期 {interval}，团期待核' if hans else f'價格適用期 {interval}，團期待核') + ' · '
        size = str(lo) if lo==hi else f'{lo}–{hi}'
        price = f"{row['currency']} {row['amount']}"
        lines.append(prefix + (f"{size} adult{'s' if hi!=1 else ''}, {groups[group][1]} — {price} per person"
                     if en else f'{size} 位成人{groups[group][0]}，每位 {price}'))
    if len(lines)>3 or len(set(lines))!=len(lines):
        return detail
    if any(notices):
        if len(set(notices)) == 1:
            lines.append(_fare_notice_text(notices[0], en, hans))
        else:
            lines = [line + ' · ' + _fare_notice_text(days, en, hans) if days else line
                     for line, days in zip(lines, notices, strict=True)]
    if note:
        lines.insert(0,note)
    heading = ('For eligible departures, the indicative fare is' if en else
               '适用团期的参考团费是' if hans else '適用團期的參考團費是')
    tail = ('See the card for conditions.' if en else '适用条件请看明细。' if hans else '適用條件請看明細喔。')
    return '\n'.join([heading, *lines]) + ('\n' if en or any(notices) else '，') + tail


def approved_coverage(config,mode,product,lang):
    # The publicly visible value, all qualifiers and their sources must still
    # match the reviewed release. A partial or ambiguous match is not a grant.
    entries = {}
    for key in ('included','excluded'):
        facts = [f for f in product.get('facts',[]) if f.get('key')==key]
        if len(facts)!=1 or not isinstance(facts[0].get('value'),str):
            continue
        fact=facts[0]
        expected=dict(mode=mode,product_id=product['id'],language=lang,
                      fact_id=fact['id'],public_digest=digest(fact))
        if expected in config.get('direct_text_approvals',[]):
            entries[key]=fact
    return entries


def coverage_line(key, fact, language, hans=False):
    if hans and language=='zh':
        return {'included':'团费包含','excluded':'团费未含'}[key]+' '+fact['value']
    label={'included':('團費包含','Included'),'excluded':('團費未含','Excluded')}[key][int(language=='en')]
    return f"{label} {fact['value']}"


def stay_text(sequence, en, hans=False):
    missing = sequence.get('unknown_overnight_after_days')
    if missing:
        nights = ', '.join(map(str, missing))
        if hans and not en:
            return f'第 {nights} 晚的住宿地点还要核实，确认后才知道要换几次酒店。'
        return (f'I still need to check nights {nights} before I can say how often you would change hotels.'
                if en else f'第 {nights} 晚的住宿地點還要核實，確認後才知道整趟要換幾次飯店。')
    changes = sequence.get('reference_label_changes')
    if changes is None:
        return None
    spans=sequence.get('consecutive_reference_stays',[])
    intervals=', '.join(f"{row['first_night']}–{row['last_night']}" for row in spans)
    if hans and not en:
        same=f'参考行程中，第 {intervals} 晚连续列在同一住宿地点。' if intervals else ''
        return same+f'住宿地点的名称有 {changes} 次变化。实际酒店和搬行李的次数还要确认。'
    same=''
    if intervals:
        same=(f'Consecutive nights at the same listed location: {intervals}. '
              if en else f'參考行程中，第 {intervals} 晚連續列在同一住宿地點。')
    return same + (f'The overnight locations listed in the sample itinerary change {changes} time'
            + ('s' if changes != 1 else '') + '. The actual hotels and number of moves still need confirmation.'
            if en else f'逐晚對照參考行程，住宿地點的名稱有 {changes} 次變化。實際飯店和要搬幾次行李，還要再確認。')


def repeated_scheduled_fields(db, session, job_id, receipt):
    '''Compare only committed, same-language evidence in the current conversation.'''
    task = db.get(Job, job_id) if job_id else None
    if not task or task.kind != 'followup' or task.owner != session.id:
        return set()
    from beta.consultation import rows
    seen=set()
    for row in rows(db, session.id, 'message'):
        msg = row.payload
        if msg.get('role') != 'assistant' or msg.get('release_id') != session.payload['release_id']:
            continue
        prior = msg.get('source_receipt') or {}
        if all(prior.get(k) == receipt[k] for k in ('product_id', 'release_digest', 'display_language')):
            previous=prior.get('fields',{})
            seen.update(k for k,v in receipt['fields'].items() if k in previous and previous[k]==v)
    return seen


# Each of these fields renders a qualification, never a determined charge.
# Keep the same list for the wire contract and the executor.
UNCONFIRMED_CHARGES = ('tip', 'room_supplement')


def present_reply(db, session, snapshot, service, args, job_id):
    # A verified condition and a free preface can contradict each other.
    # Reject the entire combination before a quote, task or message is committed.
    delivery = snapshot['config'].get('delivery_choices') or {}
    answers = delivery.get('answers', {})
    fields = args.get('reply_fields', ())
    restricted = any(answers.get(key[7:], {}).get('fields_only')
                     for key in fields if key.startswith('answer.'))
    unconfirmed = delivery.get('single_delivery') and any(k in UNCONFIRMED_CHARGES for k in fields)
    if (args.get('related_advice') or args.get('follow_up')) and (restricted or unconfirmed):
        return dict(status='not_applicable', reason='reviewed_fields_only',
                    retryable=True, state_changed=False, displayed=False,
                    correction='Nothing sent. Combine approved reply_fields, including a clarification if needed, '
                               'without related_advice or follow_up. Preserve any requested quote. '
                               'Give conditional terms without assigning the guest to an unconfirmed category.')
    if ((snapshot['config'].get('delivery_choices') or {}).get('guided_delivery')
            and args.get('quote_source_id') and (args.get('related_advice') or args.get('follow_up'))):
        # Refuse the whole request before creating any card. Both successful
        # and incomplete comparisons must respect the same evidence boundary.
        from beta.quote_presentation import owned_calculation
        source=owned_calculation(db,session,snapshot,args['quote_source_id'])
        if source and source.payload['arguments'].get('compare_party_sizes'):
            return {'status':'not_applicable','reason':'comparison_needs_sourced_fields',
                    'state_changed':False,'retryable':True,
                    'correction':'Nothing shown. Use this quote_source_id with only relevant approved reply_fields. '
                                 'Amounts and differences are already calculated. Select fields for questions or '
                                 'later checks. For other concerns, show the quote card and then answer separately.'}
    if args.get('invitation'):
        # Check before creating a card. A denied invitation must leave the
        # unmodified quote available to answer the question alone.
        from beta.communication import first_invitation_error
        error=first_invitation_error(db,session,snapshot['config'],job_id,
                                     with_quote=bool(args.get('quote_source_id')))
        if error:
            return error
    if args.get('local_span'):
        from beta.catalog_actions import read_call
        mode=session.payload['mode']
        result=read_call(snapshot,'calculate_dates',args['local_span'],mode=mode)
        if result['status']!='success':
            return result
        receipt={'local_span':{'start':result['start'],'end':result['end'],
                               'local_days':result['inclusive_calendar_days']},
                 'release_digest':snapshot['digest'],'display_language':args['display_language'],
                 **calendar_binding(db,session)}
        return render_calendar(db,session,snapshot,args,job_id,result,receipt)
    if args['calendar_source_id'] and not args['reply_fields']:
        return calendar_reply(db,session,snapshot,args,job_id)
    mode = session.payload['mode']
    if not args['ids'] and args['reply_fields']==['local_start_needed']:
        from beta.advisor_delivery import dated_connection, edition
        trip = db.get(Record, session.payload['trip_id'])
        locale = edition(snapshot['config'], mode, args)
        line = dated_connection(trip.payload, locale, snapshot['config'])
        if not line:
            return {'status':'insufficient_data','reason':'answer_scope_unavailable',
                    'correction':'Recheck the guest duration and start. Nothing displayed.'}
        text, source = line
        receipt = {**calendar_binding(db, session), 'fields':{'local_start_needed':source},
                   'display_language':args['display_language'],'release_digest':snapshot['digest']}
        return commit_reply(db,session,snapshot,args,job_id,[text],receipt)
    product, = args['ids']
    if product not in service.entities:
        return {'status':'not_applicable','reason':'product_not_available'}
    if args['reply_fields'] and ('read_catalog' not in snapshot['config']['tools'] or
            permission_denied(snapshot,'read_catalog',[product],mode)):
        return {'status':'not_applicable','reason':'tool_permission_denied'}
    en = args['display_language']=='en'
    hans = not en and simplified(snapshot,mode,args)
    pack = extra_pack(snapshot['config'],args['display_language'])
    labels = {'start_place':('當地行程起點','Local tour starts in'), 'end_place':('當地行程終點','Local tour ends in'),
              'duration_days':('行程天數','Duration')}
    if hans:
        labels={'start_place':('当地行程起点',),'end_place':('当地行程终点',),'duration_days':('行程天数',)}
    lines, fields = [], {}
    terms = service.entities[product].get('financial_terms',[])
    coverage=approved_coverage(snapshot['config'],mode,service.entities[product],args['display_language'])
    for key in args['reply_fields']:
        if key.startswith('answer.') or key=='local_start_needed':
            from beta.advisor_delivery import answer_field
            trip=db.get(Record,session.payload['trip_id'])
            resolved=answer_field(snapshot['config'],mode,args,key,service.entities[product],trip.payload)
            if not resolved:
                return {'status':'insufficient_data','reason':'answer_scope_unavailable','field':key,
                        'correction':'Nothing displayed. Check the exact product, mode, source and trip facts.'}
            text,fields[key]=resolved
            lines.append(text)
            continue
        if key=='stay_pattern':
            itinerary=service.itinerary(product)
            sequence=itinerary['overnight_sequence']
            text=stay(pack,sequence) if pack else stay_text(sequence,en,hans)
            locations=(snapshot['config'].get('delivery_choices') or {}).get('stay_locations')
            if locations and not pack:
                from beta.advisor_service import overnight_text
                locale='en' if en else ('zh_hans' if hans else 'zh_hant')
                order=overnight_text(itinerary,locations,locale)
                if order:
                    text=order
            if not pack and not text and service.entities[product]['kind']=='route' and sequence.get('reason')=='overnight_span_unconfirmed':
                text=('I still need to check where you would stay each night before I can confirm '
                      'whether you can keep the same hotel.' if en else
                      '每晚住哪里还要核对，目前没法确定能否全程住同一家酒店。' if hans else
                      '每晚住哪裡還要再核對，我現在還不能確定能不能全程住同一家飯店。')
            if not text:
                return {'status':'insufficient_data','field':key,'reason':'overnight_span_unconfirmed',
                        'correction':'No complete daily schedule. Offer to check the lodging plan.'}
            fields[key]={'sequence':sequence,'public_digest':digest(itinerary),
                         'modules':[day['module_id'] for day in itinerary['days']]}
            lines.append(text)
            continue
        if key in ('included','excluded'):
            if key not in coverage:
                return {'status':'insufficient_data','reason':'no_approved_standalone_text','field':key,
                        'correction':'Read the qualified facts first. Use the applicable source card or explain the evidence in the guest language.'}
            fact=coverage[key]
            fields[key]={'fact_id':fact['id'],'public_digest':digest(fact)}
            lines.append(message(pack,key,text=fact['value']) if pack else
                         coverage_line(key,fact,args['display_language'],hans))
            continue
        if key in UNCONFIRMED_CHARGES:
            applicable = [t['id'] for t in terms if t['kind']==key]
            if key=='tip' and applicable:
                return {'status':'not_applicable','reason':'specific_terms_available',
                        'correction':'Check the dated financial_terms for the guest before describing the tipping policy.'}
            fields[key]={'term_ids':applicable,'amount_due':None}
            if pack:
                lines.append(message(pack,key))
            elif hans:
                lines.append('房差要看实际分房和适用条件，只看人数还不能确定是否要补。' if key=='room_supplement'
                             else '小费怎么算、是否必付、由谁收取，这几点还需要核实。')
            elif key=='room_supplement':
                lines.append('Headcount alone doesn’t tell us whether a single supplement applies. It depends on the room arrangement and the hotel’s terms.'
                             if en else '房差要看實際分房和適用條件，光看人數還不能確定要不要補喔。')
            else:
                lines.append('The tipping rate, whether it is required and who collects it still need checking.'
                             if en else '小費怎麼算、是否必付、由誰收取，這幾點還需要核實喔。')
            continue
        claim = service.entities[product].get(key) or {}
        if claim.get('state')!='known' or not claim.get('evidence') or not claim.get('value'):
            return {'status':'insufficient_data','reason':'missing_route_fact','field':key,
                    'correction':'Omit this field and explain what remains unconfirmed.'}
        fields[key] = claim['value']
        if pack:
            values={'days':claim['value']} if key=='duration_days' else {'place':term(pack,key,claim['value'])}
            lines.append(message(pack,key,**values))
            continue
        suffix = (' days' if en else ' 天') if key=='duration_days' else ''
        lines.append(f"{labels[key][int(en)]} {claim['value']}{suffix}")
    receipt = {'product_id':product,'fields':fields,'release_digest':snapshot['digest'],
               'source_revision':session.revision,'display_language':args['display_language']}
    duplicate=(repeated_scheduled_fields(db,session,job_id,receipt)
               if fields and not args['quote_source_id'] and not args.get('invitation')
               and not args['follow_up'].strip() else set())
    if duplicate and len(duplicate)<len(fields):
        return {'status':'not_applicable','reason':'partly_repeated_silent_update',
                'retry_fields':[k for k in fields if k not in duplicate],
                'correction':'Nothing shown. Choose only the new fields if useful, or wait.'}
    if duplicate:
        return {'status':'success','kind':'reply','turn_complete':False,'already_presented':True,
                'reason':'same_fields_in_silence','correction':'No new facts shown. Choose new value or wait.'}
    if args['calendar_source_id']:
        # A separate service question may use only the same approved product
        # rendering above. Nothing is committed until both sources validate.
        return calendar_reply(db,session,snapshot,args,job_id,other=(lines,receipt))
    if args['quote_source_id']:
        card = present_quote(db,session,snapshot,service,args,job_id)
        if card['status']!='success':
            return card
        if card.get('already_presented'):
            return {**card,'kind':'reply','turn_complete':False}
        lines.insert(0,card['localized_text'] if pack else fare_text(card['quotation'],en,hans))
        receipt.update(quote_source_id=args['quote_source_id'],presentation_id=card['presentation_id'])
    return commit_reply(db,session,snapshot,args,job_id,lines,receipt)


def calendar_binding(db,session):
    trip=db.get(Record,session.payload['trip_id'])
    return {'source_revision':session.revision,
            'timing_digest':digest({k:trip.payload.get(k) for k in ('dates','duration')})}


def calendar_text(result,en,hans=False):
    if parts:=result.get('calendar_partition'):
        from beta.travel_calendar import count_text
        return count_text(parts,en,hans)
    if result.get('operation')=='transit_estimate':
        day,hours=result['assumed_departure'],result['assumed_hours']
        first,last=result['earliest_local_date'],result['latest_local_date']
        span=first if first==last else first+(' or ' if en else ' 或 ')+last
        if en:
            return (f'Leaving on {day}, a {hours}-hour trip would put you there on {span}, depending on departure time. '
                    'We still need the actual schedule. This only covers the outward journey.')
        if hans:
            return (f'如果 {day} 出发，按 {hours} 小时车程估算，会在 {span} 到，具体要看发车时间。'
                    '这个估算只算去程，班次和回程衔接还没确定。')
        return (f'如果 {day} 出發，按 {hours} 小時車程估算，會在 {span} 到，實際要看發車時間喔。'
                '這裡只算了去程，班次和回程銜接還沒確定。')
    start,end,n=result['start'],result['end'],result['inclusive_calendar_days']
    if result.get('operation')=='local_itinerary':
        if en:
            return f'If day one is {start}, the {n}-day local itinerary ends on {end}.'
        if hans:
            return f'如果 {start} 算当地行程的第一天，{n} 天就走到 {end}。'
        return f'如果 {start} 算當地行程的第一天，{n} 天就走到 {end}。'
    if en:
        return (f'Counting {start} through {end} inclusively gives {n} calendar day' +
                ('s' if n!=1 else '') + '. We still need to check connections and time on the ground.')
    if hans:
        return f'从 {start} 到 {end}，含首尾共 {n} 天。实际能玩多久，还要看抵达和回程时间。'
    return f'如果從 {start} 算到 {end}，含頭尾是 {n} 天喔。實際能玩多久，還要看抵達和回程的時間。'


def calendar_reply(db,session,snapshot,args,job_id,*,other=None):
    source=db.get(Record,args['calendar_source_id'])
    if ('calculate_dates' not in snapshot['config']['tools'] or
            permission_denied(snapshot,'calculate_dates',[],session.payload['mode'])):
        return {'status':'not_applicable','reason':'tool_permission_denied'}
    if (not source or source.owner!=session.id or source.kind!='tool' or
            source.payload.get('name')!='calculate_dates' or source.payload.get('release_digest')!=snapshot['digest'] or
            source.payload.get('calendar_binding')!=calendar_binding(db,session)):
        return {'status':'not_applicable','reason':'calendar_context_changed',
                'correction':'After recording relevant guest changes, calculate the intended date interval again.'}
    result=source.payload['result']
    if other and (result.get('operation')!='transit_estimate' or args.get('calendar_questions')
                  or args.get('timing_requirements_only') or args.get('quote_source_id')
                  or not snapshot['config'].get('delivery_choices',{}).get('guided_delivery')):
        return dict(status='not_applicable',reason='estimate_composition',state_changed=False,
                    displayed=False,retryable=True,
                    correction='Nothing shown. Only an outward estimate without a question can accompany '
                               'reviewed reply_fields for a single product. Choose one supported action.')
    receipt={'calendar_source_id':source.id,'release_digest':snapshot['digest'],
             'source_revision':session.revision,'display_language':args['display_language']}
    desk=snapshot['config'].get('delivery_choices') or {}
    if (desk.get('single_delivery') and desk.get('self_service') and result.get('operation')=='difference'
            and not extra_pack(snapshot['config'],args['display_language'])):
        # Rebuild from the current guest's words, not a supplied preview. A
        # date-count display never authorizes local service, transfers or sales.
        from beta.travel_calendar import date_count_option
        trip=db.get(Record,session.payload['trip_id'])
        choice=date_count_option(db,session,trip,result,
            allow_endpoint=bool(desk.get('advisor_decision') and snapshot['config'].get('connection_review')))
        if choice and 'presentation' in choice:
            question=args.get('calendar_questions',[])
            if (args.get('invitation') or args.get('follow_up','').strip()
                    or (question and question!=choice.get('optional_question',{}).get('asked_for'))):
                return dict(status='not_applicable',reason='date_count_only',displayed=False,
                            correction='Use the calendar count alone or its offered endpoint clarification.')
            if question:
                receipt['calendar_question']=question[0]
            receipt['calendar_partition']=choice['parts']
            result={**result,'calendar_partition':choice['parts']}
    if other:
        lines, fields=other
        receipt.update(product_id=fields['product_id'],fields=fields['fields'])
        return render_calendar(db,session,snapshot,args,job_id,result,receipt,extra_lines=lines)
    return render_calendar(db,session,snapshot,args,job_id,result,receipt)


def local_start_sources(trip, start):
    """Match a conditional calendar anchor, never infer arrival from a departure."""
    day=date.fromisoformat(start)
    for topic,claim in trip.get('dates',{}).items():
        value=claim.get('value')
        if claim.get('state') not in ('known','inferred') or not isinstance(value,dict):
            continue
        if (value.get('meaning')!='local_service' or
                value.get('relation') not in ('alternatives','approximate')):
            continue
        if not any(c.get('year') in (None,day.year) and c.get('month')==day.month
                   and c.get('day')==day.day for c in value.get('alternatives',[])):
            continue
        for e in claim.get('evidence',[]):
            if e.get('source_kind')=='customer_event' and e.get('source_id') and e.get('quote'):
                yield {'topic':topic,'source_id':e['source_id'],'state':claim['state']}


LOCAL_START_GAP='No local dates displayed. Only the guest’s stated first day of local service, including their explicit what-if, supports local_service. An arrival may be at a transit city. Explain the outgoing estimate, conflict or missing connection instead of using that arrival as day one.'


def return_question(en,hans):
    if en:
        return 'Where do you need to be by your return date?'
    if hans:
        return '您说的最晚回程，是指当天离开当地，还是当天要回到哪个城市呢？'
    return '您說的最晚回程，是指當天離開當地，還是當天要回到哪個城市呢？'


def render_calendar(db,session,snapshot,args,job_id,result,receipt,*,extra_lines=()):
    # An estimate is not a confirmed itinerary. Do not append model prose to
    # calendar receipts or silently trim an invalid reply. Let the agent retry.
    if args.get('related_advice'):
        return dict(status='not_applicable',reason='calendar_fields_only',
                    displayed=False,state_changed=False,retryable=True,
                    correction='Nothing displayed. Retry the offered calendar presentation without '
                               'related_advice. For a transit estimate use only the outbound range, '
                               'optionally with the offered asked_for. A tour start, room for a return '
                               'and the destination of a deadline need independent evidence.')
    pack=extra_pack(snapshot['config'],args['display_language'])
    requirements=args.get('timing_requirements_only')
    if requirements and result.get('operation')!='local_itinerary':
        return {'status':'not_applicable','reason':'local_calculation_required'}
    if result.get('operation')=='transit_estimate':
        receipt['estimate_only']=True
        questions=args.get('calendar_questions',[])
        if (args.get('follow_up','').strip() or args.get('invitation') or
                questions not in ([],['dates'],['return_endpoint'])):
            return {'status':'not_applicable','reason':'estimate_only',
                    'correction':'Use calendar_source_id and language. Optional offered asked_for only. No free text.'}
        if questions and not snapshot['config'].get('connection_review'):
            return {'status':'not_applicable','reason':'estimate_only',
                    'correction':'Use the outward estimate alone. Connection questions are not enabled.'}
        if questions:
            from beta.connection_review import connection_preview, verified_connection
            en=args['display_language']=='en'
            hans=simplified(snapshot,session.payload['mode'],args)
            estimate=calendar(pack,result) if pack else calendar_text(result,en,hans)
            if questions==['dates']:
                start=result['assumed_departure']
                pair=verified_connection(db,session,start)
                if not pair:
                    return {'status':'insufficient_data','reason':'earlier_arrival_not_sourced',
                            'correction':'Use the estimate without a question. No unique earlier arrival conflict.'}
                receipt['chronology_check']=pair
                previous=pair['previous_arrival']['date']
                if pair['previous_arrival'].get('earliest_only'):
                    if pack:
                        return {'status':'not_applicable','reason':'window_translation_unavailable',
                                'correction':'Use the estimate alone. Ask about the earlier leg separately.'}
                    from beta.connection_review import window_question
                    lines=[window_question(previous,start,en,hans),estimate]
                else:
                    lines=[message(pack,'date_conflict',previous=previous,start=start) if pack else
                           connection_preview(previous,start,en,hans),estimate]
            else:
                lines=[estimate, message(pack,'return_endpoint') if pack else return_question(en,hans)]
            receipt['calendar_question']=questions[0]
            return commit_reply(db,session,snapshot,args,job_id,lines,receipt)
    if result.get('operation')=='local_itinerary':
        trip=db.get(Record,session.payload['trip_id'])
        anchors=list(local_start_sources(trip.payload,result['start']))
        if not anchors and not requirements:
            return {'status':'insufficient_data','reason':'local_start_not_sourced','correction':LOCAL_START_GAP}
        if not requirements:
            receipt['local_start_sources']=anchors
        questions=args.get('calendar_questions',[])
        clarification=bool(args.get('follow_up','').strip())
        if (args.get('invitation') or
                (clarification and len(questions)!=1) or
                (not clarification and questions not in ([],['return_endpoint']))):
            return {'status':'not_applicable','reason':'local_calendar_scope',
                    'correction':'Nothing displayed. Use the calendar reply alone or ask one relevant question in follow_up with its single asked_for topic.'}
        en=args['display_language']=='en'
        hans=simplified(snapshot,session.payload['mode'],args)
        if requirements:
            receipt['timing_requirements_only']=True
            text=(message(pack,'timing_requirements') if pack else
                  'The local itinerary starts at the destination. To check whether the trip fits, we still need the arrival time and the return connections.'
                  if en else '当地行程要从抵达后开始算。能不能排得下，还得对一下到达时间和回程交通。' if hans else
                  '當地行程要從抵達後開始算。能不能排得下，還得對一下抵達時間和回程交通喔。')
        else:
            text=calendar(pack,result) if pack else calendar_text(result,en,hans)
        lines=[text]
        if clarification:
            receipt['clarification_topic']=questions[0]
        elif questions:
            receipt['calendar_question']='return_endpoint'
            lines.append(message(pack,'return_endpoint') if pack else return_question(en,hans))
        return commit_reply(db,session,snapshot,args,job_id,lines,receipt)
    text=calendar(pack,result) if pack else calendar_text(result,args['display_language']=='en',simplified(snapshot,session.payload['mode'],args))
    lines=[text,*extra_lines]
    if receipt.get('calendar_partition') and receipt.get('calendar_question')=='return_endpoint':
        lines.append(return_question(args['display_language']=='en',simplified(snapshot,session.payload['mode'],args)))
    return commit_reply(db,session,snapshot,args,job_id,lines,receipt)


def commit_reply(db,session,snapshot,args,job_id,lines,receipt):
    if args.get('related_advice'):
        # This is model speech. Only the existing structured fields are evidence.
        # Assemble once, after the final source, permission and duplicate checks.
        lines.insert(0, args['related_advice'] + '\n')
        receipt['has_advisor_preface'] = True
    receipt['extra_question_appended']=bool(args['follow_up'].strip() or receipt.get('calendar_question'))
    if args['follow_up'].strip():
        lines.append(args['follow_up'])
    if args.get('invitation'):
        from beta.communication import present_invitation
        if not args.get('contact_choice'):
            lines.append(args['invitation'])
        result=present_invitation(db,session,snapshot,'\n'.join(lines),job_id,source_receipt=receipt,choice=args.get('contact_choice'))
        return {**result, 'kind':'reply', **receipt}
    reply = put(db,'message',{'role':'assistant','content':'\n'.join(lines),'job_id':job_id,
        'release_id':session.payload['release_id'],'model':snapshot['config'].get('provider'),
        'completion_scope':'ordinary','action':'sourced_reply','source_receipt':receipt},owner=session.id)
    return {'status':'success','kind':'reply','message_id':reply.id,'turn_complete':True,
            'delivery_confirmed':False,**receipt}
