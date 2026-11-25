import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


TOOLS = {"search_knowledge", "read_knowledge", "load_skill", "remember_need", "calculate_dates",
         "quote", "quote_route", "plan_itinerary", "plan_routes", "select_material", "schedule_followup", "handoff", "wait", "list_routes", "read_route", "search_route", "update_trip"}


class Mode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    language: str = "zh-TW"
    goal: str
    proactive_contact: bool = False
    response_style: str = '你在即时聊天中接待客人。先直接回答他眼前的问题，通常两三小段就够；客人主动要详细介绍、比较表或完整行程时再展开。资料目录供查阅，不需要逐项复述。是否追问由这轮实际需要决定，不把聊天变成连续问卷。'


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


def compile_release(config, knowledge, routes=None, *, materials=None, offers=None, scenarios=None, trial=False):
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
    from beta.domain import Route,Material,Offer,Scenario
    routes=json.loads(json.dumps(routes or [],ensure_ascii=False))
    # Corrections replace explicit facts only inside this immutable version.
    # Keep the original text as retired evidence instead of accumulating contradictions.
    route_map={r['data']['id']:r['data'] for r in routes}
    replaced=set()
    for item in knowledge:
        data=item['data']
        for rid,ids in data.get('replaces_facts',{}).items():
            if rid not in data.get('route_ids',[]) or rid not in route_map or not ids:
                raise ValueError('Fact replacement scope invalid')
            facts={f['id']:f for f in route_map[rid]['facts']}
            for fid in ids:
                if fid not in facts or (rid,fid) in replaced:
                    raise ValueError('Missing or conflicting fact replacement')
                replaced.add((rid,fid))
                facts[fid]['status']='retired'
    scenario_map={s['data']['id']:Scenario.model_validate(s['data']).model_dump(mode='json') for s in (scenarios or [])}
    if len(scenario_map)!=len(scenarios or []):raise ValueError('Duplicate scenario ID')
    for item in routes:
        route=item['data'];ids=route.get('scenario_ids',[])
        if ids and scenarios is not None:
            if any(id not in scenario_map for id in ids):raise ValueError('Scenario references missing')
            if any(route['id'] not in scenario_map[id]['route_ids'] for id in ids):raise ValueError('Scenario scope mismatch')
            route['scenarios']=[scenario_map[id] for id in ids]
        elif ids and not trial:raise ValueError('Load referenced scenario versions before compiling')
    materials=materials or [];offers=offers or []
    if set(release['route_ids'])!={r['id'] for r in routes}:
        raise ValueError('Route references missing')
    for r in routes:
        route=Route.model_validate(r['data'])
        if not set(route.destinations)<=set(release['destinations']):
            raise ValueError('Route exceeds release destinations')
        if route.status!='reviewed' and not trial:
            raise ValueError('Imported routes need review or an explicitly trial-only release')
        if not trial and any(f.status not in ('retired','conflict') and f.separation_status!='reviewed' for f in route.facts):
            raise ValueError('Product evidence must be separated from archived scripts and reviewed')
    canonical_routes={r['data']['id'] for r in routes}
    if any(not set(k['data'].get('route_ids',[]))<=canonical_routes for k in knowledge):
        raise ValueError('Knowledge route scope exceeds this release')
    if len(canonical_routes)!=len(routes):raise ValueError('Duplicate canonical route ID')
    material_map={m['data']['id']:Material.model_validate(m['data']) for m in materials}
    offer_map={o['data']['id']:Offer.model_validate(o['data']) for o in offers}
    if len(material_map)!=len(materials) or len(offer_map)!=len(offers):raise ValueError('Duplicate child ID')
    required_materials={m for r in routes for m in r['data']['material_ids']}
    required_offers={o for r in routes for o in r['data']['offer_ids']}
    # Old standalone route trials may inspect text before files are copied, but
    # production-like compilation and any supplied manifest must be complete.
    if (not trial or materials) and required_materials!=set(material_map):raise ValueError('Material references missing or unbound')
    if (not trial or offers) and required_offers!=set(offer_map):raise ValueError('Offer references missing or unbound')
    for r in routes:
        rid=r['data']['id']
        if any(rid not in material_map[k].route_ids for k in r['data']['material_ids'] if k in material_map):
            raise ValueError('Material route scope mismatch')
        if any(offer_map[k].route_id!=rid for k in r['data']['offer_ids'] if k in offer_map):
            raise ValueError('Offer route scope mismatch')
    if not trial and (any(not m.available for m in material_map.values()) or any(o.status!='approved' for o in offer_map.values())):
        raise ValueError('Files must be verified and prices approved')
    # Copy values: later edits cannot silently change an already compiled release.
    body = json.loads(json.dumps({"config": release, "knowledge": knowledge, "routes":routes,"materials":materials,"offers":offers}, ensure_ascii=False))
    from beta.providers import public_profile
    body['model_spec']=public_profile(release['provider'])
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
