"""Compile one immutable catalogue/method/policy version for the upgraded runtime."""
import json
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from beta.catalog import Catalog, compile_rules
from beta.catalog_actions import CONTRACTS, schemas
from beta.reception_entry import EntryPoint, Topic, validate_services
from beta.config import Mode, Policy, digest
from beta.providers import public_profile, require_authorized_model
from beta.domain import Evidence
from beta.advisor_dialogue import AdvisorExample
from beta.advisor_delivery import DeliveryChoices
from beta.service_groups import ServiceGroup
from beta.locale_resources import Language, LanguagePack, check_locales, language_contracts
from typing import Literal


def execution_contract(config):
    """Version the enabled interface. Unchanged releases retain their exact contract."""
    if config.get('locale_resources'):
        return 'advisor-dialogue-v22-locales'
    if (config.get('delivery_choices') or {}).get('guided_delivery'):
        return 'advisor-dialogue-v21-guided'
    extended = (config.get('party_comparison') or config.get('short_intro_slots')
                or config.get('entry_points') or config.get('followup_topics')
                or config.get('policy',{}).get('followup_opportunities'))
    return 'advisor-dialogue-v20' if extended else 'advisor-dialogue-v19'


class ScopedMethod(BaseModel):
    model_config = ConfigDict(extra='forbid')
    summary: str
    instructions: str
    entity_ids: list[str] = Field(default_factory=list)
    service_modes: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['candidate', 'approved', 'retired'] = 'candidate'
    replaces_skill: str | None = None
    at_contact_decision: bool = Field(default=False, exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def scoped(self):
        if self.at_contact_decision and self.replaces_skill != "contact":
            raise ValueError("Only a scoped contact replacement can guide the contact decision")
        if not self.entity_ids and not self.service_modes:
            raise ValueError('A scoped method needs an entity or service-mode scope')
        if self.replaces_skill and (self.entity_ids or len(self.service_modes)!=1):
            raise ValueError('A base skill replacement requires exactly one mode and no product scope')
        return self


class SkillActivation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    tool: str
    arguments: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode='after')
    def valid_operation(self):
        if self.tool not in CONTRACTS:
            raise ValueError('Unknown method activation tool')
        properties = CONTRACTS[self.tool][0].model_json_schema().get('properties', {})
        for key, value in self.arguments.items():
            choices = properties.get(key, {}).get('enum', [])
            if value not in choices:
                raise ValueError('Method activation arguments must name a declared enum operation')
        return self


class SkillDefinition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    summary: str = Field(min_length=1, max_length=600)
    instructions: str = Field(min_length=1)
    activate_on: list[SkillActivation] = Field(default_factory=list)
    auto_events: list[Literal['guest_message', 'scheduled_review', 'advisor_supplement']] = Field(
        default_factory=list, exclude_if=lambda values: not values,
        description='Restrict automatic and historical loading to these event types. Explicit reads stay available.')


class DirectTextApproval(BaseModel):
    """Approval covers the public value AND its qualifications in one scope."""
    model_config=ConfigDict(extra='forbid')
    mode: str
    product_id: str
    language: Language
    fact_id: str
    public_digest: str = Field(pattern='^[0-9a-f]{64}$')


