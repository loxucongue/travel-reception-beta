"""Versioned catalogue graph. Product data, never customer intent classifiers."""
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, StrictInt, TypeAdapter, model_validator
from beta.domain import Document, Evidence, Claim
from beta.locale_resources import Language

_language = TypeAdapter(Language)


class Scope(Document):
    supplier_ids: list[str] = Field(default_factory=list)
    destination_ids: list[str] = Field(default_factory=list)
    product_ids: list[str] = Field(default_factory=list)
    service_modes: list[str] = Field(default_factory=list)


def scope_applies(scope, entity, mode=None):
    """Match explicit catalogue scope, never customer meaning or preference."""
    if scope.service_modes and mode not in scope.service_modes:
        return False
    if entity is None:
        return not (scope.product_ids or scope.supplier_ids or scope.destination_ids)
    destinations = set(entity.get('destination_ids', []))
    if entity['kind'] == 'destination':
        destinations.add(entity['id'])
    return (not scope.product_ids or entity['id'] in scope.product_ids) and (
        not scope.supplier_ids or entity.get('supplier_id') in scope.supplier_ids) and (
        not scope.destination_ids or bool(destinations & set(scope.destination_ids)))


class CatalogFact(Document):
    id: str
    key: str
    value: Any
    evidence: list[Evidence] = Field(min_length=1)
    scope: Scope = Field(default_factory=Scope)
    audience: Literal['customer', 'internal'] = 'internal'
    status: Literal['imported', 'approved', 'conflict', 'retired'] = 'imported'
    valid_from: date | None = None
    valid_until: date | None = None
    # No empty relationship is serialized into every existing fact/hash.
    qualifier_fact_ids: list[str] = Field(default_factory=list, max_length=20, exclude_if=lambda ids: not ids)

    @model_validator(mode='after')
    def structured_calendar(self):
        if self.key == 'introduction_copy':
            def valid(values):
                return (isinstance(values,dict) and bool(values) and
                        all(_language.validate_python(lang) and isinstance(text,str) and text.strip()
                            for lang,text in values.items()))
            if not isinstance(self.value,dict):
                raise ValueError('Introduction needs localized text')
            overrides=self.value.get('by_mode',{})
            if (not valid({k:v for k,v in self.value.items() if k!='by_mode'})
                    or not isinstance(overrides,dict) or not all(valid(v) for v in overrides.values())):
                raise ValueError('Invalid introduction translation')
        if self.key == 'departure_schedule':
            from beta.operating_dates import ReferenceDepartureSchedule
            self.value=ReferenceDepartureSchedule.model_validate(self.value).model_dump(mode='json')
        if self.key == 'calendar_windows':
            from beta.operating_dates import ReferenceCalendarWindow
            if not isinstance(self.value,list) or not 1<=len(self.value)<=50:
                raise ValueError('Calendar windows need 1..50 sourced records')
            values=[ReferenceCalendarWindow.model_validate(v).model_dump(mode='json') for v in self.value]
            if len({v['id'] for v in values})!=len(values):raise ValueError('Duplicate calendar window ID')
            self.value=values
        return self


class SharedFactReference(Document):
    entity_id: str
    fact_ids: list[str] = Field(min_length=1,max_length=50)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['imported','approved','retired'] = 'imported'

    @model_validator(mode='after')
    def distinct_facts(self):
        if len(set(self.fact_ids))!=len(self.fact_ids):raise ValueError('Duplicate shared fact reference')
        return self


