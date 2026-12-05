"""Explicit test preconditions; never classify a live customer's words."""
from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Literal
from datetime import datetime, timedelta
from beta.db import put, Record, uid
from beta.catalog import TravelPlan
from beta.domain import Claim, Evidence, TripNeeds
from typing import Any
from beta.communication import CommunicationState, CommunicationUpdate


class HistoryMessage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    role: Literal['user', 'assistant']
    content: str = Field(min_length=1)
    occurred_at: datetime | None = None
    actor: Literal['advisor'] | None = None

    @field_validator('occurred_at')
    @classmethod
    def require_timezone(cls,value):
        if value and value.tzinfo is None:raise ValueError('Historical event requires timezone')
        return value


class CommunicationFixture(BaseModel):
    model_config = ConfigDict(extra='forbid')
    field: str
    value: str
    history_index: int = Field(ge=0)


class DueEvent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['followup']
    purpose: Literal['contact_invitation', 'alternative_introduction', 'value_followup','advisor_followup']
    advisor_history_index: int | None = Field(None,ge=0)
    advance_minutes: int = Field(gt=0, le=10080)
    business_time: datetime | None = None
    intervention: Literal['none','customer_message','handoff','declined','already_followed'] = 'none'
    content: str = ''
    expected_status: Literal['cancelled','evaluation_pending'] | None = None


class ReplaySource(BaseModel):
    model_config = ConfigDict(extra='forbid')
    history_index: int = Field(ge=0)
    quote: str = Field(min_length=1)


class AdvisorSupplementEvent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['advisor_supplement']
    advisor_history_index: int = Field(ge=0)
    advance_minutes: int = Field(gt=0,le=10080)
    business_time: datetime | None = None
    intervention: Literal['none','customer_message','handoff','declined','already_followed'] = 'none'
    content: str = ''
    expected_status: Literal['cancelled','evaluation_pending'] | None = None


class ReplayClaim(BaseModel):
    model_config = ConfigDict(extra='forbid')
    domain: Literal['trip', 'communication']
    field: str
    topic: str = ''
    value: Any = None
    state: Literal['unknown','known','undecided','declined','inferred','superseded']
    sources: list[ReplaySource] = Field(min_length=1)


class ScenarioFixture(BaseModel):
    model_config = ConfigDict(extra='forbid')
    history: list[HistoryMessage] = Field(default_factory=list)
    communication: list[CommunicationFixture] = Field(default_factory=list)
    events: list[DueEvent | AdvisorSupplementEvent] = Field(default_factory=list)
    replay_claims: list[ReplayClaim] = Field(default_factory=list)
    replay_contact_quotes: list[ReplaySource] = Field(default_factory=list)
    replay_plans: list[TravelPlan] = Field(default_factory=list)
    plan_constraint_sources: dict[str, dict[str, list[ReplaySource]]] = Field(default_factory=dict)
    last_followup_at: datetime | None = None


