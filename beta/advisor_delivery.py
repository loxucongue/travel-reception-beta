"""Auditable actions chosen by the advisor, with release-owned consumer wording.

These options are deliberately limited to trial releases. They are offered by
product and permission, never by matching guest or model text. Keep the
original tool input, committed text and supporting facts independently.
"""
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from beta.catalog_actions import Commitment, Present
from beta.config import digest
from beta.verification_delivery import Verification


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


def contact_question(item, locale, config=None):
    template=item['question'].get(locale)
    if template:
        return template.replace('{channel}',item['display'][locale])
    pack=(config or {}).get('locale_resources',{}).get(locale)
    if pack and 'invite' in pack['messages']:
        from beta.locale_rendering import message
        return message(pack,'invite',channel=item['name'])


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
    # Optional actions belong to the selected wording, never to an inferred intent.
    ask_for: str = Field('', exclude_if=lambda v:not v)
    promise_here: bool = Field(False, strict=True, exclude_if=lambda v:not v)
    fields_only: bool = Field(False, strict=True, exclude_if=lambda v:not v)
    clarify_with: str = Field('',exclude_if=lambda v:not v)


class ReviewedSection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_id: str = Field(min_length=1)
    modes: list[str] = Field(min_length=1)
    fact_id: str = Field(min_length=1)
    material_ids: list[str] = Field(min_length=1, max_length=4)
    text: dict[Literal['zh','en'],str] = Field(min_length=1)
    basis: str = Field(pattern='^[0-9a-f]{64}$')


class ShortReply(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: Wording
    topic: Literal['composition','party_size','dates','interests',''] = ''
    after_quote: bool = Field(False,strict=True,exclude_if=lambda v:not v)


class SalesPractice(BaseModel):
    """Advice chosen by the last receipt, never by matching a guest's words."""
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)
    products: list[str] = Field(min_length=1)
    modes: list[str] = Field(min_length=1)
    after_intro: str = Field(min_length=1,max_length=500)
    after_question: str = Field(min_length=1,max_length=500)
    after_quote: str = Field(min_length=1,max_length=500)
    after_return: str = Field('',max_length=500,exclude_if=lambda v:not v)


class DeliveryChoices(BaseModel):
    advisor_decision: bool = Field(False, strict=True, exclude_if=lambda v:not v)
    closings: dict[str,Wording] = Field(default_factory=dict,exclude_if=lambda v:not v)
    single_delivery: bool = Field(False, strict=True, exclude_if=lambda v:not v)
    practice: list[SalesPractice] = Field(default_factory=list,exclude_if=lambda v:not v)
    stay_locations: dict[str,Wording] = Field(default_factory=dict,exclude_if=lambda v:not v)
    short_replies: dict[str,ShortReply] = Field(default_factory=dict,exclude_if=lambda v:not v)
    sections: dict[str,ReviewedSection] = Field(default_factory=dict,exclude_if=lambda v:not v)
    reviewed_service_actions: bool = Field(False, strict=True, exclude_if=lambda v:not v)
    reviewed_photos_only: bool = Field(False, strict=True, exclude_if=lambda enabled:not enabled)
    self_service: bool = Field(False, strict=True, exclude_if=lambda enabled:not enabled)
    combined_answers: bool = Field(False, exclude_if=lambda enabled: not enabled)
    guided_delivery: bool = Field(False, strict=True, exclude_if=lambda enabled: not enabled)
    model_config = ConfigDict(extra='forbid')
    channels: dict[str,Channel] = Field(min_length=1)
    answers: dict[str,ServiceLine] = Field(min_length=1)

    @model_validator(mode='after')
    def identifiers(self):
        if self.closings and (not self.advisor_decision or any(not k.isidentifier() for k in self.closings)):
            raise ValueError('Use named social closings on the advisor trial')
        if self.advisor_decision and not (self.single_delivery and self.self_service):
            raise ValueError('The advisor trial requires single-owner self-service delivery')
        if self.single_delivery and not self.self_service:
            raise ValueError('Single-owner delivery requires a guided self-service trial')
        if self.stay_locations and not self.self_service:
            raise ValueError('Reviewed maps belong to a self-service trial')
        if any(r.after_quote and r.topic for r in self.short_replies.values()):
            raise ValueError('A quote invitation cannot also be a discovery question')
        if self.short_replies and (not self.self_service or any(not key.isidentifier() for key in self.short_replies)):
            raise ValueError('Use named conversation options only on a self-service desk')
        if self.self_service and (not self.guided_delivery or any(a.promise_here for a in self.answers.values())):
            raise ValueError('Unstaffed trial requires guided actions without deferred promises')
        if self.guided_delivery and not self.combined_answers:
            raise ValueError('Guided delivery requires combined answers')
        for line in self.answers.values():
            if line.clarify_with:
                target=self.answers.get(line.clarify_with)
                if not (self.self_service and target and line.fields_only and target.fields_only
                        and line.ask_for and line.ask_for==target.ask_for and not target.clarify_with
                        and line.product_id==target.product_id and line.public_digest==target.public_digest
                        and line.fact_ids==target.fact_ids and line.modes==target.modes):
                    raise ValueError('Clarification must have the same question, scope and sources')
            if line.ask_for or line.promise_here:
                if not self.guided_delivery or (line.ask_for and line.promise_here):
                    raise ValueError('Choose one guided action for each service line')
                if line.ask_for and (line.ask_for not in QUESTION_TOPICS or line.ask_for=='channel'):
                    raise ValueError('Use a supported travel question or a separate contact invitation')
                if line.promise_here and any(len(text)>240 for text in line.text.model_dump().values()):
                    raise ValueError('The complete promise must fit in one commitment excerpt')
        for key in [*self.answers,*self.channels]:
            if not key.isascii() or not key.isidentifier() or len(key)>64:
                raise ValueError('Expected short symbolic option IDs')
        return self