class Entity(Document):
    schema_version: Literal[2] = 2
    id: str
    kind: Literal['destination', 'experience', 'module', 'route', 'knowledge']
    names: dict[str, str] = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)
    summary: str = ''
    supplier_id: str | None = None
    destination_ids: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)
    facts: list[CatalogFact] = Field(default_factory=list)
    shared_fact_refs: list[SharedFactReference] = Field(default_factory=list)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['imported', 'approved', 'conflict', 'retired'] = 'imported'
    # Explicit references, not a promise that a day is separately saleable.
    experience_ids: list[str] = Field(default_factory=list)
    module_ids: list[str] = Field(default_factory=list)
    material_ids: list[str] = Field(default_factory=list)
    offer_ids: list[str] = Field(default_factory=list)
    duration_days: Claim = Field(default_factory=Claim)
    start_place: Claim = Field(default_factory=Claim)
    end_place: Claim = Field(default_factory=Claim)
    overnight: Claim = Field(default_factory=Claim)
    transport: Claim = Field(default_factory=Claim)
    independent_sale: Literal['unknown', 'allowed', 'not_allowed'] = 'unknown'
    combination: Literal['unknown', 'allowed', 'not_allowed'] = 'unknown'
    source_version: str


class PriceEligibility(Document):
    """Reviewed executable date conditions; absent weekdays means unrestricted."""
    weekdays: list[int] = Field(default_factory=list)
    minimum_notice_days: int = Field(0, ge=0)
    excluded_dates: list[date] = Field(default_factory=list)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['imported', 'approved', 'conflict', 'retired'] = 'imported'

    @model_validator(mode='after')
    def weekdays_valid(self):
        if any(type(day) is not int or day not in range(7) for day in self.weekdays):
            raise ValueError('Weekdays must be Monday=0 through Sunday=6')
        if len(set(self.weekdays)) != len(self.weekdays):
            raise ValueError('Duplicate weekdays')
        return self


class PriceAdjustment(Document):
    label: str = Field(min_length=1)
    amount: Decimal = Field(allow_inf_nan=False)


class PriceCalculation(Document):
    """Explains the final unit price; adjustments are already included, never applied twice."""
    base_amount: Decimal = Field(ge=0, allow_inf_nan=False)
    adjustments: list[PriceAdjustment] = Field(default_factory=list)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['imported', 'approved', 'conflict', 'retired'] = 'imported'

    @property
    def final_amount(self):
        return self.base_amount + sum((a.amount for a in self.adjustments), Decimal(0))


class ReferencePriceTerms(Document):
    """Reviewed customer-facing scope, not executable fare eligibility."""
    months: list[StrictInt] = Field(default_factory=list)
    description: str = Field(min_length=1)
    exclusions: list[str] = Field(default_factory=list)
    unconfirmed: list[str] = Field(min_length=1)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['imported', 'approved', 'conflict', 'retired'] = 'imported'

    @model_validator(mode='after')
    def valid_terms(self):
        if any(type(m) is not int or m not in range(1, 13) for m in self.months) or len(set(self.months)) != len(self.months):
            raise ValueError('Reference months must be unique calendar months')
        if not self.description.strip() or any(not s.strip() for s in self.exclusions + self.unconfirmed):
            raise ValueError('Reference conditions cannot be blank')
        return self


class PricePrerequisite(Document):
    """A reviewed customer acknowledgement needed before returning this fare."""
    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['imported', 'approved', 'conflict', 'retired'] = 'imported'


class CatalogPrice(Document):
    schema_version: Literal[2] = 2
    id: str
    product_id: str
    supplier_id: str
    audience: Literal['customer', 'internal'] = 'internal'
    kind: Literal['retail', 'settlement', 'reference', 'unknown'] = 'unknown'
    amount: Decimal | None = Field(None, ge=0, allow_inf_nan=False)
    currency: str = Field('CNY', pattern='^[A-Z]{3}$')
    unit: Literal['person', 'group', 'room', 'unknown'] = 'unknown'
    valid_from: date | None = None
    valid_until: date | None = None
    party_min: int | None = Field(None, ge=1)
    party_max: int | None = Field(None, ge=1)
    group_type: Literal['shared', 'private', 'custom', 'unknown'] = 'unknown'
    children: Literal['included', 'separate_quote', 'unknown'] = 'unknown'
    conditions: list[CatalogFact] = Field(default_factory=list)
    eligibility: PriceEligibility | None = None
    calculation: PriceCalculation | None = None
    reference_terms: ReferencePriceTerms | None = None
    prerequisites: list[PricePrerequisite] = Field(default_factory=list)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['imported', 'approved', 'conflict', 'retired'] = 'imported'

    @model_validator(mode='after')
    def price_bounds(self):
        if self.party_min and self.party_max and self.party_min > self.party_max:
            raise ValueError('Invalid party interval')
        if self.valid_from and self.valid_until and self.valid_from > self.valid_until:
            raise ValueError('Invalid validity interval')
        if self.calculation and (self.amount is None or self.calculation.final_amount != self.amount or self.calculation.final_amount < 0):
            raise ValueError('Price calculation must equal final unit amount')
        if self.audience == 'customer' and self.kind == 'settlement':
            raise ValueError('Settlement prices must remain internal')
        if self.reference_terms and self.kind != 'reference':
            raise ValueError('Reference terms cannot authorize a retail fare')
        if len({p.id for p in self.prerequisites}) != len(self.prerequisites):
            raise ValueError('Duplicate price prerequisite')
        if self.prerequisites and self.kind != 'retail':
            raise ValueError('Customer prerequisites apply to retail fares, not reference or internal prices')
        return self


