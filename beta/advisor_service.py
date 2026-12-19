"""Optional services in a trial. The approved introduction owns all copy and photos."""
from collections import Counter
from beta.config import digest


def enabled(config):
    return bool((config.get('delivery_choices') or {}).get('self_service'))


def groups(intro):
    """An image and its own copy form a unit. Never infer a subject by proximity
    across two images."""
    if intro.get('status') != 'success':
        return {}
    blocks = {}
    counts = Counter()
    picture = None
    items = intro['items']
    # Only split a photo-first package with unambiguous boundaries. Text-first
    # galleries and consecutive images require explicit, source-bound sections.
    if not items or items[0]['kind']!='material':
        return {}
    for item in items:
        if item['kind'] == 'material':
            if picture:
                return {}
            picture = item
            continue
        if not picture:
            continue
        image, picture = picture, None
        role = image.get('image_role')
        if (role not in ('overview','scene','stay','vehicle') or
                item.get('fact_key') != 'introduction_copy' or item.get('qualifying_facts') or
                not item.get('evidence') or not isinstance(item.get('value'), str) or not item['value'].strip()):
            continue
        counts[role] += 1
        key = role if counts[role]==1 else f'{role}_{counts[role]}'
        blocks[key] = dict(material_ids=[image['material_id']], fact_id=item['fact_id'],
                           text=item['value'], item_ids=[image['id'],item['id']])
    # Preserve the opening sequence, including its qualifications. A lead
    # photograph need not be a map. Never reorder or skip intervening items.
    if 'overview' in blocks and 'scene' in blocks:
        photos=[n for n,it in enumerate(items) if it['kind']=='material']
        opening=items[:photos[2]] if len(photos)>2 else items
        mids=[it['material_id'] for it in opening if it['kind']=='material']
        lines=[it for it in opening if it['kind']!='material']
        if (len(set(mids))==2 and mids==blocks['overview']['material_ids']+blocks['scene']['material_ids']
                and all(it['kind']=='text' and it.get('fact_key')=='introduction_copy' and
                        it.get('evidence') and not it.get('qualifying_facts') and
                        isinstance(it.get('value'),str) and it['value'].strip() for it in lines)):
            blocks['share_overview']=dict(
                material_ids=mids, fact_id=lines[0]['fact_id'],fact_ids=[it['fact_id'] for it in lines],
                text='\n\n'.join(it['value'] for it in lines), item_ids=[it['id'] for it in opening])
    return blocks


def section_basis(service, row):
    product=service.entities.get(row['product_id'],{})
    fact=next((f for f in product.get('facts',[]) if f['id']==row['fact_id'] and f.get('evidence')),None)
    refs={m['id']:m for m in product.get('material_references',[])}
    mids=row['material_ids']
    if (not fact or len(set(mids))!=len(mids) or not set(mids)<=refs.keys()
            or not all(v.strip() for v in row['text'].values())):
        raise ValueError('Missing approved group evidence')
    media={m.id:m.sha256 for m in service.catalog.materials if m.id in mids}
    return digest(dict(fact=fact,images=[(refs[i],media[i]) for i in mids],
                       copy={k:v for k,v in row.items() if k!='basis'}))


def show(service, pid, lang, key, sections=None):
    intro = service.introduce([pid],lang)
    block = groups(intro).get(key)
    row=(sections or {}).get(key)
    if row and row['product_id']==pid and service.mode in row['modes'] and lang in row['text']:
        if section_basis(service,row)!=row['basis']:
            return dict(status='insufficient_data',reason='section_source_changed',displayed=False)
        block=dict(material_ids=row['material_ids'],fact_id=row['fact_id'],text=row['text'][lang],item_ids=[])
        intro=dict(package_id=key,package_version=row['basis'])
    if not block:
        return dict(status='insufficient_data',reason='unavailable_detail',displayed=False,
                    correction='No reviewed pair in this product and language. Use an available fact instead.')
    result = service.present(kind='recommendation',ids=[pid],material_ids=block['material_ids'],
                             reasons={pid:block['text']},dimensions=[])
    if result.get('status')=='success':
        receipt = dict(key=key,package_id=intro['package_id'],version=intro['package_version'],
                       language=lang,**{k:v for k,v in block.items() if k!='text'},copy_digest=digest(block['text']))
        # Only the public words and assets have a display position. The model
        # and operator keep receipts separately from these chat messages.
        if row:
            order=[dict(kind='material',material_id=mid) for mid in block['material_ids']]
            order.append(dict(kind='text',value=block['text']))
        else:
            order=[dict(kind='material',material_id=it['material_id']) if it['kind']=='material'
                   else dict(kind='text',value=it['value']) for it in intro['items'] if it['id'] in block['item_ids']]
        result['cards'][0]['display_items']=order
        result['detail'] = receipt
        result['cards'][0]['field_provenance']['reason'] = dict(origin='approved_section' if row else 'approved_introduction',verified=True,**receipt)
    return result


