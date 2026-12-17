"""Auditable actions chosen by the advisor, with release-owned consumer wording.

These options are deliberately limited to trial releases. They are offered by
product and permission, never by matching guest or model text. Keep the
original tool input, committed text and supporting facts independently.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from beta.catalog_actions import Commitment, Present
from beta.config import digest


class Wording(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    zh_hant: str = Field(min_length=1, max_length=360)
    zh_hans: str = Field(min_length=1, max_length=360)
    en: str = Field(min_length=1, max_length=540)


class Channel(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=40)
    modes: list[str] = Field(min_length=1)
    question: Wording
    display: Wording

    @model_validator(mode='after')
    def explicit_request(self):
        # Validate the authored data. No interpretation or editing of guest or advisor text.
        if self.display.en!=self.name or any(
                label.count('{channel}')!=1 or
                any(x in label.replace('{channel}', '') for x in ('{','}'))
                for label in self.question.model_dump().values()):
            raise ValueError('Declare one channel slot and a matching public contact name')
        return self


def contact_question(item, locale):
    template=item['question'].get(locale)
    if template:
        return template.replace('{channel}',item['display'][locale])


class ServiceLine(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: Wording
    modes: list[str] = Field(min_length=1)
    # The binding covers every public fact used to approve this answer,
    # including negative scope. New or altered qualifications require review.
    product_id: str
    fact_ids: list[str] = Field(min_length=1)
    public_digest: str = Field(pattern='^[0-9a-f]{64}$')
    dimensions: list[str] = Field(min_length=1, max_length=12)


class DeliveryChoices(BaseModel):
    model_config = ConfigDict(extra='forbid')
    channels: dict[str,Channel] = Field(min_length=1)
    answers: dict[str,ServiceLine] = Field(min_length=1)

    @model_validator(mode='after')
    def identifiers(self):
        for key in [*self.answers,*self.channels]:
            if not key.isascii() or not key.isidentifier() or len(key)>64:
                raise ValueError('Expected short symbolic option IDs')
        return self


CORE_FIELDS=frozenset(Present.model_json_schema()['properties']['reply_fields']['items']['enum'])


class DeliveryPresent(Present):
    invitation_is_id=True
    other_commitments: list[Commitment] = Field(default_factory=list, max_length=4)
    # The dynamic allow-list is compiled into the frozen tool schema. A guessed
    # ID must also pass the in-transaction product, language and source checks.
    reply_fields: list[str] = Field(default_factory=list, max_length=8)
    chinese_script: Literal['Hant','Hans'] | None = None

    @model_validator(mode='after')
    def language_for_fields(self):
        if self.chinese_script and (self.display_language!='zh' or not (
                self.invitation or any(key.startswith('answer.') or key=='local_start_needed' for key in self.reply_fields))):
            raise ValueError('Choose Chinese script only for a Chinese contact request or approved answer')
        if self.other_commitments:
            if self.kind!='consultation' or not self.commitment:
                raise ValueError('Use additional commitments for a consultation with a first promise')
            excerpts=[p.excerpt.strip() for p in [self.commitment,*self.other_commitments]]
            if len(set(excerpts))!=len(excerpts) or not all(t and t in self.customer_message for t in excerpts):
                raise ValueError('Separate promises must be distinct exact clauses of the actual message')
        existing=CORE_FIELDS
        for key in self.reply_fields:
            if key not in existing and key!='local_start_needed' and not key.startswith('answer.'):
                raise ValueError('Choose an available product field')
        return self


def edition(config, mode, args):
    if args.get('display_language')=='en':
        return 'en'
    script=args.get('chinese_script') or config['modes'][mode].get('chinese_script')
    return 'zh_hans' if script=='Hans' else 'zh_hant'


def public_basis(product):
    return digest({'id':product['id'],'supplier':product.get('supplier_id'),
                   'destinations':product.get('destination_ids',[]),
                   'facts':product.get('facts',[]),
                   'rules':[r for r in product.get('applicable_rules',[]) if r.get('kind')!='method']})


def valid_for_product(row, product):
    if not product or product.get('kind')!='route' or product['id']!=row['product_id']:
        return False
    facts={f['id'] for f in product.get('facts',[]) if f.get('evidence')}
    return (bool(row['fact_ids']) and set(row['fact_ids'])<=facts
            and public_basis(product)==row['public_digest'])


def check_options(snapshot):
    from beta.catalog_service import CatalogService
    from beta.scoped_rules import permission_denied
    cfg=snapshot['config']
    options=cfg['delivery_choices']
    if not snapshot['trial_only'] or not cfg.get('consultation_closing') or not {'read_catalog','present'}<=set(cfg['tools']):
        raise ValueError('Unapproved delivery choices require the isolated consultation trial')
    services={}
    for channel in options['channels'].values():
        if any(not cfg['modes'].get(m,{}).get('proactive_contact') for m in channel['modes']):
            raise ValueError('Contact request offered outside the allowed service mode')
    for key,row in options['answers'].items():
        for mode in row['modes']:
            pid=row['product_id']
            if mode not in cfg['modes'] or any(permission_denied(snapshot,t,[pid],mode)
                                               for t in ('read_catalog','present')):
                raise ValueError('Unknown or forbidden customer answer scope')
            if mode not in services:
                services[mode]=CatalogService(snapshot['catalog'],mode=mode)
            if not valid_for_product(row,services[mode].entities.get(pid)):
                raise ValueError(f'Customer answer {key} needs review for {mode} and {pid}')



def tool_choices(contracts, options):
    """Constrain the public contract to the available action vocabulary."""
    spec=next(item['function'] for item in contracts if item['function']['name']=='present')
    props=spec['parameters']['properties']
    props['kind']['enum'].remove('contact_invitation')
    props['other_commitments']={'type':'array','items':{'$ref':'#/$defs/Commitment'},'maxItems':4,
        'description':'If making more than one firm promise in a consultation, save the first exact clause '
                      'in commitment and the other distinct clauses here. An offer alone creates no work.'}
    props['chinese_script']={'type':'string','enum':['Hans','Hant'],
                             'description':'Optional for approved answer or channel wording in Chinese. Match this guest.'}
    props['invitation']={'type':'string','enum':list(options['channels']),
        'description':'Optional. ID of an explicit contact question from contact_choices. '
                      'Include only when you want to ask for off-platform contact now. '
                      'An offer to help in this chat is ordinary customer_message only.'}
    props['customer_message']['description']=(
        'Your own words for a consultation. Put the benefit here. The separate invitation ID, if any, '
        'will add the full contact question itself. Keep a natural offer here when no exchange is needed.')
    props['reply_fields']['items']['enum'].append('local_start_needed')
    # A particular answer belongs to one product. Route-specific choices are
    # in the read result, not a global enum of every destination and market.
    props['reply_fields']['items']={'anyOf':[props['reply_fields']['items'],
        {'type':'string','pattern':r'^answer\.[a-zA-Z_][a-zA-Z_0-9]*$'}]}
    props['reply_fields']['description']=(
        'For kind=reply. Copy matching answer IDs from the exact product. May combine with quote_source_id. '
        'Use local_start_needed to explain missing local dates when no service start is known. '
        'Use stay_pattern for hotel changes and tip for unknown tips.')
    spec['description']=(
        'Choose what to deliver. Introduction or quote displays a card. For price with relevant service terms, '
        'reply can combine the quote_source_id and chosen reply_fields for one product in ids. '
        'For a free answer choose consultation, customer_message and applicable ids. Add a commitment for a '
        'promise to deliver, including a concrete promise on receipt of contact. '
        'Choose invitation only for an actual contact request. Both reply and consultation finish this turn. '
        'For an acknowledgement after receipt use contact_receipt. For task progress use work_status. '
        'For an estimated trip use reply and calendar_source_id. Choose display_language.')
    return contracts


def contact_choices(config, mode, data, permission):
    if (permission or data.get('recorded_contact_invitations') or data.get('invitation_history',{}).get('has_older')
            or data.get('advisor_collaboration') or data.get('human_control')):
        return {}
    return {key:row['name'] for key,row in config['delivery_choices']['channels'].items()
            if mode in row['modes'] and config['modes'][mode]['proactive_contact']}


def visible_contracts(contracts, config, mode, runtime):
    # The release declares the complete vocabulary. A provider sees only
    # options actually available at the current step of this conversation.
    if not config.get('delivery_choices'):
        return contracts
    from copy import deepcopy
    choices=contact_choices(config,mode,runtime,runtime.get('_invitation_permission'))
    active=[]
    for spec in contracts:
        if spec['function']['name']=='present':
            spec=deepcopy(spec)
            props=spec['function']['parameters']['properties']
            if choices:
                props['invitation']['enum']=sorted(choices)
            else:
                props.pop('invitation',None)
        active.append(spec)
    return active


def contact_action(config, mode, args):
    """Never turn an arbitrary string about helping into contact history."""
    if args.get('kind')=='contact_invitation':
        return {'status':'not_applicable','reason':'choose_contact_action',
                'correction':'Use consultation with your message. Add an invitation ID only for a contact question.'}
    key=args.get('invitation')
    if not key:
        return None
    item=config['delivery_choices']['channels'].get(key)
    if not item or mode not in item['modes']:
        return {'status':'not_applicable','reason':'unknown_contact_choice',
                'correction':'Nothing shown. Offer help in customer_message. Only an explicit request '
                             'for contact details uses one of this mode’s contact_choices IDs.'}
    lang=edition(config,mode,args)
    args['invitation']=contact_question(item,lang)
    args['contact_choice']={'option':key,'channel':item['name'],'locale':lang,
                            'question':args['invitation']}
    return None


def service_options(item, snapshot, mode):
    """Supply only the reviewed lines matching the inspected product facts.

    Prefer the source IDs in the view. Scope and release checks run again
    against the authorized public record at the point of delivery.
    """
    from beta.scoped_rules import permission_denied
    cfg=snapshot['config']
    pid=item.get('id')
    if (not pid or 'delivery_choices' not in cfg or
            any(tool not in cfg['tools'] or permission_denied(snapshot,tool,[pid],mode)
                for tool in ('read_catalog','present'))):
        return {}
    visible={f.get('id') for f in item.get('facts',[])}
    by_product={}
    for key,line in cfg['delivery_choices']['answers'].items():
        if pid!=line['product_id'] or mode not in line['modes']:
            continue
        if not set(line['fact_ids'])<=visible:
            continue
        by_product['answer.'+key]=dict(
            covers=line['dimensions'], fact_ids=line['fact_ids'],
            meaning=line['text']['en'])
    if not by_product:
        return {}
    return {'product_id':pid,'reply_fields':by_product,
            'use':'For this product only. Select one or more of these fields for present(kind=reply). '
                  'Choose the guest language. Who pays and who arranges a service are different questions.'}


def dated_connection(trip, locale):
    from beta.search_evidence import local_request
    stay=local_request(trip)
    if not stay or not isinstance(stay['guest_stated_local_days'],int):
        return
    if any((v.get('value') or {}).get('meaning')=='local_service' and v.get('state')=='known'
           for v in trip.get('dates',{}).values() if isinstance(v.get('value'),dict)):
        return
    days=stay['guest_stated_local_days']
    content={'zh_hant':f'您想在當地玩 {days} 天，我先把路上的時間分開看。要確認排不排得下，還得看您幾點到、哪天開始走行程，還有回程的時間喔。',
             'zh_hans':f'您想在当地玩 {days} 天，我先把路上的时间分开看。要确认排不排得下，还得看您几点到、哪天开始走行程，还有回程的时间。',
             'en':f'You’d like {days} {"day" if days==1 else "days"} on the ground. Whether that fits depends on when you arrive, when the tour starts and when you need to leave.'}
    return content[locale],{'guest_event_id':stay['guest_event_id'],'days':days,'locale':locale}


def answer_field(config,mode,args,field,product,trip):
    locale=edition(config,mode,args)
    if field=='local_start_needed' and product.get('kind')=='route':
        return dated_connection(trip,locale)
    line=config['delivery_choices']['answers'].get(field.removeprefix('answer.'))
    if (not line or mode not in line['modes'] or not valid_for_product(line,product)):
        return
    return line['text'][locale],{'public_digest':line['public_digest'],'fact_ids':line['fact_ids'],'locale':locale}


def advise(snapshot,mode,runtime,data,focus):
    """Offer the same capabilities on the first call and after a tool result."""
    cfg=snapshot['config']
    place=focus if focus is not None else data
    contact=place.get('current_guest',{}).get('contact',{})
    permission=runtime.get('_invitation_permission') or contact.get('blocked')
    available=contact_choices(cfg,mode,data,permission)
    if available:
        place['contact_choices']=available
    exchange=place.get('next_exchange',{})
    moment=exchange.get('if_the_guest_is_taking_the_material_to_others')
    if moment:
        if available:
            moment['available_action']={'tool':'present','kind':'consultation',
                                        'invitation':'choose one contact_choices ID if helpful'}
        else:
            moment.pop('available_action',None)
    stay=place.get('transport_and_stay',{})
    if stay and not stay.get('guest_local_start_sources'):
        stay['if_asked_to_confirm_fit']={
            'available_reply_field':'local_start_needed',
            'scope':'A tour length and a train number do not show when the first tour day begins. '
                    'Offer to check the connection without assuming a countable day or a buffer.'}
    for item in data.get('current_product_evidence',{}).get('products',[]):
        options=service_options(item,snapshot,mode)
        if options:
            item['direct_answers']=options


def distinct_evidence(view):
    """Index which facts were actually returned per product, not across siblings."""
    index={}
    for item in view.get('items',[]):
        if item.get('kind')!='route' or not item.get('id'):
            continue
        fields={q['key'] for q in item.get('facts',[]) if q.get('key')}
        index[item['id']]={'returned':fields}
    if len(index)<2:
        return
    different=set.union(*(x['returned'] for x in index.values())) - set.intersection(
        *(x['returned'] for x in index.values()))
    if different:
        view['separate_product_terms']={
            'scope':'Each list belongs to just this ID. Missing here means not established, never fill from another listing.',
            'by_product':{pid:{'specific_to_this_view':sorted(item['returned'] & different),
                               'unconfirmed_here':sorted(different - item['returned'])}
                          for pid,item in index.items()}}
