"""Session-scoped progress. Customer interpretation belongs to the agent.
Only persisted guest events and actual visible receipts can advance progress.
"""
from hashlib import sha256
from datetime import timezone
from sqlalchemy import select
from beta.db import Record, put
from beta.domain import ConsultationQuestion, TripNeeds

CLOSED = {'resolved', 'withdrawn', 'corrected'}


def event_time(source):
    value=source.created_at
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def rows(db, sid, *kinds):
    return db.scalars(select(Record).where(Record.owner == sid, Record.kind.in_(kinds))
                      .order_by(Record.created_at.desc(), Record.id.desc()))


def question_change(db, session, trip, args, source):
    questions = trip.get('pending_questions', [])
    prior = next((q for q in questions if q['session_id'] == session.id and q['topic'] == args['topic']), None)
    if args['feedback']:
        if not prior or prior['source_id'] == source.id:
            raise ValueError('Customer feedback needs a later message about an existing question')
        if args['feedback']=='resolved':
            answer = db.get(Record, prior['answer_id']) if prior['answer_id'] else None
            if not answer or event_time(answer) >= event_time(source):
                raise ValueError('Resolution requires customer feedback after a recorded answer')
        new = {**prior,'status':args['feedback'],'feedback_id':source.id,'feedback':args['quote']}
    else:
        if prior and source.id in (prior['source_id'],prior['feedback_id']):
            return
        new = ConsultationQuestion(topic=args['topic'],session_id=session.id,source_id=source.id,
                                   quote=args['quote'],status='open',product_id=args['concern_product']).model_dump()
    trip['pending_questions'] = [new, *(q for q in questions if q is not prior)]
    if prior != new:
        put(db,'question_event',{'before':prior,'after':new},owner=session.id)
        if prior:
            for task in rows(db,session.id,'deliverable'):
                if task.payload.get('topic')==prior['topic'] and task.payload['status'] not in ('done','cancelled'):
                    # A changed request needs review. Previous desk actions do not
                    # attest to any work on the new terms.
                    task.payload={**task.payload,'review_source':source.id,'status':'needs_review','last_event':None}
                    task.revision+=1


def question_error(db, session, topic, products):
    if not topic:
        return
    trip = db.scalar(select(Record).where(Record.id==session.payload['trip_id'],Record.kind=='trip').with_for_update())
    if not trip:
        raise ValueError('Missing trip')
    available=[q['topic'] for q in trip.payload.get('pending_questions',[])
               if q['session_id']==session.id and q['status'] not in CLOSED and
               (not products or not q['product_id'] or q['product_id'] in products)]
    if topic not in available:
        return {'status':'not_applicable','reason':'unavailable_question_topic',
                'open_topics':available,
                'correction':'Nothing submitted. Use an exact matching open topic key or omit answer_to and remaining for an ordinary reply.'}


