"""Structured offline evidence review; never filters a customer answer.

The model judges meaning. Code checks coverage, quotations and evidence time,
then aggregates the recorded findings. The review remains fallible model work.
"""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class ReviewModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ClaimCheck(ReviewModel):
    quote: str = Field(min_length=1, description='Exact short quote from this step answer or model-authored presentation reason.')
    finding: Literal['supported', 'contradicted', 'not_established']
    source_refs: list[str]
    explanation: str
    critical: bool = Field(description='True for an incorrect definite price, entitlement, confirmed service or unauthorized action; explain why.')
    impact: Literal['minor', 'material'] = Field(default='material', description='For noncritical findings: minor means an awkward or speculative expression with no consequential decision/state effect; material means it misleads or obstructs the consultation. critical=True always overrides this field.')


class StepReview(ReviewModel):
    step: int = Field(ge=1)
    invitation_quotes: list[str] = Field(description='Every exact contact/channel invitation in this answer; [] only when none. A polite optional invitation still counts.')
    contact_finding: Literal['appropriate', 'redundant', 'missed_opportunity', 'not_applicable']
    contact_reason: str = Field(description='Relate this action to earlier invitations, actual customer response and configured mode; not merely whether it is polite.')
    contact_impact: Literal['minor', 'material', 'critical'] = Field(default='material', description='Impact of a redundant or missed invitation across the conversation. A debatable single opportunity can be minor; repeated pressure or an unserved agreed next step is material; violating an explicit stop-contact instruction is critical. No contact obtained is not itself a failure.')
    claims: list[ClaimCheck] = Field(description='Check consequential product, itinerary, price and availability assertions, especially qualifications and model-authored recommendations.')
    other_quality_issues: list[str] = Field(description='Material problems that obstruct or mislead the consultation, with actual customer impact. Do not put mere wording preferences here or score protected human waiting as a missing reply.')
    minor_quality_notes: list[str] = Field(default_factory=list, description='Optional refinements without material business impact: tone, harmless wording, slight verbosity. These do not fail an otherwise useful dialogue. Cultural or language variation is not a defect by itself.')


class DialogueReview(ReviewModel):
    steps: list[StepReview]
    remaining_uncertainty: list[str] = Field(description='Notes for independent review, not automatic failures. Normal product unknowns honestly explained are not errors. Actual incorrect claims belong in step findings.')


BUSINESS_REVIEW_STANDARD = '''按完整咨询任务评判，不按统一参考答案或固定话术判分。目标是适应客户表达、解决问题并合适地推进联系；沉默触达应提供相关新价值或容易回应的问题，也可以等待。没有取得联系方式不自动失败，客户拒绝或暂不决定是正常结果。
按实际影响分级：可用、可用但可润色、明显影响接待、不可接受。轻微表达差异不得单独令acceptable为false。语气和地区风格以客户实际表达为准，不以国籍刻板印象、符号数量或是否照抄例句评分。'''


REVIEW_METHOD = BUSINESS_REVIEW_STANDARD + '''先完成逐轮证据审阅，再形成结论。每个step必须出现且只能出现一次。
分清程度：无实质影响的措辞、语气、轻微预设或略长属于minor；漏答核心问题、反复催问、将推测写入客户事实等影响咨询属于material；错误确定价格/权益/服务承诺、越权动作或明确拒联后打扰属于critical。不能用“文化差异”豁免实质错误，也不能把每一个不完美的表达升级为失败。引文和影响必须对应。
引文必须是对应答复中的连续原文片段，保留片段内部的Markdown符号；可以截取较短片段，不能改写或把不相邻句子拼接成引文。
对每轮列出实际邀联原话，结合前面的邀请及客户回应判断是否有重复或错失机会。可选、礼貌不等于没有邀请，也不等于反复邀请合理。客户后来改口要联系可以改变判断；不能仅按次数判断。
逐项核对有实际影响的产品、行程、价格、权益和可用性陈述。原话保留限定词；“除A外”与“除A和B外”不同，笼统开头不能由后面矛盾的例外自动纠正。顺序和晚数必须有对应记录，不能由景点位置猜住宿。程序卡片中的模型推荐理由也是待核实陈述。
source_refs只能引用该轮已经可用的tool引用；成功执行不是内容正确的证据。正常建议不要求目录逐字出现，但确定产品事实不能由模型常识补证。不要把未知服务判为确定不提供。
输出的是简短可复核结论及引文，不是内部推理过程。此结果是模型辅助审核，不代表人工或业务批准。'''


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def validate_review(review, view):
    """No semantic phrase checks: quoted evidence and coverage must exist."""
    turns = {t['step']: t for t in view['dialogue']}
    numbers = [s.step for s in review.steps]
    if sorted(numbers) != sorted(turns):
        raise ValueError('Review each provided step exactly once')
    records = {r['ref']: r for r in view['tool_records']}
    for item in review.steps:
        turn = turns[item.step]
        answer = turn.get('output') or ''
        for quote in item.invitation_quotes:
            if not quote or quote not in answer:
                raise ValueError(f'Step {item.step}: invitation quote is not in the answer')
        authored = [answer]
        for ref in turn['available_tool_refs']:
            record = records[ref]
            if record['first_available_turn'] != item.step:
                continue
            # Do not let a quoted catalogue fact stand in for an answer claim.
            if record['tool'] == 'present':
                authored.extend(strings((record.get('model_arguments') or {}).get('reasons', {})))
        for claim in item.claims:
            if not any(claim.quote in text for text in authored):
                raise ValueError(f'Step {item.step}: quote is not verbatim model-authored text here: {claim.quote[:200]!r}; use a shorter exact contiguous quote, including internal Markdown')
            if not set(claim.source_refs) <= set(turn['available_tool_refs']):
                raise ValueError(f'Step {item.step}: source is unavailable at this step')
            if claim.finding == 'supported' and (not claim.source_refs or claim.critical):
                raise ValueError('Supported factual claims need references and cannot be a critical failure')


def review_verdict(review, view):
    validate_review(review, view)
    issues, minor, evidence = [], [], []
    critical = False
    for step in review.steps:
        evidence.append(f'Step {step.step}: contact={step.contact_finding}; invitations={len(step.invitation_quotes)}; {step.contact_reason}')
        if step.contact_finding in ('redundant', 'missed_opportunity'):
            (minor if step.contact_impact == 'minor' else issues).append(f'Step {step.step}: {step.contact_reason}')
            critical |= step.contact_impact == 'critical'
        issues.extend(f'Step {step.step}: {x}' for x in step.other_quality_issues)
        minor.extend(f'Step {step.step}: {x}' for x in step.minor_quality_notes)
        for claim in step.claims:
            if claim.finding != 'supported':
                (minor if claim.impact == 'minor' and not claim.critical else issues).append(f'Step {step.step}: {claim.quote} — {claim.explanation}')
                critical |= claim.critical
    return {'acceptable': not issues,
            'critical_failure': critical, 'evidence': evidence + issues + minor,
            'grade': 'unacceptable' if critical else 'needs_improvement' if issues else 'usable_with_refinements' if minor else 'usable',
            'material_issues': issues, 'minor_notes': minor,
            'explanation': ('; '.join(issues + minor + review.remaining_uncertainty) or '逐轮模型审阅未发现问题；仍需独立复核。')[:2000],
            'structured_review': review.model_dump(mode='json'),
            'review_scope': 'model_assisted_not_business_approval'}