def detail_tool(lang):
    return {'type':'function','function':{
        'name':'show_detail',
        'description':'Show a reviewed photo group with its own wording. This completes the reply. Set more_questions only if the guest also has another request. share_overview is a shareable route summary here (no price). Only promise a map if explicitly identified. '
                      'Choose an available section for a specific request or a helpful new topic. '
                      'For the entire route use show_introduction. After a receipt, avoid repeating its text.',
        'parameters':{'type':'object','properties':{
            'product_id':{'type':'string'},'more_questions':{'type':'boolean'},'section':{'type':'string','description':'Key in the route’s picture_sections.'},
            'chinese_script':{'type':'string','enum':['Hans','Hant'],
                              'description':'Preference for zh only. The reviewed original and image are preserved.'},
            'display_language':lang},'required':['product_id','section','display_language'],'additionalProperties':False}}}


def scheduled_menu(offered,config):
    """A quote timer can only propose a reviewed service or wait.
    Channel IDs and permission have already been filtered for this turn."""
    options=config['delivery_choices']['short_replies']
    result=[]
    for tool in offered:
        fn=tool['function']
        if fn['name'] in {'wait','load_skill'}:
            result.append(tool)
        if fn['name']!='quick_reply':
            continue
        schema=fn['parameters']
        props=schema['properties']
        if 'invitation' not in props:
            continue
        choices=[key for key in props['choice']['enum'] if options.get(key,{}).get('after_quote')]
        if choices:
            props['choice']['enum']=choices
            props['choice']['description']=offer_descriptions(options,choices,props)
            schema['required'].append('invitation')
            fn['description']='Choose a reviewed benefit after a quote and one permitted invitation, or wait.'
            result.append(tool)
    return result


def reviewed_outreach(config,job):
    return bool((config.get('delivery_choices') or {}).get('reviewed_service_actions')
                and job and job.kind=='followup' and job.payload.get('purpose')=='value_followup')


def _outreach_fields(config, product_id, mode):
    # A timer is allowed to share a single reviewed informational line, not
    # eligibility, prices, promises, bookings, dates or requests for documents.
    fields = {'stay_pattern':'Full overnight sequence only for a question about where they stay or moving hotels.'}
    if not product_id or not mode:
        return fields
    safe = {'food','meals','included','excluded','group_terms','travel_pace','route_outline'}
    for key,item in config['delivery_choices']['answers'].items():
        dims=set(item['dimensions'])
        if (item['product_id']==product_id and mode in item['modes'] and dims and dims<=safe
                and not any(item.get(k) for k in ('ask_for','promise_here','clarify_with','fields_only'))):
            fields['answer.'+key]=item['text']['en']
    return fields


