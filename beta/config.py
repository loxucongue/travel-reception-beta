import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MarketStyle(BaseModel):
    """Explicit rehearsal entry point, independent of guest language or passport."""
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    chinese_script: Literal['Hans','Hant'] | None = Field(None,exclude_if=lambda v:v is None)
    guidance: str = Field(min_length=1, max_length=1600)
    source: str = Field(min_length=1, max_length=240)


class Mode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    goal: str
    markets: dict[str, MarketStyle] = Field(default_factory=dict, exclude_if=lambda x: not x)

    @field_validator('markets')
    @classmethod
    def check_keys(cls, values):
        if any(not k.strip() or k != k.strip() for k in values):
            raise ValueError('Market ids must be nonempty and unambiguous')
        return values

    core_skills: list[str] = Field(default_factory=list, description='Shared configured methods active for this service mode. Product-specific methods remain selected by the agent on demand.')
    value_followup_minutes: int | None = Field(None, ge=1, le=1440, exclude_if=lambda value: value is None,
        description='Delay for after-response help in this mode. Does not change quote invitations or scheduled introductions.')
    contact_followup_minutes: int | None = Field(None, ge=1, le=1440, exclude_if=lambda value: value is None,
        description='Delay for an optional after-response invitation review in this mode. No automatic sending.')
    chinese_script: Literal['Hans','Hant'] | None = Field(None, exclude_if=lambda value: value is None,
        description='Chinese template script only. Does not select a language, nationality, or contact policy.')
    proactive_contact: bool = Field(False, description='Allows proactive invitations to share external contact details; does not prohibit all useful on-platform follow-up.')
    response_style: str = 'You are advising a guest in instant messaging. Address the current question first, usually in two or three short paragraphs; expand when the guest requests detail, comparisons or a complete itinerary. The catalogue is reference material, not a list to recite. Ask follow-up questions according to the current need rather than turning the chat into a questionnaire.'


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_rounds: int = Field(8, ge=1, le=8, description='Maximum tool-enabled model rounds within the same timeout and cost budget. Customer replies may have one additional tool-free, budget-limited closing response only when that experimental option is enabled; proactive followups do not.')
    budget_closing_response: bool = Field(False, description='Experimental tool-free closing; disabled until the selected provider passes protocol and conversation acceptance.')
    timeout_seconds: int = Field(90, ge=10, le=180)
    max_output_tokens: int = Field(4096, ge=100, le=16384,
        description='Provider completion budget; reasoning-enabled models may spend this on reasoning as well as visible text. This is not a desired reply length.')
    daily_followups: int = Field(1, ge=0, le=1)
    silence_evaluation_enabled: bool = Field(False, exclude_if=lambda enabled: not enabled, description='Opt-in: after an ordinary completed inbound reply, schedule one value_followup evaluation if no task exists. The model may wait; this does not require an invitation or message. Existing time, consent and human-control boundaries apply.')
    stop_followups_after_contact_added: bool = Field(True, description='Stop proactive tasks after the customer reports adding an external contact. Providing an ID alone is different; ordinary inbound questions remain answerable unless human control applies.')
    followup_opportunities: bool = Field(False, strict=True, exclude_if=lambda v:not v)
    followup_consultation_minimum: int = Field(3, ge=1, le=40, exclude_if=lambda v:v==3)
    followup_horizon_days: int = Field(7, ge=1, le=365, description='Business limit from the last customer message, not a guarantee of channel availability. At the deadline proactive evaluation and output stop.')
    followup_reply_delay_minutes: int = Field(5, ge=1, le=1440, description='Delay after a successfully committed reply, when the model selects after_response timing. Does not automatically classify a reply as a quote or create a task.')
    followup_alternative_delay_minutes: int = Field(60, ge=1, le=1440, description='Delay after a completed reply when the agent selects alternative_introduction with after_response timing. Applies to reference introductions across products, not a destination keyword trigger.')
    followup_daily_at: str = Field('20:00', pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$', description='Local policy time for the next daily evaluation selected by the model. Due means evaluate, not necessarily send.')
    advisor_followup_enabled: bool = True
    advisor_followup_delay_minutes: int = Field(30,ge=1,le=1440,description='After an authenticated advisor reply, allow one limited followup evaluation. Human ownership remains in effect.')
    timezone: str = "Asia/Taipei"
    quiet_start: int = Field(1, ge=0, le=23)
    quiet_end: int = Field(7, ge=0, le=23)

    @field_validator('timezone')
    @classmethod
    def valid_timezone(cls, value):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError('Unknown policy timezone') from exc
        return value


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
