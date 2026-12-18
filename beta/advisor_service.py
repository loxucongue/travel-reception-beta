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
    for item in intro['items']:
        if item['kind'] == 'material':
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
    # A portable, in-chat reference. Use only a matched map and scenic photo,
    # in display order. No inferred flights, live prices or external delivery.
    if 'overview' in blocks and 'scene' in blocks:
        selected=[blocks['overview'],blocks['scene']]
        if selected[0]['material_ids']!=selected[1]['material_ids']:
            blocks['share_overview']=dict(
                material_ids=[v['material_ids'][0] for v in selected],
                fact_id=selected[0]['fact_id'],fact_ids=[v['fact_id'] for v in selected],
                text='\n\n'.join(v['text'] for v in selected),
                item_ids=[i for v in selected for i in v['item_ids']])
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
        result['detail'] = receipt
        result['cards'][0]['field_provenance']['reason'] = dict(origin='approved_section' if row else 'approved_introduction',verified=True,**receipt)
    return result


def detail_tool(lang):
    return {'type':'function','function':{
        'name':'show_detail',
        'description':'Show a reviewed photo group with its own wording. This completes the reply. Set more_questions only if the guest also has another request. share_overview is a forwardable map and scenery card here (no price). '
                      'Choose an available section for a specific request or a helpful new topic. '
                      'For the entire route use show_introduction. After a receipt, avoid repeating its text.',
        'parameters':{'type':'object','properties':{
            'product_id':{'type':'string'},'more_questions':{'type':'boolean'},'section':{'type':'string','description':'Key in the route’s picture_sections.'},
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
            schema['required'].append('invitation')
            fn['description']='Choose a reviewed benefit after a quote and one permitted invitation, or wait.'
            result.append(tool)
    return result


def continuation(snapshot,mode,history):
    """A visible reviewed question can offer one scoped clarification, never a finding."""
    from beta.scoped_rules import permission_denied
    last=next((msg.payload for msg in reversed(history) if msg.payload.get('role')=='assistant'),{})
    locale=last.get('reply_locale')
    result={'locale':locale} if locale in ('zh_hant','zh_hans','en') else {}
    receipt=last.get('source_receipt') or {}
    if receipt.get('release_digest')!=snapshot.get('digest'):
        return result
    answers=snapshot['config']['delivery_choices']['answers']
    for key,proof in receipt.get('fields',{}).items():
        line=answers.get(key.removeprefix('answer.'),{})
        if not line.get('clarify_with') or not isinstance(proof,dict) or not proof.get('question'):
            continue
        pid=line['product_id']
        if (mode in line['modes'] and pid==receipt.get('product_id')
                and proof.get('public_digest')==line['public_digest']
                and not any(permission_denied(snapshot,t,[pid],mode) for t in ('read_catalog','present'))):
            result['clarification']=line['clarify_with']
    return result


def short_menu(config,props,previous=None):
    options=config['delivery_choices']['short_replies']
    fields={'choice':{'type':'string','enum':[key for key,item in options.items()
                                if item['topic'] or 'invitation' in props]},
            'locale':{'type':'string','enum':['zh_hant','zh_hans','en']}}
    previous=previous or {}
    if previous.get('locale') in fields['locale']['enum']:
        fields['locale']['description']='Continue in '+previous['locale']+' unless the guest switches language or requests a change.'
        fields['locale']['enum'].insert(0,'same')
        fields['locale']['default']=previous['locale']
    if previous.get('clarification'):
        key=previous['clarification']
        fields['choice']['enum'].insert(0,'answer.'+key)
        fields['choice']['description']=('If the last eligibility question remains open (a maximum includes its endpoint), '
            'choose answer.'+key+' to ask only the missing distinction: '+config['delivery_choices']['answers'][key]['text']['en'])
    if 'invitation' in props:
        fields['invitation']=props['invitation']
    return {'type':'function','function':{
        'name':'quick_reply',
        'description':'Deliver one complete short chat turn in the selected language (see reply_options). '
                      'Ideal for carrying on after the guest answers you or after a display. '
                      'Choose a useful unanswered question. A sharing offer requires a guest planning to discuss or forward material. It may add one '
                      'permitted invitation ID after loading contact. For an actual enquiry, answer it first.',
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
        if not line or not line.get('ask_for') or 'invitation' in raw:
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


def desk_projection(data):
    """No automatic room analysis or group-size pitch after each answer.
    Public terms are still available by ID and through explicit read_catalog calls.
    Keep fresh tool results and the persisted records untouched.
    """
    from copy import deepcopy
    view=deepcopy(data)
    evidence=view.get('data',view).get('current_product_evidence',{})
    for product in evidence.get('products',[]):
        if product.get('kind')!='route':
            continue
        removed=[]
        if sequence:=product.get('overnight_sequence'):
            # Keep exact nights and both adjacent labels even in a short exchange.
            for key in ('different_label_from_previous_night_on_days','reference_label_changes','same_label_after_gap_nights'):
                sequence.pop(key,None)
        facts=product.get('facts',[])
        if any(f['key']=='group_terms' for f in facts):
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
        variants = {}
        for language in ('zh','en'):
            for key,item in groups(service.introduce([pid],language)).items():
                variants.setdefault(key,{})[language]=item['text'][:35]
        for key,item in snapshot['config']['delivery_choices'].get('sections',{}).items():
            if item['product_id']==pid and mode in item['modes']:
                variants[key]={k:v[:55] for k,v in item['text'].items()}
        if variants:
            sections[pid]=variants
    if sections:
        focus['picture_sections']=sections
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
        'work_in_this_chat':'If actually asked for a recap, show_detail with share_overview provides a forwardable card. An offer alone needs no recap. '
                            'A price needs quote. For an unverified question record the gap if needed. '
                            'This trial has no assigned person for future checks. A request for review does not promise a reply.',
        'choice':'If the guest is answering my question, carry on with what is still useful. Read the last exchange. '
                 'Distinguish an answer to you, a specific question, an opportunity to help decide and a wish to stop.'}