def outreach_menu(offered,config,*,product_id=None,mode=None):
    """No new guest request. A service may be selected, never invented on a timer."""
    from copy import deepcopy
    menu=[]
    for item in deepcopy(offered):
        fn=item['function']
        name=fn['name']
        if name in ('wait','read_catalog','load_skill'):
            menu.append(item)
        elif name=='show_detail':
            if mode and not product_id:
                continue
            props=fn['parameters']['properties']
            props.pop('more_questions',None)
            if product_id:
                props['product_id']['enum']=[product_id]
            fn['description']=('Select one new reviewed photo only when its existing caption directly helps '
                               'with the guest’s question or interest. The caption is final. Otherwise wait.')
            menu.append(item)
        elif name=='quick_reply':
            props=fn['parameters']['properties']
            props.pop('invitation',None)
            available=config['delivery_choices']['short_replies']
            props['choice']['enum']=[k for k in props['choice']['enum'] if available.get(k,{}).get('topic')]
            if props['choice']['enum']:
                props['choice']['description']=' '.join(
                    f"{key}: {available[key]['text']['en']}" for key in props['choice']['enum'])
                fn['description']='Choose a short, useful question only if it has not already been asked or answered.'
                menu.append(item)
        elif name=='present' and 'reply' in fn['parameters']['properties']['kind']['enum']:
            props=fn['parameters']['properties']
            if (mode and not product_id) or not {'ids','display_language','reply_fields'}<=props.keys():
                continue
            props={k:v for k,v in props.items() if k in ('ids','display_language','chinese_script')}
            if product_id:
                props['ids']={'type':'array','items':{'type':'string','enum':[product_id]},'minItems':1,'maxItems':1}
            fields=_outreach_fields(config,product_id,mode)
            props['kind']={'type':'string','enum':['reply']}
            props['reply_fields']={'type':'array','items':{'type':'string','enum':list(fields)},
                                   'description':' '.join(f'{key}: {text}' for key,text in fields.items()),
                                   'minItems':1,'maxItems':1}
            fn['parameters']={'type':'object','properties':props,'additionalProperties':False,
                              'required':['kind','ids','display_language','reply_fields']}
            fn['description']='Choose one new reviewed fact that directly helps with a guest decision. Otherwise wait.'
            menu.append(item)
    return menu


def outreach_allowed(config,raw,*,product_id=None,mode=None):
    """Validate the action shape on the server too. No generated copy on this timer."""
    if not isinstance(raw,dict):
        return False
    shared={'kind','ids','display_language','chinese_script'}
    if raw.get('kind') in ('reply','recommendation') and mode:
        if not product_id or raw.get('ids')!=[product_id]:
            return False
    if raw.get('kind')=='recommendation':
        return bool(raw.get('detail_key') and raw.keys() <= shared|{'detail_key'})
    if raw.get('kind')=='reply':
        fields=raw.get('reply_fields')
        return (raw.keys()<=shared|{'reply_fields'} and isinstance(fields,list) and len(fields)==1
                and isinstance(fields[0],str) and fields[0] in _outreach_fields(config,product_id,mode))
    if raw.get('kind')!='consultation' or not raw.keys()<=shared|{'customer_message','asked_for'}:
        return False
    locale='en' if raw.get('display_language')=='en' else {'Hant':'zh_hant','Hans':'zh_hans'}.get(raw.get('chinese_script'))
    return any(item.get('topic') and raw.get('asked_for')==[item['topic']]
               and locale and raw.get('customer_message')==item['text'][locale]
               for item in config['delivery_choices']['short_replies'].values())


def continuation(snapshot,mode,history):
    """A visible reviewed question can offer one scoped clarification, never a finding."""
    from beta.scoped_rules import permission_denied
    # An intervening scheduled message must not answer our own question.
    last=next((msg.payload for msg in reversed(history) if msg.payload.get('role')=='assistant'
               and not msg.payload.get('scheduled_service')),{})
    locale=last.get('reply_locale')
    result={'locale':locale} if locale in ('zh_hant','zh_hans','en') else {}
    receipt=last.get('source_receipt') or {}
    if receipt.get('release_digest')!=snapshot.get('digest'):
        return result
    desk=snapshot['config']['delivery_choices']
    answers=desk['answers']
    # A clarification can itself be chosen first. The release compiler
    # verifies the same product, source, modes and topic for both members.
    alternatives={a['clarify_with'] for a in answers.values() if a.get('clarify_with')}
    for key,proof in receipt.get('fields',{}).items():
        name=key.removeprefix('answer.')
        line=answers.get(name,{})
        target=line.get('clarify_with')
        if not target and desk.get('reviewed_service_actions') and name in alternatives:
            target=name
        if not target or not isinstance(proof,dict) or not proof.get('question'):
            continue
        pid=line['product_id']
        if (mode in line['modes'] and pid==receipt.get('product_id')
                and proof.get('public_digest')==line['public_digest']
                and not any(permission_denied(snapshot,t,[pid],mode) for t in ('read_catalog','present'))):
            result['clarification']=target
            if desk.get('reviewed_service_actions'):
                # A different label on free advice cannot make a question
                # from the same approved source unrelated. Match by provenance,
                # not by a guess about what the guest's words mean.
                questions=sorted({item['ask_for'] for item in answers.values()
                                  if item.get('fields_only') and item.get('ask_for')
                                  and mode in item['modes'] and item['product_id']==pid
                                  and item['public_digest']==line['public_digest']
                                  and item['fact_ids']==line['fact_ids']})
                result['open_condition']={'product_id':pid,'question':line['text']['en'],
                                          'reviewed_questions':questions}
                if target==name:
                    # Already asked the narrow question. The only shortcut left
                    # is a single matching explanation, never a personal verdict.
                    result.pop('clarification',None)
                    matching=[k for k,item in answers.items() if item.get('fields_only')
                              and not item.get('ask_for') and not item.get('promise_here')
                              and all(item.get(x)==line.get(x) for x in
                                      ('product_id','modes','public_digest','fact_ids','dimensions'))]
                    if len(matching)==1:
                        k=matching[0]
                        result['open_condition'].update(explanation='answer.'+k,meaning=answers[k]['text']['en'])
                else:
                    result['open_condition'].update(clarify='answer.'+target,followup=answers[target]['text']['en'])
    return result