CORE_FIELDS=frozenset(Present.model_json_schema()['properties']['reply_fields']['items']['enum'])
QUESTION_TOPICS=frozenset(Present.model_json_schema()['properties']['asked_for']['items']['enum'])


class DeliveryPresent(Present):
    guided: ClassVar[bool] = False
    invitation_is_id=True
    related_advice: str = ''
    other_commitments: list[Commitment] = Field(default_factory=list, max_length=4)
    # The dynamic allow-list is compiled into the frozen tool schema. A guessed
    # ID must also pass the in-transaction product, language and source checks.
    reply_fields: list[str] = Field(default_factory=list, max_length=8)
    chinese_script: Literal['Hant','Hans'] | None = None

    @model_validator(mode='after')
    def language_for_fields(self):
        if self.related_advice and (self.kind != 'reply' or not self.related_advice.strip()):
            raise ValueError('Related advice belongs only to a verified reply')
        if self.chinese_script and self.display_language!='zh':
            raise ValueError('Chinese script requires a Chinese reply')
        if self.other_commitments:
            if (self.kind!='consultation' and not (self.guided and self.kind=='reply')) or not self.commitment:
                raise ValueError('Use additional commitments for a consultation with a first promise')
            excerpts=[p.excerpt.strip() for p in [self.commitment,*self.other_commitments]]
            if len(set(excerpts))!=len(excerpts) or not all(
                    t and any(t in text for text in self.commitment_texts()) for t in excerpts):
                raise ValueError('Separate promises must be distinct exact clauses of the actual message')
        existing=CORE_FIELDS
        for key in self.reply_fields:
            if key not in existing and key!='local_start_needed' and not key.startswith('answer.'):
                raise ValueError('Choose an available product field')
        return self


class GuidedPresent(DeliveryPresent):
    guided=True
    detail_key: str = Field('',max_length=64,exclude_if=lambda s:not s)
    more_questions: bool = Field(False,strict=True,exclude_if=lambda v:not v)

    @model_validator(mode='after')
    def exact_detail(self):
        if self.more_questions and not self.detail_key:
            raise ValueError('Only a reviewed photo section can continue for additional questions')
        if self.detail_key and (self.kind!='recommendation' or len(self.ids)!=1 or
                self.model_fields_set-{'ids','kind','display_language','detail_key','more_questions','chinese_script'}):
            raise ValueError('Choose one approved section without custom caption or extra actions')
        return self

    def commitment_texts(self):
        if self.kind=='reply' and not self.calendar_source_id and not self.local_span:
            return (self.related_advice, self.follow_up)
        return super().commitment_texts()


