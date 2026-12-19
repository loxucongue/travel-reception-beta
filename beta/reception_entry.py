"""Frozen rehearsal entry and delivery scopes. Guest speech never grants access."""
from pydantic import BaseModel, ConfigDict, Field
from beta.scoped_rules import permission_denied


class EntryPoint(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    mode: str
    market: str = ''
    products: list[str] = Field(min_length=1, max_length=3)
    # Exact public campaign labels can supply search candidates, never a market.
    labels: list[str] = Field(default_factory=list, max_length=12)
    source: str = Field(min_length=1, max_length=240)


class Topic(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    topic_id: str = Field(min_length=1, max_length=100)
    when: str = Field(min_length=1, max_length=600)
    angle: str = Field(min_length=1, max_length=600)
    material_ids: list[str] = Field(default_factory=list, max_length=1)
    fact_ids: list[str] = Field(default_factory=list, max_length=3)


def entry_fields(snapshot, mode, market='', entry_id=''):
    """Shared between API, historical-prefix audit and full conversation replay."""
    cfg = snapshot['config']
    if mode not in cfg['modes'] or market and market not in cfg['modes'][mode].get('markets', {}):
        raise ValueError('Unknown mode or market')
    fields = {'market': market} if market else {}
    if entry_id:
        entry = cfg.get('entry_points', {}).get(entry_id)
        if not entry or (entry['mode'], entry['market']) != (mode, market):
            raise ValueError('Entry does not match the frozen market and mode')
        fields['entry_id'] = entry_id
    return fields


def validate_services(snapshot):
    cfg = snapshot['config']
    if cfg['policy'].get('followup_opportunities') and (
            not cfg['policy'].get('silence_evaluation_enabled')
            or not {'schedule_followup','present'}<=set(cfg['tools'])):
        raise ValueError('Automatic reviews require enabled followups and presentation')
    if not any(cfg.get(k) for k in ('entry_points', 'short_intro_slots', 'followup_topics')):
        return
    cat = snapshot['catalog']
    routes = {e['id']:e for e in cat['entities'] if e['kind']=='route' and e['status']=='approved'}
    assets = {a['id']:a for a in cat['materials'] if a['status']=='approved'
              and a['usage_permission']['state']=='known' and a['usage_permission']['value'] is True}
    for key, entry in cfg.get('entry_points', {}).items():
        ids = entry['products']
        if (not key.strip() or len(set(ids)) != len(ids) or set(ids)-routes.keys()
                or not all(any(p['product_id']==pid and p['status']=='approved'
                               and (not p['service_modes'] or entry['mode'] in p['service_modes'])
                               for p in cat['introductions']) for pid in ids)):
            raise ValueError('Invalid entry product scope')
        entry_fields(snapshot, entry['mode'], entry['market'], key)
        if any(not label.strip() or len(label)>180 for label in entry['labels']):
            raise ValueError('Invalid entry label')
        if ('read_catalog' not in cfg['tools'] or
                permission_denied(snapshot,'read_catalog',ids,entry['mode'])):
            raise ValueError('Entry products must be readable')
    for pid, slots in cfg.get('short_intro_slots', {}).items():
        packs = [p for p in cat['introductions'] if p['product_id']==pid and p['status']=='approved']
        if pid not in routes or len(packs)!=1:
            raise ValueError('Switch requires one approved package')
        items = packs[0]['items']
        if (not slots or slots!=sorted(set(slots)) or slots[0]<0 or slots[-1]>=len(items)
                or len(slots)>=len(items) or {items[i]['kind'] for i in slots} != {'fact','material'}):
            raise ValueError('Switch requires a shorter ordered selection of text and images')
    seen = set()
    for pid, topics in cfg.get('followup_topics', {}).items():
        if pid not in routes:
            raise ValueError('Invalid topic product')
        product = routes[pid]
        facts = {f['id'] for f in product['facts'] if f['status']=='approved' and f['audience']=='customer'}
        for topic in topics:
            key = (pid, topic['topic_id'])
            mids, fids = topic['material_ids'], topic['fact_ids']
            if (key in seen or not (mids or fids) or set(fids)-facts or len(set(fids))!=len(fids)
                    or any(i not in assets or i not in product['material_ids']
                           or pid not in assets[i]['entity_ids'] for i in mids)):
                raise ValueError(f'Invalid topic references {key}')
            seen.add(key)


def label_key(label):
    import unicodedata
    return ''.join(unicodedata.normalize('NFKC',label).casefold().split())


def entry_label_evidence(snapshot, session, source, excerpt):
    """A public product caption is not independent evidence of headcount."""
    scope=session.payload
    lines={label_key(line) for line in source.payload['content'].splitlines() if line.strip()}
    quote=label_key(excerpt)
    return any(label_key(text) in lines and quote in label_key(text)
               for item in snapshot['config'].get('entry_points',{}).values()
               if item['mode']==scope['mode'] and item['market']==scope.get('market','')
               for text in item['labels'])


def with_entry(snapshot, mode, context):
    """Only prefetch on a fresh inbound decision. Never modify trip or method_entity_ids."""
    entries = snapshot['config'].get('entry_points', {})
    if not entries or 'read_catalog' not in snapshot['config']['tools']:
        return context
    focus = context.get('conversation_focus', {})
    frame = focus.get('progress', {})
    if (not frame.get('inbound_event') or frame.get('trigger')!='guest_message'
            or context.get('method_entity_ids') or context.get('_search_region')
            or any(a['tool'] in ('read_catalog','search_catalog','compare_options','quote','present')
                   or (a['tool']=='update_trip' and a.get('arguments',{}).get('field')=='selected_route')
                   for a in context.get('current_turn_actions', ()))
            or context.get('advisor_collaboration') or context.get('human_control')):
        return context
    market, origin = context.get('market',''), context.get('entry_id','')
    entry_fields(snapshot, mode, market, origin)
    statements = focus.get('customer_statements_newest_first', [])
    if not statements or statements[0].get('event_id')!=frame['inbound_event']:
        return context
    group = set(frame.get('inbound_group', [frame['inbound_event']]))
    labels = {label_key(line) for item in statements if item['event_id'] in group
              for line in item['content'].splitlines() if line.strip()}
    # Whole-label lookup only supplies optional public references. It neither
    # classifies intent nor grants a tool, sets language or changes the guest.
    hits = [row for row in entries.values() if row['mode']==mode and row['market']==market
            and any(label_key(label) in labels for label in row['labels'])]
    first = frame.get('first_group', len(statements)==1 and not focus.get('older_customer_count')
                      and not focus.get('omitted_customer_event_ids') and not frame.get('advisor_side'))
    entry = entries.get(origin) if first else None
    ids = list(dict.fromkeys(pid for row in hits for pid in row['products']))
    supplied = entry['products'] if entry else []
    if not ids:
        if context.get('trip',{}).get('selected_route',{}).get('state')=='known' or context.get('trip',{}).get('discussing_routes'):
            return context
        ids = supplied
    if not ids or len(ids)>3 or permission_denied(snapshot,'read_catalog',ids,mode):
        return context
    return {**context,'entry_candidates':{
        'ids':ids, 'basis':'exact_catalog_label' if hits else 'rehearsal_entry',
        'different_entry_products':bool(hits and supplied and set(ids)!=set(supplied)),
        'scope':'Possible references only. Check the guest message, earlier discussion and conflicts. '
                'No selection, consent, origin, nationality, group size or service entitlement.'}}


def show_switch_choices(snapshot, mode, data):
    slots = snapshot['config'].get('short_intro_slots', {})
    if not slots or 'present' not in snapshot['config']['tools']:
        return
    focus = data.get('conversation_focus', {})
    if focus.get('progress', {}).get('trigger')!='guest_message':
        return
    prior = {r['product_id'] for r in data.get('recorded_introductions', [])
             if r.get('complete') and r.get('release_id')==data.get('active_release_id')}
    options = [p['id'] for p in data.get('current_product_evidence',{}).get('products',[])
               if p.get('available_introductions') and p['id'] in slots and prior-{p['id']}
               and p['id'] not in prior and not permission_denied(snapshot,'present',[p['id']],mode)]
    if options:
        focus['switch_options'] = {'products': options, 'introduction_variant':'switch',
            'use':'For an actual change after another introduction, a concise comparison may help. '
                  'This is not a completed full introduction. An ordinary question can be answered directly.'}


def introduction_slice(result, config, release_id, previous, matches, variant, limit):
    """Index receipts by original slots. A short switch never consumes an unseen slot."""
    items = result['items']
    total = len(items)
    shown = set()
    for record in matches:
        row = record.payload
        shown.update(row.get('shown_indices', range(row.get('start_item_index',0),
                         row.get('next_item_index',len(row.get('items',[]))))))
    if variant == 'switch':
        slots = config.get('short_intro_slots',{}).get(result['product_id'])
        if not slots or not any(
                r.payload.get('kind')=='introduction' and r.payload.get('release_id')==release_id
                and r.payload.get('product_id') and r.payload['product_id']!=result['product_id']
                and r.payload.get('complete') is True and r.payload.get('execution_state')=='recorded_for_rehearsal'
                for r in previous):
            return {'status':'not_applicable','reason':'no_applicable_switch',
                    'correction':'No display made. Use an available introduction or answer the specific question.'}
    else:
        slots = range(total)
    batch = [i for i in slots if i not in shown][:limit]
    if not batch:
        return {'status':'success','kind':'introduction','already_presented':True,
                'complete':len(shown)==total,'items':[]}
    shown.update(batch)
    offset = next((i for i in range(total) if i not in shown),total)
    return {**result,'items':[items[i] for i in batch], 'shown_indices':batch,
            'introduction_variant':variant,'start_item_index':batch[0],
            'next_item_index':offset,'total_items':total,'complete':offset==total}


def service_brief(snapshot, mode, data, focus):
    """Give the advisor source-bound possibilities rather than a mandatory funnel."""
    cfg = snapshot['config']
    shown = focus.get('current_guest',{}).get('delivery',{}).get('shown_by_product', {})
    options = {}
    for product in data.get('current_product_evidence',{}).get('products',[]):
        if product.get('kind')!='route':
            continue
        pid=product['id']
        if any(tool not in cfg['tools'] or permission_denied(snapshot,tool,[pid],mode)
               for tool in ('read_catalog','present')):
            continue
        entry={}
        receipt=shown.get(pid,{})
        if receipt.get('full_intro_seen'):
            entry['intro']='already shown'
        elif product.get('available_introductions'):
            entry['intro']='remaining items' if receipt.get('latest_intro') else 'ordered introduction'
        if receipt.get('quote_seen'):
            entry['price']='already displayed for earlier conditions'
        elif receipt.get('unpriced_notice_seen'):
            entry['price']='only a gap was explained'
        if cfg.get('party_comparison') and 'quote' in cfg['tools'] and not permission_denied(snapshot,'quote',[pid],mode):
            # Surface the calculator, not its answers. Public band boundaries
            # guide which adult scenarios are worth comparing. Never assume
            # prices, eligibility, or the customer's headcount from this.
            bands={}
            for offer in snapshot['catalog'].get('prices',[]):
                if (offer['product_id']==pid and offer['status']=='approved' and offer['audience']=='customer'
                        and offer['kind']=='retail' and offer.get('unit')=='person'
                        and offer.get('valid_from') and offer.get('valid_until')
                        and offer['valid_until']>=data['current_product_evidence']['as_of']
                        and offer.get('party_min') and offer['group_type'] in ('shared','private')):
                    bands.setdefault(offer['group_type'],set()).add(offer['party_min'])
            if bands:
                entry['calculator_scenarios_only']={k:sorted(v) for k,v in bands.items() if len(v)>1}
                if not entry['calculator_scenarios_only']:
                    del entry['calculator_scenarios_only']
        if entry:
            options[pid]=entry
    if not options:
        return
    brief={'by_product':options}
    if any('calculator_scenarios_only' in row for row in options.values()):
        brief['compare_if_useful']=('For a budget decision, quote.compare_party_sizes can check several adult '
            'examples together under one arrangement. Include the current party when known. '
            'Scenario anchors are not departures, offers or guest facts. Use only calculated differences.')
    # Guided delivery keeps the exchange itself and its applicable methods
    # together. A prior display on its own is not evidence of a decision.
    if (not (cfg.get('delivery_choices') or {}).get('guided_delivery')
            and any(r.get('intro')=='already shown' for r in options.values())):
        brief['next_step']=('Build on what they saw. If they are deciding with someone else, offer one useful '
            'thing to make sharing or comparing easier. A companion mentioned in passing needs no such pitch.'
            if focus.get('contact_choices') else 'Continue here with their remaining question or allow a pause.')
    focus['service_options']=brief