class ReceptionConfiguration(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name: str
    identity: str
    catalog_id: str
    modes: dict[str,Mode]
    locale_resources: dict[Language, LanguagePack] = Field(default_factory=dict, exclude_if=lambda v:not v)
    entry_points: dict[str, EntryPoint] = Field(default_factory=dict, exclude_if=lambda v:not v)
    followup_topics: dict[str, list[Topic]] = Field(default_factory=dict, exclude_if=lambda v:not v)
    short_intro_slots: dict[str, list[StrictInt]] = Field(default_factory=dict, exclude_if=lambda v:not v)
    skills: dict[str,SkillDefinition] = Field(default_factory=dict)
    scoped_methods: dict[str,ScopedMethod] = Field(default_factory=dict)
    advisor_examples: list[AdvisorExample] = Field(default_factory=list, exclude_if=lambda v: not v)
    direct_text_approvals: list[DirectTextApproval] = Field(default_factory=list,exclude_if=lambda v:not v)
    skill_requirements: dict[str,list[str]] = Field(default_factory=dict)
    tools: list[str] = Field(default_factory=lambda:sorted(CONTRACTS))
    policy: Policy = Field(default_factory=Policy)
    provider: str='unconfigured'
    connection_review: bool = Field(False,strict=True,exclude_if=lambda v:not v)
    party_comparison: bool = Field(False,strict=True,exclude_if=lambda v:not v)
    consultation_closing: bool = Field(False,strict=True,exclude_if=lambda v:not v)
    service_groups: dict[str, ServiceGroup] = Field(default_factory=dict, exclude_if=lambda v:not v)
    delivery_choices: DeliveryChoices | None = Field(None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def capabilities(self):
        if self.party_comparison and 'quote' not in self.tools:
            raise ValueError('Comparing fares requires quote')
        if self.consultation_closing and 'present' not in self.tools:
            raise ValueError('Consultation closing requires presentation')
        if self.connection_review and not {'calculate_dates','present'}.issubset(self.tools):
            raise ValueError('Connection review requires dates and presentation')
        if not self.modes: raise ValueError('At least one service mode required')
        if any(set(m.core_skills)-self.skills.keys() for m in self.modes.values()):
            raise ValueError('Core methods must reference configured common skills')
        if len(self.tools)!=len(set(self.tools)) or set(self.tools)-CONTRACTS.keys(): raise ValueError('Invalid tools')
        if set(self.skill_requirements)-self.skills.keys(): raise ValueError('Requirements reference absent skill')
        if any(set(v)-CONTRACTS.keys() for v in self.skill_requirements.values()): raise ValueError('Unknown skill capability')
        return self


def compile_catalog_release(configuration, catalog, *, trial=False):
    cfg=ReceptionConfiguration.model_validate(configuration).model_dump(mode='json')
    model_spec=public_profile(cfg['provider'])
    if model_spec:
        require_authorized_model(model_spec)
    graph=Catalog.model_validate(catalog)
    entity_ids = {e.id for e in graph.entities}
    for approval in cfg.get('direct_text_approvals',[]):
        if approval['mode'] not in cfg['modes'] or approval['product_id'] not in entity_ids:
            raise ValueError('Unknown direct text approval scope')
    for rule in graph.rules:
        if rule.kind=='permission' and (rule.key not in {'tool:'+name for name in CONTRACTS} or type(rule.value) is not bool):
            raise ValueError('Permission rules must name an existing tool and use a boolean')
        if set(rule.scope.service_modes)-cfg['modes'].keys():
            raise ValueError('Rule references unknown service mode')
        if set(rule.scope.product_ids)-entity_ids:
            raise ValueError('Rule references unknown product')
        if set(rule.scope.destination_ids)-{e.id for e in graph.entities if e.kind=='destination'}:
            raise ValueError('Rule references unknown destination')
        if set(rule.scope.supplier_ids)-{e.supplier_id for e in graph.entities if e.supplier_id}:
            raise ValueError('Rule references unknown supplier')
        if rule.kind=='permission' and (rule.scope.product_ids or rule.scope.destination_ids or rule.scope.supplier_ids):
            if rule.key.removeprefix('tool:') not in {'read_catalog','compare_options','quote','present','revise_plan','check_plan','load_skill'}:
                raise ValueError('This tool has no product scope; use a global or service-mode permission')
    examples = set()
    for example in cfg.get('advisor_examples', []):
        mode = cfg['modes'].get(example['mode'])
        market = example.get('market', '')
        if not mode or market and market not in mode.get('markets', {}):
            raise ValueError('Duplicate or unknown example scope')
        ids = example.get('product_ids', [])
        if set(ids) - {e.id for e in graph.entities if e.kind == 'route' and e.status == 'approved'}:
            raise ValueError('Unknown or unavailable example product')
        for product_id in ids or [None]:
            key = (example['mode'], example['occasion'], market, product_id)
            if key in examples:
                raise ValueError('Duplicate or unknown example scope')
            examples.add(key)
        if example['includes_invitation'] and not cfg['modes'][example['mode']]['proactive_contact']:
            raise ValueError('Invitation example requires a contact-enabled mode')
        if not trial and example['status'] != 'approved':
            raise ValueError('Unreviewed advisor example cannot be published')
    replacements=set()
    for name, method in cfg['scoped_methods'].items():
        if set(method['service_modes']) - cfg['modes'].keys():
            raise ValueError('Method references unknown service mode')
        if name in cfg['skills'] or not set(method['entity_ids']) <= entity_ids:
            raise ValueError('Method name conflict or unknown entity scope')
        if not trial and method['status'] == 'candidate':
            raise ValueError('Unreviewed method cannot be published')
        if method['replaces_skill']:
            if method['replaces_skill'] not in cfg['skills']:
                raise ValueError('Replacement references unknown base skill')
            if method['status']!='retired':
                key=(method['service_modes'][0],method['replaces_skill'])
                if key in replacements:raise ValueError('Multiple active replacements for the same mode and skill')
                replacements.add(key)
    if 'load_skill' not in cfg['tools']:
        cfg['scoped_methods'] = {}
        cfg['skills'] = {}
        cfg.pop('advisor_examples', None)
    cfg['skills']={k:v for k,v in cfg['skills'].items() if set(cfg['skill_requirements'].get(k,[]))<=set(cfg['tools'])}
    cfg['scoped_methods']={k:v for k,v in cfg['scoped_methods'].items()
        if not v['replaces_skill'] or v['replaces_skill'] in cfg['skills']}
    cfg['skill_requirements']={k:v for k,v in cfg['skill_requirements'].items() if k in cfg['skills']}
    for skill in cfg['skills'].values():
        skill['activate_on']=[call for call in skill['activate_on'] if call['tool'] in cfg['tools']]
    for mode in cfg['modes'].values():
        mode['core_skills']=[name for name in dict.fromkeys(mode['core_skills']) if name in cfg['skills']]
    if not trial:
        reviewable = [*graph.entities, *graph.prices, *graph.financial_terms, *graph.materials, *graph.rules, *graph.introductions,
                      *(f for e in graph.entities for f in e.facts),
                      *(f for p in graph.prices for f in p.conditions),
                      *(r for p in graph.prices for r in p.prerequisites)]
        pending = [item.id for item in reviewable if item.status in ('imported', 'conflict')]
        pending.extend(p.id + ':eligibility' for p in graph.prices
                       if p.eligibility and p.eligibility.status != 'approved')
        pending.extend(p.id + ':calculation' for p in graph.prices
                       if p.calculation and p.calculation.status != 'approved')
        pending.extend(t.id + ':calculation' for t in graph.financial_terms
                       if t.status=='approved' and t.calculation and t.calculation.status!='approved')
        pending.extend(p.id + ':reference_terms' for p in graph.prices if p.status == 'approved' and
                       p.kind == 'reference' and (not p.reference_terms or p.reference_terms.status != 'approved'))
        pending.extend(m.id + ':usage' for m in graph.materials if m.status=='approved' and
                       (m.usage_permission.state!='known' or m.usage_permission.value is not True))
        if pending:
            raise ValueError('Unreviewed catalogue cannot enter a published release: ' + ', '.join(pending))
    body={'schema_version':2,'execution_contract':execution_contract(cfg),'config':cfg,'catalog':graph.model_dump(mode='json'),
          'tool_contracts':configured_contracts(cfg),
          'rules':compile_rules(graph.rules),'model_spec':model_spec,'trial_only':trial}
    if cfg.get('delivery_choices'):
        from beta.advisor_delivery import check_options
        check_options(body)
    if cfg.get('service_groups'):
        from beta.service_groups import validate
        validate(body)
    validate_services(body)
    check_locales(body)
    body=json.loads(json.dumps(body,ensure_ascii=False))
    return {**body,'digest':digest(body)}


def configured_contracts(config):
    contracts=schemas(config['tools'], connection_review=bool(config.get('connection_review')),
                      consultation_closing=bool(config.get('consultation_closing')))
    for item in contracts:
        spec=item['function']
        if spec['name']=='present' and not config.get('short_intro_slots'):
            spec['parameters']['properties'].pop('introduction_variant',None)
        if spec['name']=='quote' and not config.get('party_comparison'):
            spec['parameters']['properties'].pop('compare_party_sizes',None)
    if config.get('delivery_choices'):
        from beta.advisor_delivery import tool_choices
        contracts=tool_choices(contracts,config['delivery_choices'])
    return language_contracts(contracts, config) if config.get('locale_resources') else contracts


def release_tool_contracts(snapshot):
    """Never silently run a release against a different public tool contract."""
    frozen = snapshot.get('tool_contracts')
    if snapshot.get('execution_contract') != execution_contract(snapshot['config']):
        raise ValueError('Execution contract changed; compile and evaluate a new release')
    if frozen is None or frozen != configured_contracts(snapshot['config']):
        raise ValueError('Tool contracts changed or were not captured; compile and evaluate a new release')
    # Adapters must not mutate the stored release while normalizing schemas.
    return json.loads(json.dumps(frozen))


def default_configuration(catalog_id):
    summaries = {
        'introduction': 'When a guest wants to understand a selected route: deliver its configured ordered introduction and preserve progress.',
        'contact': 'For sales conversations: earn permission for continued advisor contact by connecting an invitation to useful next-step help, while respecting previous invitations and refusals.',
        'discovery': 'Find options that fit, including alternatives when a discussed route cannot meet the guest constraints. Search and inspect alternatives before asking the guest to abandon those constraints.',
        'comparison': 'For comparing options: verify shared features and meaningful differences for the specific products and the guest priorities.',
        'planning': 'For date feasibility, local versus door-to-door duration, leave estimates, or changing a reference trip: distinguish computed dates from unverified transport and personal calendars.',
        'consultation': 'For addressing questions, hesitation or next steps: use known needs and respect communication preferences and service mode.'}

    cfg = ReceptionConfiguration(name='旅游接待2.0 · 演练',catalog_id=catalog_id,
        identity='You are a conversational travel advisor. Help this guest make their next useful decision with grounded advice. Match the depth to this turn: a short question or acknowledgement usually needs a short response; expand when the guest asks for detail or needs a comparison. Build on earlier answers and displayed material. In sales mode, earn permission for continued advisor contact through concrete value; in platform mode, help them here. A useful answer can be complete without a new question or invitation.',
        modes={
            'sales':Mode(name='销售咨询',goal='Help the guest decide with accurate travel advice and, when useful, earn permission for continued advisor contact. The contact method governs invitation timing; follow the guest response and keep helping here.',proactive_contact=True,core_skills=['consultation','contact']),
            'platform':Mode(name='原平台咨询',goal='Help the guest explore and plan here; no unsolicited channel migration.',core_skills=['consultation'])},
        skills={name: {'summary': summaries[name], 'instructions': body} for name, body in {
            'introduction':'Read the appropriate route and available introductions, then use present to deliver its ordered package when relevant. Follow next_item_index and completion state; further calls can finish remaining items. A local question or mere price comparison does not require the whole package. If interrupted, answer the new question and decide whether remaining items help; recorded parts should not repeat unless explicitly requested. Keep recommendations distinct from customer selection. Finish by responding to the guest actual next concern, not by repeating the entire displayed text.',
            'contact':'Move a sales conversation forward through useful help. After answering, identify what the guest can use next: a relevant itinerary to discuss together, a comparison of suitable options, or advisor confirmation of a genuinely missing quote. If the service mode allows an invitation and the conversation has earned one, offer that concrete help and ask permission to continue through a contact channel the guest uses. Offering to prepare material without asking permission for contact is only a content offer, not a contact invitation; choose deliberately between them. For example, after explaining a suitable trip to a guest who wants to discuss it, a brief optional offer to share the itinerary through their LINE or WhatsApp can be more useful than another questionnaire. This illustrates timing and value, not prescribed wording. Use actual prior contact invitations and preferences, not a count of all questions: a question about dates is not a contact invitation. When already invited, contact supplied or contact declined, help here and let the guest lead any channel change. In platform-only or guest-initiated-contact modes, follow that mode. Describe a possible next step accurately; no claim of files sent, staff contacted or bookings made without an execution record.',
            'discovery':'Use known interests to discover a few grounded options and explain their concrete highlights and trade-offs, without requiring a complete questionnaire first. Explicit constraints filter; inferred preferences only rank. Search results are candidates, not customer selections. Retain names and applicability when discussing candidates. Only generalize conditions shared by all relevant candidates; compare or clarify meaningful differences. If no results, try another query or explain the data gap.',
            'comparison':'Compare differences relevant to the guest after checking shared and distinct facts. Use itinerary to inspect daily activities; a shared stop on a different day is not a unique addition. Source activity labels are incomplete, so absence does not prove exclusion. Explain only evidenced trade-offs and keep missing accommodation or transport information unknown. Focus on relevant differences. A recommendation is a reference, not a customer choice.',
            'planning':'Build a reference plan from customer constraints and sourced local modules. Keep three quantities separate: local itinerary duration, door-to-door duration and personal leave. Date arithmetic establishes the calendar only. Origin, actual transport connections and the guest work/holiday calendar establish the other quantities. Work through the evidence before drawing a conclusion; attach assumptions to a scenario before comparing it, rather than appending a caveat after asserting feasibility. For example, a seven-day local tour inside a nine-day holiday leaves two calendar days for travel; without the departure city and connections, explain that this is a possible allowance, not confirmed door-to-door fit. If the period includes weekdays, their count is not yet the guest leave requirement. Offer a sourced shorter option or ask the single missing detail that would change the advice. Use program calculations. Modify only the requested part, preserving other needs. A missing catalogue combination stays unverified rather than unavailable; a reference plan stays unbooked.',
            'consultation':'Act as the guest\'s advisor, not the narrator of an internal review. First answer the present question from relevant retrieved facts and the guest\'s latest needs; then offer the most useful next step. Give the conclusion and the condition that changes their decision, rather than repeating missing-data warnings and the full itinerary. For example, when a suggested three-day combination has no tariff or named hotel, explain briefly that an advisor needs to price the private arrangement and confirm a hotel; keep helping with the route and do not promise a computable price just from learning the month and party size. Unknown sale conditions mean unconfirmed, not forbidden. Separate source facts, your suggestions and genuinely unverified arrangements. A photograph or facility label describes what is shown, not ticket inclusion, suitability for a particular guest, or a guaranteed health outcome. Check the source for claims about prices, accessibility, hotel service and holiday dates before drawing conclusions. Plan choices can still be useful with explicit assumptions. Save customer facts and corrections using their actual message; your own recommendation is not their decision. Ask only for information that changes the advice, and build on earlier answers rather than restarting. Let the contact method and service mode guide an appropriate invitation; a short acknowledgement can also end naturally. Keep ordinary replies conversational and compact; expand for a requested complete itinerary or comparison.'}.items()},
        skill_requirements={'introduction':['read_catalog','present'],'discovery':['search_catalog'],'comparison':['compare_options'],
                            'planning':['revise_plan','check_plan','read_catalog']}).model_dump(mode='json')
    for name,tools in {'discovery':['search_catalog'],'comparison':['compare_options'],
                       'planning':['revise_plan','check_plan'],
                       'introduction':[]}.items():
        cfg['skills'][name]['activate_on']=[{'tool':tool,'arguments':{}} for tool in tools]
    cfg['skills']['introduction']['activate_on']=[{'tool':'present','arguments':{'kind':'introduction'}}]
    return cfg
