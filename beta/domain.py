"""Business documents: explicit relationships, independent of storage/UI layout.

These schemas validate structure and provenance, never interpret customer intent.
Model judgments remain claims supported by customer events, not keyword rules.
"""
from datetime import date
from typing import Annotated, Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Document(BaseModel):
    model_config=ConfigDict(extra='forbid')
    schema_version: int=Field(1,ge=1)


class Evidence(Document):
    source_id: str=Field(min_length=1)
    pointer: str=''
    quote: str=''
    sha256: str=Field('',pattern=r'^(|[0-9a-f]{64})$')
    source_kind: Literal['customer_event','advisor_event','business_document','legacy_release','operator_review']


class CountRange(BaseModel):
    """Customer-stated bounds, not a chosen count or a price input."""
    model_config = ConfigDict(extra='forbid', strict=True)
    min: int | None = Field(None, ge=1, le=365)
    max: int | None = Field(None, ge=1, le=365)

    @model_validator(mode='after')
    def ordered(self):
        if self.min is None and self.max is None:
            raise ValueError('At least one count bound is required')
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError('Count bounds must be ordered')
        return self


class TravelDuration(BaseModel):
    """Customer time allowance and its basis, interpreted by the Agent."""
    model_config = ConfigDict(extra='forbid')
    days: Annotated[int, Field(strict=True, ge=1, le=365)] | CountRange | None = None
    scope: Literal['whole_trip', 'local_itinerary', 'unspecified'] = 'unspecified'


class TravelDateOption(BaseModel):
    model_config = ConfigDict(extra='forbid')
    year: int | None = Field(None, ge=1900, le=2200, strict=True)
    month: int = Field(ge=1, le=12, strict=True)
    day: int | None = Field(None, ge=1, le=31, strict=True)

    @model_validator(mode='after')
    def valid_date(self):
        if self.day is not None:
            date(self.year or 2000, self.month, self.day)
        return self


class TravelDateChoices(BaseModel):
    """Agent-interpreted meaning and precision; never a selected booking."""
    model_config = ConfigDict(extra='forbid')
    meaning: Literal['departure', 'arrival', 'return', 'local_service', 'holiday', 'unspecified'] = Field('unspecified',
        description='Role of this one timing constraint. A travel arrival, including transit, is arrival. Use local_service only for the guest’s stated or explicitly hypothetical start of local touring. These are distinct events even on the same date. Use return with an empty place for a return deadline with no stated endpoint. It sets neither a departure from the destination nor an arrival home. Keep the stated bounds separate from earlier assumptions.')
    place: str = Field('', description='For a return or deadline, copy the place exactly from this event clause. Leave blank if missing. A prior departure does not establish where a guest needs to be by a deadline.')
    relation: Literal['alternatives', 'window', 'approximate', 'not_after', 'not_before'] = Field('alternatives',
        description='alternatives: separate options; window: two endpoints of this same constraint; approximate: one stated anchor; not_after/not_before: one inclusive customer-stated deadline/earliest date. Do not invent numerical flexibility bounds.')
    alternatives: list[TravelDateOption] = Field(min_length=1, max_length=24)

    @model_validator(mode='after')
    def unique(self):
        keys=[(v.year,v.month,v.day) for v in self.alternatives]
        if len(keys)!=len(set(keys)):
            raise ValueError('Duplicate date alternatives')
        if self.relation=='approximate' and len(keys)!=1:
            raise ValueError('An approximate date has one anchor, not invented endpoints')
        if self.relation in ('not_after','not_before') and len(keys)!=1:
            raise ValueError('A date bound needs its one stated endpoint')
        if self.relation=='window':
            if len(keys)!=2:
                raise ValueError('A window needs its two stated endpoints')
            a,b=self.alternatives
            if all(v is not None for v in (a.year,a.day,b.year,b.day)) and date(a.year,a.month,a.day)>date(b.year,b.month,b.day):
                raise ValueError('Date window endpoints must be ordered')
        return self


