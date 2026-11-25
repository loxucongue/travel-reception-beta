"""Business documents: explicit relationships, independent of storage/UI layout.

These schemas validate structure and provenance, never interpret customer intent.
Model judgments remain claims supported by customer events, not keyword rules.
"""
from datetime import date
from typing import Any, Literal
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


class TripNeeds(Document):
    customer_id: str
    conversation_ids: list[str]=Field(default_factory=list)
    current_priority: Claim=Field(default_factory=Claim)
    destination: Claim=Field(default_factory=Claim)
    dates: Claim=Field(default_factory=Claim)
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
    pending_questions: list[dict[str,Any]]=Field(default_factory=list)


class Fact(Document):
    id: str
    topic: str
    text: str
    evidence: list[Evidence]=Field(min_length=1)
    conditions: dict[str,Any]=Field(default_factory=dict)
    status: Literal['imported','approved','conflict','retired']='imported'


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
    conditions: dict[str,Any]=Field(default_factory=dict)
    evidence: list[Evidence]=Field(min_length=1)
    status: Literal['imported','approved','conflict','retired']='imported'

    @model_validator(mode='after')
    def boundaries(self):
        if self.party_min>self.party_max or (self.valid_from and self.valid_until and self.valid_from>self.valid_until):
            raise ValueError('Invalid offer interval')
        if self.status=='approved' and (not self.valid_from or not self.valid_until or self.per_person is None):
            raise ValueError('An executable price needs explicit validity and amount')
        if self.per_person is not None:
            from decimal import Decimal, InvalidOperation
            try:price=Decimal(self.per_person)
            except InvalidOperation as exc:raise ValueError('Invalid price') from exc
            if not price.is_finite() or price<0:raise ValueError('Invalid price')
        return self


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
    material_ids: list[str]=Field(default_factory=list)
    offer_ids: list[str]=Field(default_factory=list)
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
        return self


DOCUMENT_TYPES={'customer':Customer,'trip':TripNeeds,'route':Route,'material':Material,'offer':Offer,'scenario':Scenario}