def offer_descriptions(options, keys, props):
    # The words attached to an action matter. A choice ID alone cannot tell
    # the model which details the customer will be assumed to have supplied.
    language=props.get('locale',{}).get('default','en')
    previews=[]
    for key in keys:
        item=options.get(key)
        if item and not item.get('topic'):
            wording=item['text']
            previews.append(key+' = '+(wording.get(language) or wording['en']))
    return 'Only choose offers that fit the guest’s own next step. Preview: '+' | '.join(previews)


def short_menu(config,props,previous=None,*,price_seen=False):
    options=config['delivery_choices']['short_replies']
    # A reviewed service can be offered in this conversation without asking
    # for a channel. Keep priced follow-up actions bound to their own receipts.
    advisor=config['delivery_choices'].get('advisor_decision')
    fields={'choice':{'type':'string','enum':[key for key,item in options.items()
                                if item['topic'] or (advisor and not item.get('after_quote'))
                                or ('invitation' in props and
                                   (price_seen or not item.get('after_quote')))]},
            'locale':{'type':'string','enum':['zh_hant','zh_hans','en']}}
    previous=previous or {}
    if previous.get('market_locale') in fields['locale']['enum']:
        fields['locale']['default']=previous['market_locale']
        fields['locale']['description']='The configured writing default is '+previous['market_locale']+'. Follow a guest language change.'
    if previous.get('locale') in fields['locale']['enum']:
        fields['locale']['description']='Continue in '+previous['locale']+' unless the guest switches language or requests a change.'
        fields['locale']['enum'].insert(0,'same')
        fields['locale']['default']=previous['locale']
    condition=previous.get('open_condition')
    if condition:
        fields['choice']['enum']=[]
        if condition.get('explanation'):
            fields['choice'].update(enum=[condition['explanation']],description=(
                'Explain the condition without assigning the guest to a category: '+condition['meaning']))
    if previous.get('clarification'):
        key=previous['clarification']
        fields['choice']['enum'].insert(0,'answer.'+key)
        fields['choice']['description']=('If the last eligibility question remains open (a maximum includes its endpoint), '
            'choose answer.'+key+' to ask only the missing distinction: '+config['delivery_choices']['answers'][key]['text']['en'])
    if 'invitation' in props and not condition:
        fields['invitation']=props['invitation']
    if ('invitation' in props or advisor) and not condition:
        if any(not options[key]['topic'] for key in fields['choice']['enum'] if key in options):
            current=fields['choice'].get('description','')
            fields['choice']['description']=(current+' '+offer_descriptions(options,fields['choice']['enum'],fields)).strip()
    invitation_help=('An offer can help the guest review materials themselves or share them. '
                     'Match the preview to what they need. Use one available invitation with a service offer.')
    if advisor:
        invitation_help=('A service can be offered here on its own. To invite for the first time, choose '
                         'one channel with a relevant offer. Read prior exchanges, not just the last message. '
                         'A travelling companion alone is not a sharing request.')
    return {'type':'function','function':{
        'name':'quick_reply',
        'description':('Continue the outstanding condition in the guest language. No other question.' if condition else
                      'Deliver one complete short chat turn in the selected language (see reply_options). '
                      'Ideal for carrying on after the guest answers you or after a display. '
                      'For an actual enquiry, answer it first. Ask only what changes the advice. ' +
                      (invitation_help if 'invitation' in fields else
                       'Stay in this chat. No contact request.')),
        'parameters':{'type':'object','properties':fields,'required':['choice','locale'],'additionalProperties':False}}}