class SinglePresent(GuidedPresent):
    """Private executor fields. Only a checked consultation can populate these."""
    verification: Verification | None = Field(None, exclude_if=lambda value:value is None)
    contact_excerpt: str = Field('',max_length=600,exclude_if=lambda s:not s)
    reviewed_offer: str = Field('',max_length=64,exclude_if=lambda s:not s)
    attached_quote: str = Field('',max_length=200,exclude_if=lambda s:not s)

    @model_validator(mode='after')
    def one_author(self):
        if (self.contact_excerpt or self.reviewed_offer or self.attached_quote) and self.kind!='consultation':
            raise ValueError('Only a consultation supports a contact excerpt or a linked quote')
        if (self.contact_excerpt or self.reviewed_offer) and not self.invitation:
            raise ValueError('Contact evidence must have a selected channel')
        return self


def edition(config, mode, args):
    if args.get('display_language') and args['display_language']!='zh':
        return args['display_language']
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
    if options.get('reviewed_service_actions') and not (options.get('reviewed_photos_only')
            and options.get('short_replies') and 'wait' in cfg['tools']):
        raise ValueError('Service actions need reviewed pictures, short replies and permission to wait')
    if options.get('reviewed_photos_only') and not options.get('self_service'):
        raise ValueError('Reviewed photo delivery needs the section tool')
    assigned=set()
    for rule in options.get('practice',[]):
        for mode in rule['modes']:
            if not options.get('self_service') or mode not in cfg['modes']:
                raise ValueError('Practice requires a configured self-service scope')
            if mode not in services:
                services[mode]=CatalogService(snapshot['catalog'],mode=mode)
            for pid in rule['products']:
                if ((mode,pid) in assigned or services[mode].entities.get(pid,{}).get('kind')!='route'
                        or permission_denied(snapshot,'read_catalog',[pid],mode)):
                    raise ValueError('Ambiguous or unavailable sales practice')
                assigned.add((mode,pid))
    for channel in options['channels'].values():
        if any(not cfg['modes'].get(m,{}).get('proactive_contact') for m in channel['modes']):
            raise ValueError('Contact request offered outside the allowed service mode')
    for key,section in options.get('sections',{}).items():
        from beta.advisor_service import section_basis
        if not options.get('self_service') or not key.startswith('extra_') or not key.isidentifier():
            raise ValueError('Unexpected section key')
        for mode in section['modes']:
            pid=section['product_id']
            if mode not in cfg['modes'] or any(permission_denied(snapshot,t,[pid],mode)
                                               for t in ('read_catalog','present')):
                raise ValueError('Unavailable group scope')
            if mode not in services:
                services[mode]=CatalogService(snapshot['catalog'],mode=mode)
            if section_basis(services[mode],section)!=section['basis']:
                raise ValueError('Recheck the photos, terms and copy together')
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
    if options.get('combined_answers'):
        props['related_advice'] = {
            'type':'string', 'minLength':1,
            'description':'For kind=reply only. When the guest also needs guidance, answer the other part here. '
                          'This paragraph precedes the verified answer in ONE message. Leave amounts, date math '
                          'and service terms to their source fields. No promises or contact requests here.'}
    props['kind']['enum'].remove('contact_invitation')
    props['other_commitments']={'type':'array','items':{'$ref':'#/$defs/Commitment'},'maxItems':4,
        'description':'If making more than one firm promise in a consultation, save the first exact clause '
                      'in commitment and the other distinct clauses here. An offer alone creates no work.'}
    if options.get('guided_delivery'):
        for item in contracts:
            if item['function']['name']=='quote':
                quote_fields=item['function']['parameters']['properties']
                if 'compare_party_sizes' in quote_fields:
                    quote_fields['compare_party_sizes']['description']+=(
                        ' Use query_scope=current_trip even for alternative sizes. Only shared or private '
                        'within the same tariff. Choose reference only for a separate non-comparison example.')
        props['related_advice']['description']=(
            'For a separate concern in a reply. Use commitment for promised work and asked_for for questions. '
            'On a headcount comparison choose approved reply_fields instead of free prose.')
        props['commitment']['description']=(
            'Copy one exact future service clause in customer_message, related_advice or follow_up. '
            'Offers, existing displays and checks already recorded by a reply field need no extra task.')
        props['other_commitments']['description']='Additional distinct clauses in the same message, after commitment.'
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
        'Use reply_fields=[local_start_needed] without IDs to explain a missing tour start. '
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
    delivery=config.get('delivery_choices')
    if not delivery and not config.get('locale_resources'):
        return contracts
    from copy import deepcopy
    from beta.verification_delivery import offer, schema as verification_schema
    verification = (delivery and delivery.get('single_delivery') and delivery.get('self_service')
                    and offer(runtime, {tool['function']['name'] for tool in contracts}))
    choices=contact_choices(config,mode,runtime,runtime.get('_invitation_permission')) if delivery else {}
    active=[]
    for spec in contracts:
        if spec['function']['name']=='update_trip' and delivery and delivery.get('guided_delivery'):
            spec=deepcopy(spec)
            schema=spec['function']['parameters']
            props=schema['properties']
            # Explain the supported shapes in the per-turn view. Do not change
            # the stored tool schema of already frozen and reviewed releases.
            from beta.catalog_actions import _BUDGET_SHAPE, _DATE_SHAPE
            props['value']['description'] = props['value']['description'].replace(
                'Budget is {amount,currency,unit};', _BUDGET_SHAPE)
            props['date_choices']['description'] = props['date_choices']['description'].replace(
                ' with meaning, place and precision from customer evidence.', '. '+_DATE_SHAPE)
            schema['$defs']['TravelDateChoices']['description'] = (
                'One event. A window bounds that same event. Airport arrival, train departure, '
                'first touring day and return are separate calls with different topics, even in one sentence.')
            if config.get('connection_review'):
                from beta.catalog_actions import ConnectionUpdate
                props['replaces_event_id'] = ConnectionUpdate.model_json_schema()['properties']['replaces_event_id']
            props['request_review']['description'] = (
                'Only for an unresolved guest question needing verification. A local note cannot '
                'start work or schedule a reply. Past experience alone belongs in interests, '
                'not a request for the same arrangement.')
        if spec['function']['name']=='present':
            spec=deepcopy(spec)
            props=spec['function']['parameters']['properties']
            if config.get('locale_resources'):
                from beta.locale_resources import available
                languages=[tag for tag in props['display_language']['enum']
                           if available(config,tag,mode,runtime.get('market',''))]
                if languages:
                    props['display_language']['enum']=languages
                else:
                    # A free-text consultation can still continue on this channel.
                    props.pop('display_language')
                    choices={}
            if not delivery:
                if 'display_language' in props:
                    active.append(spec)
                continue
            if choices:
                props['invitation']['enum']=sorted(choices)
            else:
                props.pop('invitation',None)
            if verification and 'display_language' in props:
                props['verification'] = verification_schema()
            # Separate standalone advice from verified fields. Both schemas
            # resolve to the same transactional executor.
            speech = deepcopy(spec)
            fn = speech['function']
            fn['name'] = 'consult_guest'
            mixed = ('For a missing fare, follow gap_scope. After displaying its card, address the remaining request here. '
                     if config['delivery_choices'].get('guided_delivery') else
                     'For a mixed enquiry with a gap_reply use present with related_advice. '
                     if config['delivery_choices'].get('combined_answers') else
                     'For a mixed enquiry without a listed fare, cover the other subjects '
                     'and mention the missing price in your own reply. ')
            fn['description'] = (
                'Write personal advice or a service offer. Use customer_message. For contact, '
                'write only your offer here. An optional invitation ID adds the entire contact '
                'question for you, once. ' + mixed +
                'A future promise also needs commitment. For dates, prices and direct_answers '
                'instead use present to deliver the verified wording itself.')
            schema = fn['parameters']
            allowed = {'ids','display_language','customer_message','chinese_script','asked_for','verification',
                       'commitment','other_commitments','invitation','answer_to','remaining'}
            schema['properties'] = {k:v for k,v in schema['properties'].items() if k in allowed}
            schema['required'] = ['customer_message']
            schema['properties']['ids']['description'] = 'Only the route IDs actually discussed, if any.'
            if 'verification' in schema['properties']:
                from beta.verification_delivery import require_choice
                require_choice(schema)
            active.append(speech)
            if config.get('locale_resources') and 'display_language' not in props:
                continue
            props['kind']['enum'].remove('consultation')
            props.pop('customer_message')
            guided=config['delivery_choices'].get('guided_delivery')
            if not guided:
                for key in ('commitment','other_commitments'):
                    props.pop(key)
            props['follow_up']['description'] = (
                'One optional question on a product reply. For transit estimates omit this field. '
                'Use only asked_for from the offered calendar presentation.')
            spec['function']['description'] = (
                'Show verified material. Introduction normally needs kind, ids and display_language. '
                'After that you may continue the conversation. Reply: choose fields or a calculation '
                'and the program writes the final answer. Copy the offered presentation parameters. '
                'A calendar_source_id needs only display_language and any offered asked_for. '
                'For work_status use the work_id. For contact_receipt use only kind and display_language. '
                'Use consult_guest for a standalone personal answer.')
            if 'introduction_variant' in props:
                spec['function']['description'] += ' An offered switch variant shows just the approved differences.'
            if guided:
                spec['function']['description'] += (
                    ' A reply ends this turn. Use direct_answers for service terms, questions or a promised check. '
                    'With party_comparison use only the calculation and approved fields, without related_advice '
                    'or follow_up. With other replies record promised work and tag actual questions.')
            elif config['delivery_choices'].get('combined_answers'):
                spec['function']['description'] += (
                    ' A reply completes this turn. For multiple needs, use related_advice with verified fields '
                    'in one final call. Finish any other tools first.')
        active.append(spec)
    return active


