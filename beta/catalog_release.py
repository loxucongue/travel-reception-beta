"""Compile one immutable catalogue/method/policy version for the upgraded runtime."""
import json
from pydantic import BaseModel, ConfigDict, Field, model_validator
from beta.catalog import Catalog, compile_rules
from beta.catalog_actions import CONTRACTS, schemas
from beta.config import Mode, Policy, digest
from beta.providers import public_profile
from beta.domain import Evidence
from typing import Literal


class ScopedMethod(BaseModel):
    model_config = ConfigDict(extra='forbid')
    summary: str
    instructions: str
    entity_ids: list[str] = Field(min_length=1)
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['candidate', 'approved', 'retired'] = 'candidate'


class SkillDefinition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    summary: str = Field(min_length=1, max_length=600)
    instructions: str = Field(min_length=1)


class ReceptionConfiguration(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name: str
    identity: str
    catalog_id: str
    modes: dict[str,Mode]
    skills: dict[str,SkillDefinition] = Field(default_factory=dict)
    scoped_methods: dict[str,ScopedMethod] = Field(default_factory=dict)
    skill_requirements: dict[str,list[str]] = Field(default_factory=dict)
    tools: list[str] = Field(default_factory=lambda:sorted(CONTRACTS))
    policy: Policy = Field(default_factory=Policy)
    provider: str='unconfigured'

    @model_validator(mode='after')
    def capabilities(self):
        if not self.modes: raise ValueError('At least one service mode required')
        if len(self.tools)!=len(set(self.tools)) or set(self.tools)-CONTRACTS.keys(): raise ValueError('Invalid tools')
        if set(self.skill_requirements)-self.skills.keys(): raise ValueError('Requirements reference absent skill')
        if any(set(v)-CONTRACTS.keys() for v in self.skill_requirements.values()): raise ValueError('Unknown skill capability')
        return self


def compile_catalog_release(configuration, catalog, *, trial=False):
    cfg=ReceptionConfiguration.model_validate(configuration).model_dump(mode='json')
    graph=Catalog.model_validate(catalog)
    entity_ids = {e.id for e in graph.entities}
    for rule in graph.rules:
        if rule.kind=='permission' and (rule.key not in {'tool:'+name for name in CONTRACTS} or type(rule.value) is not bool):
            raise ValueError('Permission rules must name an existing tool and use a boolean')
        if set(rule.scope.service_modes)-cfg['modes'].keys():
            raise ValueError('Rule references unknown service mode')
        if set(rule.scope.product_ids)-entity_ids:
            raise ValueError('Rule references unknown product')
        if set(rule.scope.destination_ids)-{e.id for e in graph.entities if e.kind=='destination'}:
            raise ValueError('Rule references unknown destination')
        if set(rule.scope.supplier_ids)-{e.supplier_id for e in graph.entities if e.supplier_id}:
            raise ValueError('Rule references unknown supplier')
        if rule.kind=='permission' and (rule.scope.product_ids or rule.scope.destination_ids or rule.scope.supplier_ids):
            if rule.key.removeprefix('tool:') not in {'read_catalog','compare_options','quote','present','revise_plan','check_plan','load_skill'}:
                raise ValueError('This tool has no product scope; use a global or service-mode permission')
    for name, method in cfg['scoped_methods'].items():
        if name in cfg['skills'] or not set(method['entity_ids']) <= entity_ids:
            raise ValueError('Method name conflict or unknown entity scope')
        if not trial and method['status'] == 'candidate':
            raise ValueError('Unreviewed method cannot be published')
    if 'load_skill' not in cfg['tools']:
        cfg['scoped_methods'] = {}
        cfg['skills'] = {}
    cfg['skills']={k:v for k,v in cfg['skills'].items() if set(cfg['skill_requirements'].get(k,[]))<=set(cfg['tools'])}
    cfg['skill_requirements']={k:v for k,v in cfg['skill_requirements'].items() if k in cfg['skills']}
    if not trial:
        reviewable = [*graph.entities, *graph.prices, *graph.financial_terms, *graph.materials, *graph.rules,
                      *(f for e in graph.entities for f in e.facts),
                      *(f for p in graph.prices for f in p.conditions)]
        pending = [item.id for item in reviewable if item.status in ('imported', 'conflict')]
        pending.extend(p.id + ':eligibility' for p in graph.prices
                       if p.eligibility and p.eligibility.status != 'approved')
        pending.extend(p.id + ':calculation' for p in graph.prices
                       if p.calculation and p.calculation.status != 'approved')
        pending.extend(m.id + ':usage' for m in graph.materials if m.status=='approved' and
                       (m.location.state!='known' or m.usage_permission.state!='known' or m.usage_permission.value is not True))
        if pending:
            raise ValueError('Unreviewed catalogue cannot enter a published release: ' + ', '.join(pending))
    body={'schema_version':2,'config':cfg,'catalog':graph.model_dump(mode='json'),
          'tool_contracts':schemas(cfg['tools']),
          'rules':compile_rules(graph.rules),'model_spec':public_profile(cfg['provider']),'trial_only':trial}
    body=json.loads(json.dumps(body,ensure_ascii=False))
    return {**body,'digest':digest(body)}


def release_tool_contracts(snapshot):
    """Never silently run a release against a different public tool contract."""
    frozen = snapshot.get('tool_contracts')
    if frozen is None or frozen != schemas(snapshot['config']['tools']):
        raise ValueError('Tool contracts changed or were not captured; compile and evaluate a new release')
    # Adapters must not mutate the stored release while normalizing schemas.
    return json.loads(json.dumps(frozen))


def default_configuration(catalog_id):
    summaries = {
        'discovery': 'For vague interests or uncertain choices: discover grounded options, explain why they fit and what remains unknown, without a questionnaire.',
        'comparison': 'For comparing options: verify shared features and meaningful differences for the specific products and the guest priorities.',
        'planning': 'For creating or changing a reference trip: preserve constraints, inspect modules and identify unverified connections.',
        'consultation': 'For addressing questions, hesitation or next steps: use known needs and respect communication preferences and service mode.'}

    cfg = ReceptionConfiguration(name='旅游接待2.0 · 演练',catalog_id=catalog_id,
        identity='你是一位旅游顾问。帮客人发现值得去的方向，理解取舍并形成有依据的参考方案。',
        modes={
            'sales':Mode(name='销售咨询',goal='先提供有用的建议，合适时说明进一步沟通的具体价值。',proactive_contact=True),
            'platform':Mode(name='原平台咨询',goal='Help the guest explore and plan here; no unsolicited channel migration.')},
        skills={name: {'summary': summaries[name], 'instructions': body} for name, body in {
            'discovery':'结合已知兴趣发现少量有依据的方向，给具体亮点与取舍，不必先收齐问卷。明确限制用于筛选，推测偏好只用于排序。查询得到的是候选，不是客户已经选定的产品；用候选说明可能性时保留产品名称与适用条件。多个候选共有的条件才适合概括，差异会影响回答时可以比较或自然确认。没有结果可换查询或解释资料缺口。',
            'comparison':'围绕客户关心的差异比较，先核对共同内容及实际不同之处。行程可用itinerary维度查询逐日安排和活动差异；同一景点换了一天不等于新增景点。原文活动标签并非完整景点清单，未出现不等于明确不包含。依据只支持哪些取舍就解释哪些，缺少住宿或交通依据时保留未知。简短说明最相关差异；推荐是参考，不代表客人已经选择。',
            'planning':'先理解总时间和重点，再读取可用模块；可局部修改参考方案。衔接、可组合性和库存未核实时明确列出，不能用常识补成事实。',
            'consultation':'接住客户眼前问题，沿用已知信息。考虑不等于拒绝；可说明下一步具体帮助，是否邀请遵守服务模式和交流记录。拒绝换平台后继续在原平台帮助。'}.items()},
        skill_requirements={'discovery':['search_catalog'],'comparison':['compare_options'],
                            'planning':['revise_plan','check_plan','read_catalog']}).model_dump(mode='json')
    return cfg
