"""Sourced communication state; interpretation is provided by the main Agent."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from beta.domain import Claim


class CommunicationUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    field: Literal['channel_preference', 'contact_status', 'proactive_permission']
    value: Literal['current_platform','alternate_channel','undecided',
                   'not_provided','provided','customer_reports_added','unusable','allowed','declined'] = Field(
        description='channel_preference: current_platform, alternate_channel, undecided; '
                    'contact_status: not_provided, provided, customer_reports_added, unusable; '
                    'proactive_permission: allowed, declined, undecided')
    source_id: str
    quote: str = Field(min_length=1)

    @model_validator(mode='after')
    def valid_value(self):
        allowed = {
            'channel_preference': {'current_platform', 'alternate_channel', 'undecided'},
            'contact_status': {'not_provided', 'provided', 'customer_reports_added', 'unusable'},
            'proactive_permission': {'allowed', 'declined', 'undecided'},
        }
        if self.value not in allowed[self.field]:
            raise ValueError(f'For {self.field}, value must be one of: '+', '.join(sorted(allowed[self.field])))
        return self


class CommunicationState(BaseModel):
    model_config = ConfigDict(extra='forbid')
    channel_preference: Claim = Field(default_factory=Claim)
    contact_status: Claim = Field(default_factory=Claim)
    proactive_permission: Claim = Field(default_factory=Claim)


def followup_block_reason(payload, purpose, policy=None):
    state = CommunicationState.model_validate(payload.get('communication', {}))
    def known(claim, values):
        return claim.state == 'known' and claim.value in values
    if known(state.proactive_permission, {'declined'}):
        return 'customer_declined_proactive_contact'
    if purpose == 'contact_invitation':
        if known(state.channel_preference, {'current_platform'}):
            return 'customer_prefers_current_platform'
        if known(state.contact_status, {'provided', 'customer_reports_added'}):
            return 'contact_already_provided'
    if (policy or {}).get('stop_followups_after_contact_added',False) and known(state.contact_status, {'customer_reports_added'}):
        return 'customer_reports_external_contact_added'
    return None