def record_reply(db, session, args, receipt_id, *, guided=False):
    topic, commitment = args.get('answer_to'), args.get('commitment')
    asked=list(dict.fromkeys(args.get('asked_for',[])))
    guided_reply=guided and args.get('kind')=='reply'
    if not topic and not commitment and not asked and not guided_reply:
        return
    receipt = db.get(Record,receipt_id)
    if not receipt or receipt.owner!=session.id or receipt.kind not in ('message','presentation'):
        raise ValueError('Missing visible answer')
    if guided_reply:
        # The finalized receipt contains the exact localized line, including
        # when a question was selected from approved options, not typed in.
        for key,field in receipt.payload.get('source_receipt',{}).get('fields',{}).items():
            if not key.startswith('answer.') or not isinstance(field,dict):
                continue
            if promise:=field.get('promise'):
                add_task(db,session,receipt,promise,key)
            if question:=field.get('question'):
                if question['excerpt'] not in receipt.payload['content']:
                    raise ValueError('Question was not displayed')
                asked=[question['topic']]
                receipt.payload={**receipt.payload,'asked_for':asked}
    if asked and receipt.kind=='message' and receipt.payload.get('role')=='assistant':
        # Only a clause committed to this actual message can carry question metadata.
        body=receipt.payload.get('content','')
        clause=(args.get('follow_up') or args.get('invitation') if args.get('kind')=='reply'
                else args.get('customer_message'))
        if guided_reply and not clause:
            clause=args.get('related_advice')
        if args.get('invitation') and receipt.payload.get('contact_question'):
            clause=receipt.payload['contact_question']
            asked=list(dict.fromkeys([*asked,'channel']))
        generated=receipt.payload.get('source_receipt',{}).get('calendar_question')
        if (generated and asked==[generated]) or (clause and clause.strip() and clause in body):
            receipt.payload={**receipt.payload,'asked_for':asked}
    if topic:
        trip = db.scalar(select(Record).where(Record.id==session.payload['trip_id']).with_for_update())
        questions = trip.payload['pending_questions']
        q = next(q for q in questions if q['topic']==topic and q['session_id']==session.id and q['status'] not in CLOSED)
        if q['answer_id'] != receipt.id:
            after={**q,'answer_id':receipt.id,'status':'partial' if args.get('remaining') else 'answered',
                   'remaining':args.get('remaining','')}
            trip.payload={**trip.payload,'pending_questions':[after,*(x for x in questions if x is not q)]}
            TripNeeds.model_validate(trip.payload)
            trip.revision+=1
            put(db,'question_event',{'before':q,'after':after,'release_id':session.payload['release_id']},owner=session.id)
    if commitment:
        add_task(db,session,receipt,commitment,topic or '')
        for extra in args.get('other_commitments',[]):
            add_task(db,session,receipt,extra)


def add_task(db, session, source, commitment, topic='', actor=''):
    clause=commitment['excerpt'].strip()
    if (not clause or source.owner!=session.id or source.kind!='message'
            or clause not in source.payload['content'] or source.payload['role'] not in ('user','assistant')):
        raise ValueError('An exact request or promise in this conversation is required')
    key=sha256(f'{session.id}:{source.id}:{clause}'.encode()).hexdigest()
    existing=db.get(Record,key)
    if existing:
        if existing.payload['channel']!=commitment['channel']:
            raise ValueError('Existing commitment has a different channel')
        return existing
    return put(db,'deliverable',{'topic':topic,'source_id':source.id,'channel':commitment['channel'],
        'excerpt':clause,'status':'pending','owner_id':'','recorded_by':actor,'rehearsal_only':True,
        'release_id':session.payload['release_id']},owner=session.id,id=key)


def desk_request(db, session, source, topic, excerpt, *, contact=False):
    """Local desk inbox only. No external call and no change of ownership."""
    purpose = 'review_contact' if contact else 'verify_request'
    key = sha256(f'{session.id}:{purpose}:{source.id}:{topic}'.encode()).hexdigest()
    item = db.get(Record,key)
    if not item:
        for previous in rows(db,session.id,'deliverable'):
            data=previous.payload
            if (data.get('purpose')==purpose and data.get('topic')==topic
                    and data.get('status') not in ('cancelled','done') and data.get('source_id')!=source.id):
                previous.payload={**data,'status':'needs_review','review_source':source.id,'last_event':None}
                previous.revision+=1
        item = put(db,'deliverable',dict(topic=topic,source_id=source.id,channel='undecided',
            excerpt='核对客户提供的联系方式及联系意愿' if contact else excerpt,
            purpose=purpose,status='pending',owner_id='',recorded_by='',rehearsal_only=True,
            release_id=session.payload['release_id']),owner=session.id,id=key)
    return dict(task_id=item.id,status=work_receipt(db,session,item),purpose=purpose,
                delivery_confirmed=False,ownership_changed=False)