class TravelDateWindow(BaseModel):
    """A bounded query interval, never a selected departure or booking."""
    model_config = ConfigDict(extra='forbid')
    start: date
    end: date

    @model_validator(mode='after')
    def bounded(self):
        if not 0 <= (self.end-self.start).days <= 365:
            raise ValueError('Date window must be ordered and at most 366 calendar days')
        return self


class Claim(Document):
    value: Any=None
    state: Literal['unknown','known','undecided','declined','inferred','superseded']='unknown'
    evidence: list[Evidence]=Field(default_factory=list)
    updated_event_revision: int=0
    supersedes: str|None=None

    @model_validator(mode='after')
    def sourced(self):
        if self.state!='unknown' and not self.evidence:
            raise ValueError('A non-unknown claim needs source evidence')
        return self


class Customer(Document):
    display_name: str=''
    language: str=''
    timezone: str='Asia/Taipei'
    external_identities: list[dict[str,str]]=Field(default_factory=list)
    # Private contacts are never included in evaluation exports by default.
    contacts: list[dict[str,str]]=Field(default_factory=list)
    consent: dict[str,Claim]=Field(default_factory=dict)
    trip_ids: list[str]=Field(default_factory=list)


GROUPED_TRIP_FIELDS = ('interests', 'concerns', 'dates')


class ConsultationQuestion(Document):
    topic: str
    session_id: str
    source_id: str
    quote: str
    product_id: str = ''
    status: Literal['open','partial','answered','resolved','withdrawn','corrected']
    remaining: str = ''
    answer_id: str = ''
    feedback_id: str = ''
    feedback: str = ''


class TripNeeds(Document):
    schema_version: Literal[2] = 2
    customer_id: str
    conversation_ids: list[str]=Field(default_factory=list)
    current_priority: Claim=Field(default_factory=Claim)
    origin: Claim=Field(default_factory=Claim, description='Customer-stated departure place; independent of reply language, nationality and the operating timezone.')
    destination: Claim=Field(default_factory=Claim)
    dates: dict[str,Claim]=Field(default_factory=dict,
        description='Independent timing constraints keyed by stable topic. Updating one arrival/departure/deadline preserves the others and their individual customer evidence.')
    duration: Claim=Field(default_factory=Claim)
    party_size: Claim=Field(default_factory=Claim)
    composition: Claim=Field(default_factory=Claim)
    # Family/solo describes companions; private/shared describes purchase mode.
    travel_party: Claim=Field(default_factory=Claim)
    service_mode: Claim=Field(default_factory=Claim)
    budget: Claim=Field(default_factory=Claim)
    interests: dict[str,Claim]=Field(default_factory=dict)
    concerns: dict[str,Claim]=Field(default_factory=dict)
    accessibility: Claim=Field(default_factory=Claim)
    discussing_routes: list[str]=Field(default_factory=list)
    recommended_routes: list[str]=Field(default_factory=list)
    selected_route: Claim=Field(default_factory=Claim)
    decision_participants: Claim=Field(default_factory=Claim)
    pending_questions: list[ConsultationQuestion]=Field(default_factory=list)


class Fact(Document):
    id: str
    topic: str
    text: str
    evidence: list[Evidence]=Field(min_length=1)
    conditions: dict[str,Any]=Field(default_factory=dict)
    status: Literal['imported','approved','conflict','retired']='imported'
    product_quotes: list[str]|None=None
    separation_status: Literal['raw','candidate','reviewed']='raw'

    @model_validator(mode='after')
    def quotes_are_source_spans(self):
        if self.product_quotes is not None and any(not q.strip() or q not in self.text for q in self.product_quotes):
            raise ValueError('Product excerpts must be exact, nonempty source spans')
        if self.separation_status!='raw' and self.product_quotes is None:
            raise ValueError('Separated facts require explicit excerpts, including an empty list for policy-only sources')
        return self


class ContentModule(Document):
    id: str
    purpose: str
    reference_text: str=''
    fact_ids: list[str]=Field(default_factory=list)
    material_ids: list[str]=Field(default_factory=list)
    usage: Literal['introduction','reference','followup']='reference'
    # The source order is a reference outline, never a mandatory send queue.
    source_order: int|None=None
    evidence: list[Evidence]=Field(min_length=1)