def final_detail(args):
    """A detail group includes its own reply unless more dialogue was explicitly requested."""
    return bool(isinstance(args,dict) and args.get('detail_key') and not args.get('more_questions'))


def defer_early_replies(calls, parsed, prepared):
    """Never let a terminal reply discard the rest of its tool batch.

    Run the outstanding reads and state changes first. No partial delivery,
    stale quote or synthetic follow-up. Explicit stops and transfers retain
    their normal executor checks. The model can use the new tool results.
    """
    final = [i for i, call in enumerate(calls) if call['name']=='present'
             and isinstance(parsed.get(i), dict) and (final_detail(parsed[i]) or parsed[i].get('kind') in
             ('reply', 'consultation', 'work_status', 'contact_receipt', 'contact_invitation'))]
    if not final or final[0] == len(calls)-1:
        return
    for i in final:
        parsed.pop(i)
        prepared[i] = {'status':'not_applicable', 'reason':'reply_before_end_of_batch',
                       'correction':'This reply was not displayed. Inspect the other results and finish with '
                                    'a single reply. To show a detail before answering the remaining question, call '
                                    'show_detail with more_questions=true first. Otherwise finish with the direct answer.'}


def execution_call(name, arguments, offered):
    """Decode the wire operation only. Never strip or reinterpret generated text."""
    if name != 'consult_guest':
        return name, arguments
    fn = next((o['function'] for o in offered if o['function']['name']==name), None)
    if (not fn or not isinstance(arguments,dict)
            or not set(arguments) <= fn['parameters']['properties'].keys()):
        raise ValueError('Use consult_guest only for the available counselling fields')
    props=fn['parameters']['properties']
    args={'kind':'consultation',**arguments}
    if 'quote_source_id' in args:
        args['attached_quote']=args.pop('quote_source_id')
        if not isinstance(args['attached_quote'],str) or not args['attached_quote'].strip():
            raise ValueError('Supply an actual quote_record_id to show a fare')
    if 'invitation' in args and props['invitation']['type']=='object':
        invite=args['invitation']
        if (not isinstance(invite,dict) or set(invite)!={'option','excerpt'} or
                invite['option'] not in props['invitation']['properties']['option']['enum']):
            raise ValueError('Choose one available option and the actual request excerpt')
        args.update(invitation=invite['option'],contact_excerpt=invite['excerpt'])
    return 'present', args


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
    if config['delivery_choices'].get('single_delivery'):
        choice={'option':key,'channel':item['name'],'locale':lang}
        if args.get('reviewed_offer'):
            choice.update(owner='reviewed',offer=args['reviewed_offer'],
                          question=contact_question(item,lang,config))
        else:
            choice.update(owner='advisor',question=args.get('contact_excerpt'))
        args['contact_choice']=choice
        return None
    args['invitation']=contact_question(item,lang,config)
    if not args['invitation']:
        from beta.locale_resources import MissingTranslation
        raise MissingTranslation('invite')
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
            meaning=line['text']['en'],
            **({'asks':line['ask_for']} if line.get('ask_for') else {}),
            **({'composition':'verified fields only, no related_advice or follow_up'} if line.get('fields_only') else {}),
            **({'creates':'pending promise here, only if selected'} if line.get('promise_here') else {}))
    if not by_product:
        return {}
    return {'product_id':pid,'reply_fields':by_product,
            'present':{'kind':'reply','ids':[pid]},
            'use':'For this product only. Pick reply_fields from this list. Combine all relevant fields '
                  'in a single present reply, including quote_source_id if a price was requested. '
                  'Choose the guest language. Who pays and who arranges a service are different questions.'}