def install_fixture(db, session, data):
    fixture = ScenarioFixture.model_validate(data)
    messages=[]
    for m in fixture.history:
        message=put(db,'message',m.model_dump(mode='json',exclude_none=True),owner=session.id)
        # Some Windows clocks produce equal timestamps across rapid inserts.
        # Replay order comes from the frozen history, never random UUID order.
        if messages and message.created_at<=messages[-1].created_at:
            message.created_at=messages[-1].created_at+timedelta(microseconds=1)
        messages.append(message)
    state = CommunicationState().model_dump(mode='json')
    for item in fixture.communication:
        source = messages[item.history_index]
        if source.payload['role'] != 'user':
            raise ValueError('Fixture communication evidence must be a customer message')
        update = CommunicationUpdate(field=item.field,value=item.value,source_id=source.id,quote=source.payload['content'])
        state[item.field] = Claim(value=update.value,state='known',evidence=[Evidence(source_id=source.id,
            quote=update.quote,source_kind='customer_event')],updated_event_revision=session.revision).model_dump(mode='json')
    trip = db.get(Record, session.payload['trip_id']) if fixture.replay_claims else None
    needs = dict(trip.payload) if trip else {}
    for item in fixture.replay_claims:
        evidence = []
        for ref in item.sources:
            if ref.history_index >= len(messages):
                raise ValueError('Replay evidence is outside history')
            source = messages[ref.history_index]
            if source.payload['role'] != 'user' or ref.quote not in source.payload['content']:
                raise ValueError('Replay evidence must match a customer message')
            evidence.append(Evidence(source_id=source.id, source_kind='customer_event', quote=ref.quote))
        claim = Claim(value=item.value, state=item.state, evidence=evidence,
                      updated_event_revision=session.revision).model_dump(mode='json')
        if item.domain == 'communication':
            if item.topic or item.field not in CommunicationState.model_fields:
                raise ValueError('Invalid replay communication field')
            CommunicationUpdate(field=item.field, value=item.value, source_id=evidence[0].source_id, quote=evidence[0].quote)
            state[item.field] = claim
        else:
            if not trip:
                raise ValueError('Replay requires a trip')
            grouped = item.field in ('interests', 'concerns')
            if bool(item.topic) != grouped or item.field not in TripNeeds.model_fields:
                raise ValueError('Invalid replay trip field')
            needs[item.field] = ({**needs.get(item.field, {}), item.topic: claim} if grouped else claim)
            TripNeeds.model_validate(needs)
    if trip:
        trip.payload = needs
    for original in fixture.replay_plans:
        refs=fixture.plan_constraint_sources.get(original.id,{})
        if set(refs)!=set(original.constraints):
            raise ValueError('Every replay plan constraint needs an explicit source mapping')
        plan=original.model_copy(deep=True)
        for field, claim in plan.constraints.items():
            evidence=[]
            for ref in refs[field]:
                if ref.history_index>=len(messages):
                    raise ValueError('Plan evidence is outside history')
                source=messages[ref.history_index]
                if source.payload['role']!='user' or ref.quote not in source.payload['content']:
                    raise ValueError('Plan evidence must match a customer message')
                evidence.append(Evidence(source_id=source.id,source_kind='customer_event',quote=ref.quote))
            # Validate anew: an assignment must not bypass Claim's evidence requirement.
            plan.constraints[field]=Claim(value=claim.value,state=claim.state,evidence=evidence,
                                          updated_event_revision=session.revision)
        plan.id=uid()
        plan.trip_id=session.payload['trip_id']
        plan.source_event_revision=session.revision
        put(db,'travel_plan',plan.model_dump(mode='json'),owner=session.id,id=plan.id)
    if set(fixture.plan_constraint_sources)-{p.id for p in fixture.replay_plans}:
        raise ValueError('Constraint source mapping references an absent replay plan')
    for event in fixture.events:
        if event.kind=='advisor_supplement' or event.purpose=='advisor_followup':
            idx=event.advisor_history_index
            if idx is None or idx>=len(messages) or messages[idx].payload.get('actor')!='advisor' or messages[idx].payload['role']!='assistant':
                raise ValueError('Advisor replay requires a frozen advisor reply source')
    session.payload = {**session.payload, 'communication':state,'replay_history_ids':[m.id for m in messages]}
    if fixture.replay_contact_quotes:
        from beta.communication_memory import AssistantHistory,validate_contact_quotes,HISTORY_SCOPE
        quotes=[]
        for ref in fixture.replay_contact_quotes:
            if ref.history_index>=len(messages):raise ValueError('Contact memory is outside replay history')
            quotes.append({'message_id':messages[ref.history_index].id,'quote':ref.quote})
        model=AssistantHistory(contact_quotes=quotes)
        validate_contact_quotes(model,[{'id':m.id,**m.payload} for m in messages])
        session.payload={**session.payload,'assistant_contact_history':{**model.model_dump(),
            'source_revision':session.revision,'release_id':session.payload['release_id'],
            'message_count':len(messages),'scope':HISTORY_SCOPE}}
    if fixture.last_followup_at:
        session.payload={**session.payload,'last_followup_at':fixture.last_followup_at.isoformat()}
    return fixture.model_dump(mode='json')


def apply_intervention(db, session, event):
    from beta.business_clock import business_now
    kind = event.get('intervention', 'none')
    if kind == 'none': return
    if kind in ('customer_message','declined'):
        if not event.get('content'): raise ValueError('Customer intervention needs actual message text')
        source=put(db,'message',{'role':'user','content':event['content'],'occurred_at':business_now().isoformat()},owner=session.id)
        if kind=='customer_message':
            session.revision+=1
        else:
            state=CommunicationState.model_validate(session.payload.get('communication',{})).model_dump(mode='json')
            state['proactive_permission']=Claim(value='declined',state='known',evidence=[Evidence(
                source_id=source.id,source_kind='customer_event',quote=event['content'])],
                updated_event_revision=session.revision).model_dump(mode='json')
            session.payload={**session.payload,'communication':state}
    elif kind=='handoff':
        session.revision+=1
        session.payload={**session.payload,'handoff':'Evaluation operator takeover','advisor_followup':None,'followup':None}
        put(db,'operator_event',{'action':'handoff','fixture':True},owner=session.id)
    elif kind=='already_followed':
        message=put(db,'message',{'role':'assistant','content':event.get('content') or 'Earlier rehearsal followup',
                                'fixture':True,'proactive':True},owner=session.id)
        session.payload={**session.payload,'last_followup_at':business_now().isoformat()}
        put(db,'followup_history',{'message_id':message.id,'fixture':True},owner=session.id)
    else:
        raise ValueError('Unsupported intervention')
