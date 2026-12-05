"""Compile one immutable catalogue/method/policy version for the upgraded runtime."""
import json
from pydantic import BaseModel, ConfigDict, Field, model_validator
from beta.catalog import Catalog, compile_rules
from beta.catalog_actions import CONTRACTS, schemas
from beta.config import Mode, Policy, digest
from beta.providers import public_profile, require_authorized_model
from beta.domain import Evidence
from typing import Literal


class ScopedMethod(BaseModel):
    model_config = ConfigDict(extra='forbid')
    summary: str
    instructions: str
    entity_ids: list[str] = Field(default_factory=list)
    service_modes: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['candidate', 'approved', 'retired'] = 'candidate'
    replaces_skill: str | None = None

    @model_validator(mode='after')
    def scoped(self):
        if not self.entity_ids and not self.service_modes:
            raise ValueError('A scoped method needs an entity or service-mode scope')
        if self.replaces_skill and (self.entity_ids or len(self.service_modes)!=1):
            raise ValueError('A base skill replacement requires exactly one mode and no product scope')
        return self


class SkillDefinition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    summary: str = Field(min_length=1, max_length=600)
    instructions: str = Field(min_length=1)
    activation_tools: list[str] = Field(default_factory=list)


class ReceptionConfiguration(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name: str
    identity: str
    catalog_id: str
    modes: dict[str,Mode]
    skills: dict[str,SkillDefinition] = Field(default_factory=dict)
    scoped_methods: dict[str,ScopedMethod] = Field(default_factory=dict)
    skill_requirements: dict[str,list[str]] = Field(default_factory=dict)
    tools: list[str] = Field(default_factory=lambda:sorted(CONTRACTS))
    policy: Policy = Field(default_factory=Policy)
    provider: str='unconfigured'

    @model_validator(mode='after')
    def capabilities(self):
        if not self.modes: raise ValueError('At least one service mode required')
        if any(set(m.core_skills)-self.skills.keys() for m in self.modes.values()):
            raise ValueError('Core methods must reference configured common skills')
        if len(self.tools)!=len(set(self.tools)) or set(self.tools)-CONTRACTS.keys(): raise ValueError('Invalid tools')
        if set(self.skill_requirements)-self.skills.keys(): raise ValueError('Requirements reference absent skill')
        if any(set(v)-CONTRACTS.keys() for v in self.skill_requirements.values()): raise ValueError('Unknown skill capability')
        if any(set(s.activation_tools)-CONTRACTS.keys() for s in self.skills.values()):
            raise ValueError('Unknown method activation tool')
        return self


def compile_catalog_release(configuration, catalog, *, trial=False):
    cfg=ReceptionConfiguration.model_validate(configuration).model_dump(mode='json')
    model_spec=public_profile(cfg['provider'])
    if model_spec:
        require_authorized_model(model_spec)
    graph=Catalog.model_validate(catalog)
    entity_ids = {e.id for e in graph.entities}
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
    cfg['skills']={k:v for k,v in cfg['skills'].items() if set(cfg['skill_requirements'].get(k,[]))<=set(cfg['tools'])}
    cfg['scoped_methods']={k:v for k,v in cfg['scoped_methods'].items()
        if not v['replaces_skill'] or v['replaces_skill'] in cfg['skills']}
    cfg['skill_requirements']={k:v for k,v in cfg['skill_requirements'].items() if k in cfg['skills']}
    for skill in cfg['skills'].values():
        skill['activation_tools']=[tool for tool in dict.fromkeys(skill['activation_tools']) if tool in cfg['tools']]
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
        pending.extend(p.id + ':reference_terms' for p in graph.prices if p.status == 'approved' and
                       p.kind == 'reference' and (not p.reference_terms or p.reference_terms.status != 'approved'))
        pending.extend(m.id + ':usage' for m in graph.materials if m.status=='approved' and
                       (m.usage_permission.state!='known' or m.usage_permission.value is not True))
        if pending:
            raise ValueError('Unreviewed catalogue cannot enter a published release: ' + ', '.join(pending))
    body={'schema_version':2,'execution_contract':'handoff-reply-v3','config':cfg,'catalog':graph.model_dump(mode='json'),
          'tool_contracts':schemas(cfg['tools']),
          'rules':compile_rules(graph.rules),'model_spec':model_spec,'trial_only':trial}
    body=json.loads(json.dumps(body,ensure_ascii=False))
    return {**body,'digest':digest(body)}


def release_tool_contracts(snapshot):
    """Never silently run a release against a different public tool contract."""
    frozen = snapshot.get('tool_contracts')
    if snapshot.get('execution_contract') != 'handoff-reply-v3':
        raise ValueError('Execution contract changed; compile and evaluate a new release')
    if frozen is None or frozen != schemas(snapshot['config']['tools']):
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
            'sales':Mode(name='销售咨询',goal='Earn permission for continued advisor contact through useful travel advice. Complete available information lookups as part of answering, and help the guest take a practical next step. When they have useful options to consider or share with companions, offer an optional contact invitation connected to relevant material or further planning; unsettled dates or preferences need not prevent it. Consider previous invitations and refusals so this remains a helpful offer rather than repeated pressure. Keep answering here regardless of whether they share contact details. Choose timing and wording from the conversation, not a fixed trigger.',proactive_contact=True,core_skills=['consultation','contact']),
            'platform':Mode(name='原平台咨询',goal='Help the guest explore and plan here; no unsolicited channel migration.',core_skills=['consultation'])},
        skills={name: {'summary': summaries[name], 'instructions': body} for name, body in {
            'introduction':'Read the appropriate route and available introductions, then use present to deliver its ordered package when relevant. Follow next_item_index and completion state; further calls can finish remaining items. A local question or mere price comparison does not require the whole package. If interrupted, answer the new question and decide whether remaining items help; recorded parts should not repeat unless explicitly requested. Keep recommendations distinct from customer selection. Finish by responding to the guest actual next concern, not by repeating the entire displayed text.',
            'contact':'When this service mode permits contact invitations, connect an optional invitation to help the guest can use next, after answering the current question. A practical example: the guest now has two suitable trips to discuss with companions; offer to share the relevant itinerary and cost comparison through their preferred contact channel so they can review it together. Ask whether that is convenient, rather than merely promising more help later. This example teaches the purpose, not fixed wording or a trigger; uncertain dates do not prevent an offer. Check actual prior invitations and preferences. If they decline, have already shared contact, or were just invited, continue helping here without another request. Do not claim external files or messages were delivered. In a mode that does not permit invitations, offer the same useful material on this platform.',
            'discovery':'Use known interests to discover a few grounded options and explain their concrete highlights and trade-offs, without requiring a complete questionnaire first. Explicit constraints filter; inferred preferences only rank. Search results are candidates, not customer selections. Retain names and applicability when discussing candidates. Only generalize conditions shared by all relevant candidates; compare or clarify meaningful differences. If no results, try another query or explain the data gap.',
            'comparison':'Help the guest choose by explaining the few trade-offs that matter to them. Read the comparison as scoped statements: what is shared, what differs, and what remains unknown. Keep an exception attached to the benefit in both the detailed explanation and the final recommendation. For example, a hotel brand covering most nights with an independently arranged stop supports "mostly that brand, with this exception", not "consistent brand throughout" or proof that the other trip has worse rooms. An unknown room arrangement stays unknown. Use present(kind="comparison", dimensions=[the relevant catalogue fields]) when a side-by-side view helps: the cards carry the recorded conditions, while your short explanation interprets the choice without restating every fact. For daily arrangements, inspect the sourced itinerary; a shared stop on another day is not an added attraction, and missing labels do not establish exclusion. Separate the catalogue difference from its personal impact: two more local tour days are two more tour days; the guest leave requirement depends on travel connections and their calendar. Load planning when that impact needs analysis. A useful conclusion may be conditional on one unanswered priority. Recommendations remain references, not customer choices or bookings.',
            'planning':'Build a reference plan from customer constraints and sourced local modules. Keep three quantities separate: local itinerary duration, door-to-door duration and personal leave. Date arithmetic establishes the calendar only. Origin, actual transport connections and the guest work/holiday calendar establish the other quantities. Work through the evidence before drawing a conclusion; attach assumptions to a scenario before comparing it, rather than appending a caveat after asserting feasibility. For example, a seven-day local tour inside a nine-day holiday leaves two calendar days for travel; without the departure city and connections, explain that this is a possible allowance, not confirmed door-to-door fit. If the period includes weekdays, their count is not yet the guest leave requirement. Offer a sourced shorter option or ask the single missing detail that would change the advice. Use program calculations. Modify only the requested part, preserving other needs. A missing catalogue combination stays unverified rather than unavailable; a reference plan stays unbooked.',
            'consultation':'Decide what this turn needs to help the guest take the next useful step. Answer that point first; a brief acknowledgement can stand alone. Expand for a requested explanation, comparison or itinerary. Keep previously delivered details in context rather than reciting another full quote or calendar when only one need changed. Reconcile needs from customer statements: preserve uncertainty, ranges and corrections, and save them with update_trip before claiming they are recorded. Use the message actually supplying the information. A short acknowledgement is not confirmation of all your earlier suggestions; clarify only when its ambiguity changes the next action. Your old replies are communication history, not customer evidence or product truth. Decide whether the missing information is in the catalogue or only the guest can supply it. If a request refers to an unidentified trip, clarify its destination or product instead of pricing unrelated candidates. When the guest asks for ideas, discover options from their available interests without demanding complete details first. Once the subject is grounded, use relevant catalogue and calculation tools without asking permission to look things up. When a constraint rules out an option, inspect alternatives and explain a supported trade-off. Explain retrieved facts within their product scope and computations within their stated assumptions. Unknown or omitted information is not exclusion. Conditional prices remain conditional; data gaps can remain specific unknowns while useful advice continues. Choose the next step from the conversation and actual prior actions. Reuse shown material; consult previous invitations and preferences before making another offer. A missing detail alone does not require handoff: use it for a customer request or applicable policy, and distinguish the recorded request from completed external contact. Read original history when earlier context is needed.'}.items()},
        skill_requirements={'introduction':['read_catalog','present'],'discovery':['search_catalog'],'comparison':['compare_options'],
                            'planning':['revise_plan','check_plan','read_catalog']}).model_dump(mode='json')
    for name,tools in {'discovery':['search_catalog'],'comparison':['compare_options'],
                       'planning':['calculate_dates','revise_plan','check_plan'],
                       'introduction':['present']}.items():
        cfg['skills'][name]['activation_tools']=tools
    return cfg