def dated_connection(trip, locale, config=None):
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
    if locale not in content:
        from beta.locale_rendering import message
        content[locale]=message(config['locale_resources'][locale],'local_start_needed',days=days)
    return content[locale],{'guest_event_id':stay['guest_event_id'],'days':days,'locale':locale}


def answer_field(config,mode,args,field,product,trip):
    locale=edition(config,mode,args)
    if field=='local_start_needed' and product.get('kind')=='route':
        return dated_connection(trip,locale,config)
    line=config['delivery_choices']['answers'].get(field.removeprefix('answer.'))
    if (not line or mode not in line['modes'] or not valid_for_product(line,product)):
        return
    from beta.locale_resources import answer_text
    text=answer_text(config,locale,field.removeprefix('answer.'),line)
    receipt={'public_digest':line['public_digest'],'fact_ids':line['fact_ids'],'locale':locale}
    if config['delivery_choices'].get('guided_delivery'):
        if line.get('ask_for'):
            receipt['question']={'topic':line['ask_for'],'excerpt':text}
        if line.get('promise_here'):
            if not text.strip() or len(text)>240:
                return
            receipt['promise']={'channel':'here','excerpt':text}
    return text,receipt


def advise(snapshot,mode,runtime,data,focus):
    """Offer the same capabilities on the first call and after a tool result."""
    cfg=snapshot['config']
    place=focus if focus is not None else data
    contact=place.get('current_guest',{}).get('contact',{})
    if cfg['delivery_choices'].get('combined_answers') and focus:
        progress = focus.get('progress', {})
        if progress.get('trigger') == 'guest_message':
            previous = progress.get('advisor_side', {}).get('recent_replies', [])
            place['turn_task'] = {
                'guest_event': progress.get('inbound_event'),
                'last_questions_only': previous[0].get('questions', []) if previous else [],
                'open_connections': data.get('timing_scope', {}).get('connection_review', {}).get('pairs', []),
                'decision': 'Read the current message against my actual previous turn. A short answer may '
                            'correct me or change subject. Decide what still needs answering now. '
                            'In a recap use only current compatible facts. If the guest is pausing, '
                            'an offer is not an order to produce a summary.'}
    if cfg['delivery_choices'].get('self_service'):
        from beta.advisor_service import brief
        brief(snapshot,mode,data,focus)
    permission=runtime.get('_invitation_permission') or contact.get('blocked')
    available=contact_choices(cfg,mode,data,permission)
    if available:
        from beta.turn_brief import contact_on_request
        place['contact_choices']=({'load_skill':'contact'} if contact_on_request(cfg,runtime) else available)
    if cfg.get('entry_points') and focus and focus.get('progress',{}).get('trigger')=='guest_message':
        from beta.reception_entry import service_brief
        service_brief(snapshot,mode,data,focus)
    stay=place.get('transport_and_stay',{})
    if stay and not stay.get('guest_local_start_sources'):
        stay['if_asked_to_confirm_fit']={
            'available_reply_field':'local_start_needed',
            'present':{'kind':'reply','reply_fields':['local_start_needed']},
            'basis':'Guest-stated local duration only. No product or calendar ID required.',
            'scope':'A tour length and a train number do not show when the first tour day begins. '
                    'Offer to check the connection without assuming a countable day or a buffer.'}
    prior = stay.get('last_outbound_display')
    if prior and prior.get('assumed_departure') and prior.get('assumed_hours'):
        stay['if_checking_that_arrival'] = {
            'calculate_dates': {'start':prior['assumed_departure'], 'transit_hours':prior['assumed_hours']},
            'scope':'Same outward journey assumptions only. To resolve a possible arrival date '
                    'use the transit window, even when the guest mentions several dates. '
                    'For a new departure or duration use the corrected inputs.'}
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


