import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


TOOLS = {"search_knowledge", "read_knowledge", "load_skill", "remember_need", "calculate_dates",
         "quote", "plan_itinerary", "select_material", "schedule_followup", "handoff", "wait", "list_routes", "read_route", "update_trip"}


class Mode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    language: str = "zh-TW"
    goal: str
    proactive_contact: bool = False


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_rounds: int = Field(5, ge=1, le=8)
    timeout_seconds: int = Field(90, ge=10, le=180)
    max_output_tokens: int = Field(1800, ge=100, le=4096)
    daily_followups: int = Field(1, ge=0, le=1)
    timezone: str = "Asia/Taipei"
    quiet_start: int = Field(1, ge=0, le=23)
    quiet_end: int = Field(7, ge=0, le=23)


class Release(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    identity: str
    modes: dict[str, Mode]
    destinations: list[str]
    knowledge_ids: list[str] = []
    route_ids: list[str] = []
    skills: dict[str, str] = {}
    skill_requirements: dict[str, list[str]] = {}
    tools: list[str] = Field(default_factory=lambda: sorted(TOOLS))
    policy: Policy = Field(default_factory=Policy)
    provider: str = "unconfigured"

    @model_validator(mode="after")
    def validate_tools(self):
        if set(self.tools) - TOOLS:
            raise ValueError("Unknown tool capability")
        if set(self.skill_requirements) - set(self.skills) or any(set(v)-TOOLS for v in self.skill_requirements.values()):
            raise ValueError('Invalid skill capability requirements')
        if not self.modes:
            raise ValueError("At least one mode required")
        from zoneinfo import ZoneInfo
        ZoneInfo(self.policy.timezone)
        return self


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def compile_release(config, knowledge, routes=None, *, trial=False):
    release = Release.model_validate(config).model_dump()
    release['skills'] = {k:v for k,v in release['skills'].items() if set(release['skill_requirements'].get(k,[])) <= set(release['tools'])}
    release['skill_requirements'] = {k:v for k,v in release['skill_requirements'].items() if k in release['skills']}
    if set(release["knowledge_ids"]) != {k["id"] for k in knowledge}:
        raise ValueError("Knowledge references missing")
    for k in knowledge:
        if k["data"].get("status") != "approved" or not k["data"].get("source"):
            raise ValueError("Knowledge must be approved and sourced")
        if not set(k['data'].get('destinations',[])) <= set(release['destinations']):
            raise ValueError('Knowledge scope exceeds configured destinations')
        from datetime import date
        until = k["data"].get("valid_until")
        start = k["data"].get("valid_from")
        if until and date.fromisoformat(until) < date.today():
            raise ValueError("Expired knowledge cannot enter a new release")
        if start and until and date.fromisoformat(start) > date.fromisoformat(until):
            raise ValueError("Invalid validity interval")
    from beta.domain import Route
    routes=routes or []
    if set(release['route_ids'])!={r['id'] for r in routes}:
        raise ValueError('Route references missing')
    for r in routes:
        route=Route.model_validate(r['data'])
        if not set(route.destinations)<=set(release['destinations']):
            raise ValueError('Route exceeds release destinations')
        if route.status!='reviewed' and not trial:
            raise ValueError('Imported routes need review or an explicitly trial-only release')
    # Copy values: later edits cannot silently change an already compiled release.
    body = json.loads(json.dumps({"config": release, "knowledge": knowledge, "routes":routes}, ensure_ascii=False))
    if trial:body['trial_only']=True
    return {**body, "digest": digest(body)}


def seed_config():
    return Release(name="Beta · 北京上海候选", identity="旅游咨询顾问。理解客户，基于可核实资料提供参考建议。",
        destinations=["北京", "上海"], modes={
            "zh_sales": Mode(name="中文咨询", goal="回答当前问题，适时说明进一步沟通的价值。", proactive_contact=True),
            "en_consultative": Mode(name="English consultation", language="en", goal="Help the guest develop a feasible plan here. Only change contact channel when the guest asks.")},
        skill_requirements={'planning':['plan_itinerary','read_knowledge']},
        skills={"consultation": "先解决当前问题。结合已知需求选择下一步；未定不是未知，不反复追问。客户考虑不等于拒绝。",
                "planning": "参考行程必须注明交通和抵离占时，遵守预算与节奏。缺少交通或承接依据时列待核实项，不承诺预订。"}).model_dump()