def handoff_evidence(db,session,snapshot,args):
    """The model owns intent. Verify the event and any claimed policy authority."""
    # Same wall-clock timestamp is possible on queued or bursty inbound events.
    # A UUID is never evidence of causal order. Require a unique newest revision.
    source=db.get(Record,args['source_id'])
    if (not source or source.owner!=session.id or source.kind!='message'
            or source.payload.get('role')!='user' or source.payload.get('guest_image')
            or source.payload.get('revision',session.revision)!=session.revision
            or not args['quote'].strip() or args['quote'] not in source.payload['content']):
        return None
    current=db.scalars(select(Record).where(Record.owner==session.id,Record.kind=='message',
                                          Record.id!=source.id,Record.created_at>=source.created_at))
    for other in current:
        if (event_time(other)!=event_time(source) or other.payload.get('role')!='user'
                or not isinstance(source.payload.get('revision'),int)
                or not isinstance(other.payload.get('revision'),int)
                or other.payload['revision']>=source.payload['revision']):
            return None
    if args['basis']=='required_rule':
        from beta.scoped_rules import resolve_rules
        selected=db.get(Record,session.payload['trip_id']).payload.get('selected_route',{})
        route=next((e for e in snapshot['catalog']['entities']
                    if selected.get('state')=='known' and e['id']==selected.get('value')),None)
        rules=resolve_rules(snapshot.get('rules',[]),route,session.payload['mode'])
        if not any(r['id']==args['rule_id'] and r['kind']=='method'
                   and r['key']=='handoff_required' and r['value'] for r in rules):
            return None
    return {key:args[key] for key in ('basis','rule_id','source_id','quote')}


def render_work_status(db,session,work_id,language,*,hans=False):
    item=db.get(Record,work_id)
    if (not item or item.kind!='deliverable' or item.owner!=session.id
            or item.payload.get('release_id')!=session.payload['release_id']):
        return None
    status=work_receipt(db,session,item)
    messages={
        'pending':('已經記下來了，還要再確認喔。','I’ve noted it. It still needs to be checked.'),
        'needs_review':('您更新的需求還要再確認。','The updated request still needs checking.'),
        'claimed':('已經接到您的需求了，還沒有核實結果。','Your request has been picked up. There’s no confirmed result yet.'),
        'checking':('這件事正在核實，還沒有確定的結果。','This is being checked. There’s no confirmed result yet.'),
    }
    if status not in messages:
        return None
    text=messages[status][language=='en']
    if hans and language=='zh':
        text={'pending':'已经记下来了，还要再确认一下。','needs_review':'您更新的需求还要再确认。',
              'claimed':'已经接到您的需求了，还没有核实结果。','checking':'这件事正在核实，还没有确定的结果。'}[status]
    return text,dict(task_id=work_id,stage=status,
        desk_event=item.payload.get('last_event') if status in ('checking','claimed') else None)


def transfer(db,session,actor=''):
    """Small durable pointer independent of the derived handoff preview."""
    if session.payload.get('handoff_card'):
        return
    card=put(db,'handoff_card',{'revision':session.revision,'release_id':session.payload['release_id'],
        'actor_id':actor,'reason':session.payload['handoff'],'rehearsal_only':True,
        **({'evidence':session.payload['handoff_evidence']} if not actor and session.payload.get('handoff_evidence') else {})},owner=session.id)
    session.payload={**session.payload,'handoff_card':card.id}


def display_keys(cards):
    return {(card['id'],tuple(sorted(card.get('material_ids',[]))),tuple(sorted(card.get('details',{}))))
            for card in cards}


def prior_display(db,session,result):
    # Only invoked for timed follow-ups. Explicit guest replay bypasses this.
    proposed=display_keys(result.get('cards',[]))
    if not proposed:
        return False
    seen_media=set()
    for row in rows(db,session.id,'presentation'):
        shown=row.payload
        if shown.get('release_id')!=session.payload['release_id']:
            continue
        cards=display_keys(shown.get('cards',[]))
        # Only the actually shown slice of a package contributes. New
        # dimensions, new material and other products stay available.
        if shown.get('kind')=='introduction':
            seen_media.update((shown.get('product_id'),i['material_id'])
                              for i in shown.get('items',[]) if i.get('material_id'))
        for product,media,_ in cards:
            seen_media.update((product,mid) for mid in media)
        proposed.difference_update(cards)
        if not proposed:
            return True
    if not seen_media or any(not media or dimensions for _,media,dimensions in proposed):
        return False
    fresh = {(product, mid) for product, media, _ in proposed for mid in media} - seen_media
    if not fresh:
        return True
    # Remapped material IDs can still refer to the very same photo. Only a
    # known hash within this release and product can establish that match.
    release = db.get(Record, session.payload['release_id'])
    if not release or release.kind != 'release':
        return False
    hashes = {m['id']: m['sha256'] for m in release.payload.get('catalog', {}).get('materials', [])
              if m.get('sha256')}
    seen = {(product, hashes[mid]) for product, mid in seen_media if mid in hashes}
    return all((product, hashes.get(mid)) in seen for product, mid in fresh)