def quote_answers(snapshot, mode, pid):
    """Resolve public replies in the *same* catalogue view as the price.
    A quote itself cannot attest to inclusions or supplier commitments.
    """
    from beta.catalog_service import CatalogService
    from beta.scoped_rules import permission_denied
    cfg = snapshot['config']
    if not cfg.get('delivery_choices') or not pid or mode not in cfg['modes']:
        return {}
    if any(t not in cfg['tools'] or permission_denied(snapshot,t,[pid],mode)
           for t in ('read_catalog','present')):
        return {}
    product = CatalogService(snapshot['catalog'], mode=mode).entities.get(pid)
    if not product or product.get('kind') != 'route':
        return {}
    options = service_options(product, snapshot, mode)
    fields = options.get('reply_fields', {})
    for key in list(fields):
        if not valid_for_product(cfg['delivery_choices']['answers'][key[7:]], product):
            del fields[key]
    return options if fields else {}


def guide_quote(view, result, snapshot, mode, product_id):
    """Describe a calculation, not a guest's intentions or a request for contact."""
    if not (snapshot['config'].get('delivery_choices') or {}).get('guided_delivery'):
        return
    if not result.get('party_comparison') or mode not in snapshot['config']['modes'] or not product_id:
        return
    comparison=result['party_comparison']
    view['comparison_delivery']=(
        'The comparison already shows each applicable rate and difference. Pick only relevant direct_answers '
        'for other needs. An asks field tags the displayed question. A creates field records a pending check. '
        'Omit free prefaces and follow_up. A quote alone gives no vehicle, hotel or inventory guarantees.')
    if comparison.get('status') not in ('success','partial'):
        view['comparison_delivery']=(
            'No comparable headcount rows. Check the reason and retry with current_trip, one group_type '
            'and the actual guest range if available. Never transfer a reference price to this party.')


def exchange_record(focus, methods):
    """Keep public events and approved methods separate on the provider wire.

    Contact availability is NOT a guest intent. A generic suggested sentence
    selected only by delivery stage can prime a premature offer or closing.
    Keep scoped examples for explicit reads and topic-specific coaching.
    """
    exchange = focus.get('next_exchange', {})
    for key in ('if_the_guest_is_taking_the_material_to_others','optional_example_only'):
        exchange.pop(key, None)
    if exchange:
        exchange['scope'] = ('Facts about earlier deliveries. Only the guest can tell you their next step. '
                             'An answer to one of your questions can also contain a new request.')
    for method in methods:
        if method['name'] not in ('contact', 'consultation'):
            continue
        hint = method.get('coaching_example')
        if not hint:
            continue
        # Keep both sides of the contrast in the method. No suggestion of
        # what this guest said or a sample sentence for them to receive.
        method['conditional_practice'] = {
            'only_if': hint['if_relevant'], 'opportunity': method.pop('optional_judgment'),
            'otherwise': hint['contrast']}
        del method['coaching_example']
