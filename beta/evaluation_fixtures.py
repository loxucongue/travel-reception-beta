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