def work_receipt(db,session,item):
    """Only an owned desk action can advance the reported work stage."""
    task=item.payload
    key=task.get('last_event')
    event=db.get(Record,key) if key else None
    if event and event.kind=='desk_event' and event.owner==session.id and event.payload.get('item_id')==item.id:
        request=event.payload['request']
        if (request.get('target')==item.id and request.get('actor')==task.get('owner_id')
                and request.get('version')==item.revision-1):
            step={'claim':'claimed','checking':'checking','done':'done','cancelled':'cancelled'}.get(request['action'])
            if step and step==task['status']:
                return step
    return 'needs_review' if task.get('review_source') else 'pending'


def work_context(db, session):
    tasks=[]
    closed=[]
    for item in rows(db,session.id,'deliverable'):
        status=work_receipt(db,session,item)
        task=item.payload
        if status in ('done','cancelled'):
            closed.append(dict(source_id=task['source_id'],status=status))
        else:
            tasks.append(dict(task_id=item.id,topic=task.get('topic',''),purpose=task.get('purpose','promise'),
                              source_id=task['source_id'],excerpt=task['excerpt'],
                              channel=task['channel'],status=status))
    files=[{'event_id':r.payload['message_id'],'review':r.payload['review']} for r in rows(db,session.id,'guest_image')]
    # Empty evidence must be explicit. A guest may mention a photo that never
    # reached the channel, or a previous reply may have offered a check.
    result={'guest_attachments': files[:3],
            'image_review_pending': bool(session.payload.get('unreviewed_images')),
            'unfinished_help': tasks}
    if closed:
        result['closed_help']=closed[:3]
    displayed=[]
    visible=select(Record).where(Record.owner==session.id,Record.kind=='presentation',
        Record.payload['release_id'].as_string()==session.payload['release_id'],
        Record.payload['kind'].as_string().in_(('introduction','itinerary','comparison','recommendation'))
    ).order_by(Record.created_at.desc(),Record.id.desc()).limit(12)
    for item in db.scalars(visible):
        data=item.payload
        if data.get('release_id')!=session.payload['release_id']:
            continue
        for card in data.get('cards',[]):
            displayed.append({'product':card['id'],'media':card.get('material_ids',[]),'dimensions':list(card.get('details',{}))})
        if data.get('kind')=='introduction':
            displayed.append({'product':data.get('product_id'),'media':[i['material_id'] for i in data.get('items',[]) if i.get('material_id')],
                              'introduction_through':data.get('next_item_index')})
        if len(displayed)>=12:
            break
    if displayed:
        result['recent_visible_topics']=displayed
    if session.payload.get('verified_contact'):
        result['contact_review']={k:session.payload['verified_contact'][k] for k in ('status','source_id','rehearsal_only')}
    return result


def focus_questions(trip,session_id):
    questions=[q for q in trip.pop('pending_questions',[]) if q['session_id']==session_id]
    if not questions:
        return
    active=[q for q in questions if q['status'] not in CLOSED]
    if trip.get('concerns'):
        closed={q['topic'] for q in questions if q['status'] in CLOSED}
        trip['concerns']={k:v for k,v in trip['concerns'].items() if k not in closed}
    trip['pending_questions']=active[:3]
    trip['other_topics']=[{k:q[k] for k in ('topic','status','feedback','feedback_id','source_id')}
                          for q in questions if q not in active[:3]]