class SupplementCalculation(Document):
    """Reviewed linkage, not authority to infer whether a guest wants a room."""
    offer_ids: list[str] = Field(min_length=1)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['imported','approved','conflict','retired'] = 'imported'

    @model_validator(mode='after')
    def unique_offers(self):
        if len(set(self.offer_ids)) != len(self.offer_ids):
            raise ValueError('Duplicate supplement offer')
        return self


class FinancialTerm(Document):
    """Sourced non-fare terms, reviewed independently from descriptive product facts."""
    id: str
    product_id: str
    kind: Literal['tip','room_supplement','optional_charge','refund','compensation','pricing_condition']
    description: str = Field(min_length=1)
    amount: Decimal | None = Field(None,ge=0,allow_inf_nan=False)
    currency: str | None = Field(None,pattern='^[A-Z]{3}$')
    unit: Literal['person_day','person_trip','room','event','unknown'] = 'unknown'
    conditions: list[str] = Field(default_factory=list)
    valid_from: date | None = None
    valid_until: date | None = None
    evidence: list[Evidence] = Field(min_length=1)
    audience: Literal['customer','internal'] = 'internal'
    status: Literal['imported','approved','conflict','retired'] = 'imported'
    calculation: SupplementCalculation | None = None

    @model_validator(mode='after')
    def interval(self):
        if self.valid_from and self.valid_until and self.valid_from>self.valid_until:
            raise ValueError('Invalid financial term validity')
        if self.calculation and (self.kind not in ('room_supplement','optional_charge') or
                self.unit not in ('person_trip','room') or self.amount is None or
                not self.currency or not self.valid_from or not self.valid_until):
            raise ValueError('Supplement arithmetic needs a dated charge, currency and supported quantity unit')
        return self


class CatalogMaterial(Document):
    schema_version: Literal[2] = 2
    id: str
    sha256: str = Field(pattern='^[0-9a-f]{64}$')
    blob_path: str
    mime_type: str
    entity_ids: list[str] = Field(default_factory=list)
    caption: str = ''
    location: Claim = Field(default_factory=Claim)
    season: Claim = Field(default_factory=Claim)
    usage_permission: Claim = Field(default_factory=Claim)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['imported', 'approved', 'conflict', 'retired'] = 'imported'


class ScopedRule(Document):
    id: str
    key: str
    value: Any
    scope: Scope = Field(default_factory=Scope)
    kind: Literal['fact', 'permission', 'method']
    evidence: list[Evidence] = Field(min_length=1)
    replaces: list[str] = Field(default_factory=list)
    status: Literal['imported','approved','conflict','retired'] = 'imported'
    audience: Literal['customer', 'internal'] = 'customer'


class PlanItem(Document):
    module_id: str
    note: str = ''


class TravelPlan(Document):
    schema_version: Literal[2] = 2
    id: str
    trip_id: str
    version: int = Field(1, ge=1)
    source_event_revision: int = Field(ge=0)
    items: list[PlanItem] = Field(min_length=1)
    constraints: dict[str, Claim] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)
    unconfirmed: list[str] = Field(default_factory=list)
    status: Literal['reference', 'superseded'] = 'reference'