class Material(Document):
    id: str
    title: str
    media_type: str='image'
    mime_type: str=''
    sha256: str=Field('',pattern=r'^(|[0-9a-f]{64})$')
    bytes: int=Field(0,ge=0)
    blob_path: str=''
    route_ids: list[str]=Field(default_factory=list)
    description: str=''
    evidence: list[Evidence]=Field(min_length=1)
    available: bool=False


class Scenario(Document):
    id: str
    topic: str
    customer_example: str=''
    handling_method: str=''
    reference_answer: str=''
    fact_ids: list[str]=Field(default_factory=list)
    route_ids: list[str]=Field(default_factory=list)
    exclusions: list[str]=Field(default_factory=list)
    evidence: list[Evidence]=Field(min_length=1)
    status: Literal['imported','approved','conflict']='imported'


class Offer(Document):
    id: str
    route_id: str
    title: str
    currency: str='CNY'
    valid_from: date|None=None
    valid_until: date|None=None
    service_mode: Literal['shared','private','custom']
    party_min: int=Field(1,ge=1)
    party_max: int=Field(99,ge=1)
    per_person: str|None=None
    pricing_basis: Literal['dated','current_reference']='dated'
    conditions: dict[str,Any]=Field(default_factory=dict)
    evidence: list[Evidence]=Field(min_length=1)
    status: Literal['imported','approved','conflict','retired']='imported'

    @model_validator(mode='after')
    def boundaries(self):
        if self.party_min>self.party_max or (self.valid_from and self.valid_until and self.valid_from>self.valid_until):
            raise ValueError('Invalid offer interval')
        if self.status=='approved' and (self.per_person is None or (self.pricing_basis=='dated' and (not self.valid_from or not self.valid_until))):
            raise ValueError('An executable price needs explicit validity and amount')
        if self.per_person is not None:
            from decimal import Decimal, InvalidOperation
            try:price=Decimal(self.per_person)
            except InvalidOperation as exc:raise ValueError('Invalid price') from exc
            if not price.is_finite() or price<0:raise ValueError('Invalid price')
        return self


class ItineraryDay(Document):
    day: int=Field(ge=1,le=365)
    activities: str
    evidence: list[Evidence]=Field(min_length=1)
    overnight_city: Claim=Field(default_factory=Claim)
    hotel: Claim=Field(default_factory=Claim)
    transport_duration: Claim=Field(default_factory=Claim)
    # A city mentioned among visits does not establish that night's hotel.


class Route(Document):
    id: str
    name: str
    source_version: str
    aliases: list[str]=Field(default_factory=list)
    destinations: list[str]
    days: int|None=None
    status: Literal['imported','reviewed','disabled']='imported'
    facts: list[Fact]=Field(default_factory=list)
    modules: list[ContentModule]=Field(default_factory=list)
    scenarios: list[Scenario]=Field(default_factory=list)
    scenario_ids: list[str]=Field(default_factory=list)
    material_ids: list[str]=Field(default_factory=list)
    offer_ids: list[str]=Field(default_factory=list)
    itinerary_days: list[ItineraryDay]=Field(default_factory=list)
    itinerary_status: Literal['unknown','imported','reviewed']='unknown'
    source: Evidence
    unresolved: list[dict[str,Any]]=Field(default_factory=list)
    # Full source remains addressable; hidden old prompts are never executed.
    archived_fields: list[str]=Field(default_factory=list)

    @model_validator(mode='after')
    def references(self):
        for objects in (self.facts,self.modules,self.scenarios):
            ids=[o.id for o in objects]
            if len(ids)!=len(set(ids)):raise ValueError('Duplicate route child ID')
        materials=set(self.material_ids)
        if any(set(m.material_ids)-materials for m in self.modules):
            raise ValueError('Module material outside route manifest')
        days=[d.day for d in self.itinerary_days]
        if len(days)!=len(set(days)) or (self.days and any(d>self.days for d in days)):
            raise ValueError('Invalid or duplicate itinerary day')
        return self


DOCUMENT_TYPES={'customer':Customer,'trip':TripNeeds,'route':Route,'material':Material,'offer':Offer,'scenario':Scenario}