def short_action(raw,props,config):
    invalid=('quick_reply',None,dict(status='invalid_arguments',reason='unavailable_reply_choice',
                                    displayed=False,state_changed=False))
    if not isinstance(raw,dict) or not set(raw)<=props.keys() or not enabled(config):
        return invalid
    if any(not isinstance(raw.get(k),str) or raw[k] not in props[k]['enum'] for k in ('choice','locale')):
        return invalid
    lang=props['locale'].get('default') if raw['locale']=='same' else raw['locale']
    if raw['choice'].startswith('answer.'):
        line=config['delivery_choices']['answers'].get(raw['choice'][7:])
        if not line or not (line.get('ask_for') or line.get('fields_only')) or 'invitation' in raw:
            return invalid
        return 'present',dict(kind='reply',ids=[line['product_id']],reply_fields=[raw['choice']],
            display_language='en' if lang=='en' else 'zh',
            **({} if lang=='en' else {'chinese_script':'Hant' if lang=='zh_hant' else 'Hans'})),None
    item=config['delivery_choices']['short_replies'].get(raw['choice'])
    if not item or (item.get('after_quote') and 'invitation' not in raw):
        return invalid
    args=dict(kind='consultation',customer_message=item['text'][lang],display_language='en' if lang=='en' else 'zh')
    if lang!='en':
        args['chinese_script']='Hant' if lang=='zh_hant' else 'Hans'
    if item['topic']:
        args['asked_for']=[item['topic']]
    if 'invitation' in raw:
        if item['topic'] or raw['invitation'] not in props['invitation']['enum']:
            return invalid
        args['invitation']=raw['invitation']
    return 'present',args,None


def practice_for_turn(rules, mode, data, focus, routes):
    """Only suggest a next move on the active, displayed product. No inferred intent."""
    if focus.get('progress',{}).get('trigger')!='guest_message' or len(routes)!=1:
        return
    pid=routes[0].get('id')
    rule=next((r for r in rules if mode in r['modes'] and pid in r['products']),None)
    if not rule or not data.get('active_release_id'):
        return
    if not any(i.get('product_id')==pid and i.get('release_id')==data['active_release_id']
               and i.get('complete') is True for i in data.get('recorded_introductions',[])):
        return
    prev=focus.get('progress',{}).get('advisor_side',{}).get('recent_replies',[])
    if focus.get('open_condition'):
        return
    quoted=any(row.get('product_id')==pid and row.get('release_id')==data['active_release_id']
               and row.get('has_price') is True for row in data.get('recent_quote_displays',[]))
    questions=prev[0].get('questions',[]) if prev else []
    gap=focus.get('progress',{}).get('guest_interval_hours',0)
    if gap>=24 and rule.get('after_return'):
        key='after_return'
    elif questions and (not quoted or set(questions).intersection({'party_size','composition'})):
        key='after_question'
    else:
        key='after_quote' if quoted else 'after_intro'
    return dict(product_id=pid,stage=key,previous_question_topics=questions,
                price_seen_before=quoted,method=rule[key])


def _guest_continuation(config, mode, focus):
    """The scoped desk can prepare a choice. Only the advisor interprets the actual exchange."""
    progress=focus.get('progress',{})
    return bool((config.get('delivery_choices') or {}).get('advisor_decision')
                and progress.get('trigger')=='guest_message' and progress.get('inbound_event')
                and progress.get('advisor_side',{}).get('last_reply_id')
                and not focus.get('open_condition')
                and any(m.get('at_contact_decision') and m.get('service_modes')==[mode]
                        and m.get('status')!='retired' for m in config.get('scoped_methods',{}).values()))