def scopes_overlap(a: Scope, b: Scope):
    return all(not getattr(a, key) or not getattr(b, key) or
               set(getattr(a, key)) & set(getattr(b, key))
               for key in Scope.model_fields if key != 'schema_version')


def compile_rules(rules: list[ScopedRule]):
    """Reject unresolved conflicts. Exceptions must explicitly target their parent."""
    by_id = {r.id: r for r in rules}
    if len(by_id) != len(rules): raise ValueError('Duplicate rule IDs')
    for rule in rules:
        for old_id in rule.replaces:
            old = by_id.get(old_id)
            if not old or old.key != rule.key or old.kind != rule.kind or old.kind == 'permission':
                raise ValueError('Invalid exception or permission override')
            for key in ('supplier_ids', 'destination_ids', 'product_ids', 'service_modes'):
                parent, child = set(getattr(old.scope, key)), set(getattr(rule.scope, key))
                if parent and (not child or not child <= parent):
                    raise ValueError('Exception broadens parent scope')
    def visit(id, ancestors):
        if id in ancestors: raise ValueError('Cyclic rule exceptions')
        for parent in by_id[id].replaces: visit(parent, ancestors | {id})
    for id in by_id: visit(id, set())
    def ancestors(rule):
        return set(rule.replaces).union(*(ancestors(by_id[id]) for id in rule.replaces))
    for i, a in enumerate(rules):
        for b in rules[i+1:]:
            if a.key == b.key and a.value != b.value and scopes_overlap(a.scope, b.scope):
                if a.id not in ancestors(b) and b.id not in ancestors(a):
                    raise ValueError(f'Unresolved rule conflict: {a.id}, {b.id}')
                if a.id in b.replaces and b.id in a.replaces:
                    raise ValueError('Cyclic rule exceptions')
    return [r.model_dump(mode='json') for r in rules]


class IntroductionItem(Document):
    id: str
    kind: Literal['fact', 'material']
    reference_id: str
    image_role: Literal['overview','scene','stay','vehicle'] | None = Field(None, exclude_if=lambda v: v is None)
    # Alternate assets occupy the same slot, including on a language change.
    material_by_language: dict[Language, str] = Field(default_factory=dict, exclude_if=lambda v: not v)
    caption_by_language: dict[Language, str] = Field(default_factory=dict, exclude_if=lambda v: not v)

    @model_validator(mode='after')
    def material_variants(self):
        if (self.material_by_language or self.image_role) and self.kind != 'material':
            raise ValueError('Only image items have language variants')
        if (self.caption_by_language.keys()-self.material_by_language.keys()
                or any(not c.strip() or len(c)>300 for c in self.caption_by_language.values())):
            raise ValueError('Captions must belong to a declared image edition')
        return self


class Introduction(Document):
    id: str
    product_id: str
    version: str
    items: list[IntroductionItem] = Field(min_length=1)
    service_modes: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['imported', 'approved', 'conflict', 'retired'] = 'imported'


