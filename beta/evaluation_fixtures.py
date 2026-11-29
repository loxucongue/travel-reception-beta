"""Explicit test preconditions; never classify a live customer's words."""
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from beta.db import put
from beta.domain import Claim, Evidence
from beta.communication import CommunicationState, CommunicationUpdate


class HistoryMessage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    role: Literal['user', 'assistant']
    content: str = Field(min_length=1)


class CommunicationFixture(BaseModel):
    model_config = ConfigDict(extra='forbid')
    field: str
    value: str
    history_index: int = Field(ge=0)


class DueEvent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['followup']
    purpose: Literal['contact_invitation', 'alternative_introduction', 'value_followup']
    advance_minutes: int = Field(gt=0, le=10080)
    intervention: Literal['none','customer_message','handoff','declined','already_followed'] = 'none'
    content: str = ''
    expected_status: Literal['cancelled','evaluation_pending'] | None = None


class ScenarioFixture(BaseModel):
    model_config = ConfigDict(extra='forbid')
    history: list[HistoryMessage] = Field(default_factory=list)
    communication: list[CommunicationFixture] = Field(default_factory=list)
    events: list[DueEvent] = Field(default_factory=list)


def install_fixture(db, session, data):
    fixture = ScenarioFixture.model_validate(data)
    messages = [put(db,'message',m.model_dump(),owner=session.id) for m in fixture.history]
    state = CommunicationState().model_dump(mode='json')
    for item in fixture.communication:
        source = messages[item.history_index]
        if source.payload['role'] != 'user':
            raise ValueError('Fixture communication evidence must be a customer message')
        update = CommunicationUpdate(field=item.field,value=item.value,source_id=source.id,quote=source.payload['content'])
        state[item.field] = Claim(value=update.value,state='known',evidence=[Evidence(source_id=source.id,
            quote=update.quote,source_kind='customer_event')],updated_event_revision=session.revision).model_dump(mode='json')
    session.payload = {**session.payload, 'communication':state}
    return fixture.model_dump(mode='json')


def apply_intervention(db, session, event):
    from beta.business_clock import business_now
    kind = event.get('intervention', 'none')
    if kind == 'none': return
    if kind in ('customer_message','declined'):
        if not event.get('content'): raise ValueError('Customer intervention needs actual message text')
        source=put(db,'message',{'role':'user','content':event['content']},owner=session.id)
        if kind=='customer_message':
            session.revision+=1
        else:
            state=CommunicationState.model_validate(session.payload.get('communication',{})).model_dump(mode='json')
            state['proactive_permission']=Claim(value='declined',state='known',evidence=[Evidence(
                source_id=source.id,source_kind='customer_event',quote=event['content'])],
                updated_event_revision=session.revision).model_dump(mode='json')
            session.payload={**session.payload,'communication':state}
    elif kind=='handoff':
        session.payload={**session.payload,'handoff':'Evaluation operator takeover'}
        put(db,'operator_event',{'action':'handoff','fixture':True},owner=session.id)
    elif kind=='already_followed':
        message=put(db,'message',{'role':'assistant','content':event.get('content') or 'Earlier rehearsal followup',
                                'fixture':True,'proactive':True},owner=session.id)
        session.payload={**session.payload,'last_followup_at':business_now().isoformat()}
        put(db,'followup_history',{'message_id':message.id,'fixture':True},owner=session.id)
    else:
        raise ValueError('Unsupported intervention')