def prepare_contact_method(snapshot,mode,runtime,*,quote_timer=False):
    """Make an eligible service reachable, without deciding to offer it."""
    from beta.advisor_delivery import contact_choices
    from beta.catalog_actions import read_call
    cfg=snapshot['config']
    desk=cfg.get('delivery_choices') or {}
    focus=runtime.get('conversation_focus',{})
    if (not desk.get('reviewed_service_actions') or not desk.get('practice')
            or 'load_skill' not in cfg['tools'] or 'contact' not in cfg.get('skills',{})
            or not contact_choices(cfg,mode,runtime,runtime.get('_invitation_permission'))):
        return False
    ids={row['product_id'] for row in runtime.get('recent_quote_displays',[])
         if row.get('product_id') and row.get('has_price') is True
         and row.get('release_id')==runtime.get('active_release_id')}
    if quote_timer:
        # The scheduled job already checks revision, delay and eligibility. Only
        # pre-read the method if this release actually delivered a priced quote.
        if not ids:
            return False
    elif not _guest_continuation(cfg,mode,focus):
        cue=practice_for_turn(desk['practice'],mode,runtime,focus,[{'id':pid} for pid in ids])
        if not cue or cue['stage']!='after_quote':
            return False
    result=read_call(snapshot,'load_skill',{'name':'contact','entity_ids':[]},mode=mode)
    return result.get('status')=='success' and bool(result.get('instructions'))


def desk_projection(data):
    """No automatic room analysis or group-size pitch after each answer.
    Keep qualified group terms in releases that distinguish them from live status.
    Keep fresh tool results and the persisted records untouched.
    """
    from copy import deepcopy
    view=deepcopy(data)
    body=view.get('data',view)
    # A completed introduction already has a receipt. Keep every shown word,
    # its source ID and order. Drop duplicate file metadata in the model view.
    for src in body.get('retrieved_evidence',{}).get('sources',[]):
        card=src.get('result',{})
        if (src.get('tool')=='present' and not src.get('requested_now') and isinstance(card,dict)
                and card.get('kind')=='introduction' and card.get('complete') and card.get('items')
                and card.get('shown_indices')==list(range(len(card['items'])))
                and any(i.get('id')==card.get('presentation_id') and i.get('id')
                        and i.get('release_id')==body.get('active_release_id') and i.get('release_id')
                        and i.get('product_id')==card.get('product_id') and i.get('complete') is True
                        for i in body.get('recorded_introductions',[]))):
            card['items']=[{k:it[k] for k in ('id','kind','fact_id','value','material_id','image_role','qualifying_facts')
                            if k in it} for it in card['items']]
    evidence=body.get('current_product_evidence',{})
    for product in evidence.get('products',[]):
        if product.get('kind')!='route':
            continue
        removed=[]
        if sequence:=product.get('overnight_sequence'):
            # Keep exact nights and both adjacent labels even in a short exchange.
            for key in ('different_label_from_previous_night_on_days','reference_label_changes','same_label_after_gap_nights'):
                sequence.pop(key,None)
        facts=product.get('facts',[])
        if not product.get('group_evidence') and any(f['key']=='group_terms' for f in facts):
            product['facts']=[f for f in facts if f['key']!='group_terms']
            removed.append('group_terms')
        if removed:
            product['on_request']={'fields':removed,
                'scope':'Use read_catalog for details or present a listed direct answer. '
                        'No seat inventory or hold service is connected. Adding a traveller needs a fresh availability check.'}
    return view


def overnight_text(itinerary,locations,locale):
    """Only map exact reviewed lodging labels on the requested itinerary.
    Adjacent stays merge. Returning after a different stop creates a new span."""
    days=itinerary['days']
    if itinerary['overnight_sequence'].get('status')!='success' or len(days)<2:
        return None
    spans=[]
    for night,row in enumerate(days[:-1],1):
        stay=row['overnight']
        label=stay.get('value')
        if (row['day']!=night or stay.get('state')!='known' or
                not isinstance(label,str) or not locations.get(label,{}).get(locale)):
            return None
        if spans and spans[-1][2]==label:
            spans[-1][1]=night
        else:
            spans.append([night,night,label])
    stops=[]
    for first,last,key in spans:
        span=f'{first}–{last}' if last!=first else str(first)
        place=locations[key][locale]
        if locale=='en':
            stops.append(('Night ' if last==first else 'Nights ')+span+' in '+place)
        else:
            stops.append('第'+span+'晚'+place)
    if locale=='en':
        return ', '.join(stops)+'. These are reference stops. Actual hotels and room changes still need confirmation.'
    if locale=='zh_hans':
        return '参考住宿顺序是'+ '、'.join(stops)+'。实际酒店和换房安排还要按团期确认。'
    return '參考住宿順序是'+ '、'.join(stops)+'。實際飯店和換房安排還要按團期確認。'