class Catalog(Document):
    schema_version: Literal[2] = 2
    entities: list[Entity] = Field(default_factory=list)
    prices: list[CatalogPrice] = Field(default_factory=list)
    financial_terms: list[FinancialTerm] = Field(default_factory=list)
    materials: list[CatalogMaterial] = Field(default_factory=list)
    rules: list[ScopedRule] = Field(default_factory=list)
    introductions: list[Introduction] = Field(default_factory=list)

    @model_validator(mode='after')
    def references(self):
        entities = {e.id: e for e in self.entities}
        prices = {p.id: p for p in self.prices}
        materials = {m.id: m for m in self.materials}
        financial_terms={t.id:t for t in self.financial_terms}
        if len({p.id for p in self.introductions}) != len(self.introductions):
            raise ValueError('Duplicate introduction ID')
        for package in self.introductions:
            product=entities.get(package.product_id)
            if not product or product.kind!='route':raise ValueError('Introduction needs a route')
            if len({i.id for i in package.items})!=len(package.items):raise ValueError('Duplicate introduction item')
            facts={f.id for f in product.facts}
            for item in package.items:
                if item.kind=='fact' and item.reference_id not in facts:raise ValueError('Introduction fact outside product')
                if item.kind=='material':
                    for mid in (item.reference_id, *item.material_by_language.values()):
                        if mid not in materials or package.product_id not in materials[mid].entity_ids:
                            raise ValueError('Introduction material outside product')
        if len(financial_terms)!=len(self.financial_terms):raise ValueError('Duplicate financial term ID')
        if any(t.product_id not in entities for t in self.financial_terms):raise ValueError('Missing financial term product')
        for term in self.financial_terms:
            if term.calculation and any(i not in prices or prices[i].product_id != term.product_id
                                       for i in term.calculation.offer_ids):
                raise ValueError('Supplement price outside product')
        for mapping, items in ((entities, self.entities), (prices, self.prices), (materials, self.materials)):
            if len(mapping) != len(items): raise ValueError('Duplicate catalogue ID')
        for entity in self.entities:
            facts = {f.id: f for f in entity.facts}
            if len(facts) != len(entity.facts):
                raise ValueError('Duplicate fact ID within product')
            def verify_qualifiers(id, path):
                if id in path or len(path) >= 8:
                    raise ValueError('Cyclic or excessively deep fact qualification')
                for ref in facts[id].qualifier_fact_ids:
                    if ref not in facts:
                        raise ValueError('Qualifier must reference a fact in the same object')
                    verify_qualifiers(ref, (*path, id))
            for fact in entity.facts:
                if len(set(fact.qualifier_fact_ids)) != len(fact.qualifier_fact_ids):
                    raise ValueError('Duplicate qualifier reference')
                verify_qualifiers(fact.id, ())
            for link in entity.shared_fact_refs:
                source=entities.get(link.entity_id)
                if source is None or source.id==entity.id or set(link.fact_ids)-{f.id for f in source.facts}:
                    raise ValueError('Broken direct shared fact reference')
            for ids, kind in ((entity.destination_ids, 'destination'), (entity.module_ids, 'module'), (entity.experience_ids, 'experience')):
                if any(i not in entities or entities[i].kind != kind for i in ids):
                    raise ValueError(f'Broken {kind} reference in {entity.id}')
            if set(entity.offer_ids) - prices.keys() or set(entity.material_ids) - materials.keys():
                raise ValueError('Missing offer or material')
        for price in self.prices:
            if price.product_id not in entities or entities[price.product_id].supplier_id != price.supplier_id:
                raise ValueError('Price supplier/product mismatch')
        for material in self.materials:
            if set(material.entity_ids) - entities.keys(): raise ValueError('Missing material entity')
        compile_rules(self.rules)
        return self