def picture_menu(service, pid, sections):
    """Use the same products, mode, language and keys as the actual presenter."""
    variants={}
    for language in ('zh','en'):
        intro=service.introduce([pid],language)
        for key,item in groups(intro).items():
            variants.setdefault(key,{})[language]=item['text'][:55]
    for key,item in sections.items():
        if item['product_id']==pid and service.mode in item['modes']:
            variants[key]={k:v[:55] for k,v in item['text'].items()}
    return variants


def brief(snapshot, mode, data, focus):
    """Only scoped public material already available in this release and mode."""
    from beta.catalog_service import CatalogService
    from beta.scoped_rules import permission_denied
    routes = data.get('current_product_evidence',{}).get('products',[])
    sections = {}
    conditions = {}
    if not focus:
        return
    prior=focus.get('turn_task',{}).get('last_questions_only',[])
    if focus.get('turn_task') and _guest_continuation(snapshot['config'],mode,focus):
        # Move unindexed outreach into the same decision as the current guest.
        # A missing receipt is not evidence that no question was asked. The
        # caller still places the most recent reply beside the method itself.
        task=focus['turn_task']
        contact=focus.get('current_guest',{}).get('contact',{})
        history=contact.get('recent_endings_as_history') or []
        if 'first_invitation' in contact and len(history)>1:
            task['earlier_endings_as_history_only']=history[1:]
            contact['recent_endings_as_history']=history[:1]
        task['decision']=(
            'Read the whole exchange, including earlier outreach. No receipt does not mean no invitation. '
            'An available action only shows permission. What will the guest do next? '
            'Distinguish who is travelling, a joint decision, and an actual request to send something here. '
            'Keep the offer useful even when the conversation stays here.')
    service = None
    for product in routes:
        pid = product.get('id')
        if not pid or product.get('kind')!='route' or any(
                permission_denied(snapshot,t,[pid],mode) for t in ('read_catalog','present')):
            continue
        if service is None:
            service=CatalogService(snapshot['catalog'],mode=mode)
        # A compact background can omit facts that justified the advisor's
        # last question. Retrieve the scoped lines again, never the old answer.
        if set(prior).intersection({'composition','travel_document_type'}):
            from beta.advisor_delivery import service_options,valid_for_product
            entity=service.entities.get(pid)
            fields=service_options(entity or {},snapshot,mode).get('reply_fields',{})
            answers=snapshot['config']['delivery_choices']['answers']
            eligible={key:row['meaning'] for key,row in fields.items()
                      if set(row['covers']).intersection({'age','eligibility'})
                      and valid_for_product(answers[key.removeprefix('answer.')],entity)}
            if eligible:
                conditions[pid]=eligible
        # Only advertise the distinct supported language variants.
        variants = picture_menu(service,pid,snapshot['config']['delivery_choices'].get('sections',{}))
        if variants:
            sections[pid]=variants
    if sections:
        focus['picture_sections']=sections
    rules=snapshot['config']['delivery_choices'].get('practice',[])
    if rules and (cue:=practice_for_turn(rules,mode,data,focus,routes)):
        focus['service_practice']=cue
    if conditions:
        focus['conditional_replies']={
            'reply_fields_by_route':conditions,
            'scope':'Applicable options only. Use reviewed fields together without related_advice or follow_up. '
                    'A maximum includes the boundary itself. A strict upper bound says nothing about a minimum. '
                    'When two conditions remain possible, leave them open and clarify only the deciding distinction.'}
    focus['desk_now']={
        'reply_options':{k:v['text']['zh_hant'] for k,v in snapshot['config']['delivery_choices'].get('short_replies',{}).items() if v['topic']},
        'my_previous_question_topics':prior,
        'invitation_recorded':bool(data.get('recorded_contact_invitations') or data.get('invitation_history',{}).get('has_older')),
        'work_in_this_chat':'Use a listed share_overview for a requested recap, or summarize verified points here. An offer alone needs no recap. '
                            'A price needs quote. For an unverified question record the gap if needed. '
                            'This trial has no assigned person for future checks. A request for review does not promise a reply.',
        'choice':'If the guest is answering my question, carry on with what is still useful. Read the last exchange. '
                 'Distinguish an answer to you, a specific question, an opportunity to help decide and a wish to stop.'}