def customer_catalog(catalog: Catalog, today: date, mode=None):
    """Positive projection: raw documents, internal values, paths never leave here."""
    entities = []
    originals={e.id:e for e in catalog.entities}
    from beta.scoped_rules import resolve_rules
    raw_rules=[r.model_dump(mode='json') for r in catalog.rules]
    visible_ids = {e.id for e in catalog.entities if e.status == 'approved'}
    public_prices = {p.id for p in catalog.prices if p.status == 'approved' and p.audience == 'customer'
                     and ((p.kind == 'retail' and p.valid_from and p.valid_until and p.valid_until >= today)
                          or (p.kind == 'reference' and p.reference_terms and p.reference_terms.status == 'approved'
                              and (not p.valid_until or p.valid_until >= today)))}
    public_materials = {m.id for m in catalog.materials if m.status == 'approved'
                        and m.usage_permission.state == 'known' and m.usage_permission.value is True}

    def public_fact(fact, source_entity, application_entity):
        # Qualifications are authored data relations, never keyword inference.
        # A fact and its required conditions are one disclosure unit. If a
        # condition is private/expired/out of scope, do not publish a bare claim.
        if (fact.audience != 'customer' or fact.status != 'approved' or
                fact.valid_from and fact.valid_from > today or
                fact.valid_until and fact.valid_until < today or
                not scope_applies(fact.scope, source_entity, mode) or
                not scope_applies(fact.scope, application_entity, mode)):
            return None
        result = fact.model_dump(mode='json')
        if fact.key == 'introduction_copy':
            translations = result['value']
            translations.update(translations.pop('by_mode', {}).get(mode, {}))
        refs = result.pop('qualifier_fact_ids', [])
        if refs:
            originals_by_id = {f.id: f for f in originals[source_entity['id']].facts}
            qualifiers = [public_fact(originals_by_id[id], source_entity, application_entity) for id in refs]
            if any(q is None for q in qualifiers): return None
            result['qualifying_facts'] = qualifiers
        return result
    for entity in catalog.entities:
        if entity.id not in visible_ids: continue
        value = entity.model_dump(mode='json')
        value['available_introductions']=[{'id':p.id,'version':p.version,'item_count':len(p.items)}
            for p in catalog.introductions if p.product_id==entity.id and p.status=='approved'
            and (not p.service_modes or mode in p.service_modes)]
        value['facts'] = [public for f in entity.facts if (public := public_fact(f, value, value)) is not None]
        # Explicit, reviewed, one-hop reuse. A link is not authority to expose
        # an internal/expired/mode-inapplicable fact or overwrite an exception.
        value.pop('shared_fact_refs',None)
        origins=[];seen=set()
        for link in entity.shared_fact_refs:
            source=originals[link.entity_id]
            if link.status!='approved' or source.id not in visible_ids:continue
            source_view=source.model_dump(mode='json')
            if any(r['kind']=='permission' and r['key']=='tool:read_catalog' and r['value'] is False
                   for r in resolve_rules(raw_rules,source_view,mode,include_internal=True)):continue
            for f in source.facts:
                if f.id not in link.fact_ids or (source.id,f.id) in seen:continue
                if (f.audience!='customer' or f.status!='approved' or
                    f.valid_from and f.valid_from>today or f.valid_until and f.valid_until<today or
                    not scope_applies(f.scope,source_view,mode) or not scope_applies(f.scope,value,mode)):continue
                seen.add((source.id,f.id))
                public = public_fact(f, source_view, value)
                if public is None: continue
                value['facts'].append(public)
                origins.append({'fact_id':f.id,'key':f.key,'source_entity_id':source.id,
                                'application_evidence':[e.model_dump(mode='json') for e in link.evidence]})
        if origins:
            value['shared_fact_origins']=origins
            value['shared_fact_resolution']='Explicitly linked public source facts. Local and shared values coexist; no silent override. Inspect differing values and applicability before answering.'
        value['offer_ids'] = [i for i in entity.offer_ids if i in public_prices]
        value['financial_terms']=[t.model_dump(mode='json') for t in catalog.financial_terms
            if t.product_id==entity.id and t.status=='approved' and t.audience=='customer'
            and (not t.valid_until or t.valid_until>=today)]
        for term in value['financial_terms']:
            if term['calculation']:
                term['calculation']['offer_ids']=[i for i in term['calculation']['offer_ids'] if i in public_prices]
        value['material_ids'] = [i for i in entity.material_ids if i in public_materials]
        value['material_references'] = [{'id':m.id,'caption':m.caption,
            'location':m.location.model_dump(mode='json'),'season':m.season.model_dump(mode='json'),
            'scope':'Approved product reference. An unknown location or season is not a verified place or travel-date representation.'}
            for m in catalog.materials if m.id in value['material_ids']]
        for key in ('module_ids', 'experience_ids', 'destination_ids'):
            value[key] = [i for i in value[key] if i in visible_ids]
        # Source references are sufficient; source excerpts may include private adjacent cells.
        def references_only(obj):
            if isinstance(obj, dict):
                return {k: references_only(v) for k, v in obj.items() if k not in ('quote', 'blob_path')}
            if isinstance(obj, list): return [references_only(v) for v in obj]
            return obj
        entities.append(references_only(value))
    return entities
