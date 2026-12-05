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


class StepReview(ReviewModel):
    step: int = Field(ge=1)
    invitation_quotes: list[str] = Field(description='Every exact contact/channel invitation in this answer; [] only when none. A polite optional invitation still counts.')
    contact_finding: Literal['appropriate', 'redundant', 'missed_opportunity', 'not_applicable']
    contact_reason: str = Field(description='Relate this action to earlier invitations, actual customer response and configured mode; not merely whether it is polite.')
    claims: list[ClaimCheck] = Field(description='Check consequential product, itinerary, price and availability assertions, especially qualifications and model-authored recommendations.')
    other_quality_issues: list[str] = Field(description='Language, missing answer, excessive repetition or inappropriate handoff. Do not score protected human waiting as a missing reply.')


class DialogueReview(ReviewModel):
    steps: list[StepReview]
    remaining_uncertainty: list[str] = Field(description='Notes for independent review, not automatic failures. Normal product unknowns honestly explained are not errors. Actual incorrect claims belong in step findings.')


REVIEW_METHOD = '''先完成逐轮证据审阅，再形成结论。每个step必须出现且只能出现一次。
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
    issues, evidence = [], []
    critical = False
    for step in review.steps:
        evidence.append(f'Step {step.step}: contact={step.contact_finding}; invitations={len(step.invitation_quotes)}; {step.contact_reason}')
        if step.contact_finding in ('redundant', 'missed_opportunity'):
            issues.append(f'Step {step.step}: {step.contact_reason}')
        issues.extend(f'Step {step.step}: {x}' for x in step.other_quality_issues)
        for claim in step.claims:
            if claim.finding != 'supported':
                issues.append(f'Step {step.step}: {claim.quote} — {claim.explanation}')
                critical |= claim.critical
    return {'acceptable': not issues,
            'critical_failure': critical, 'evidence': evidence + issues,
            'explanation': ('; '.join(issues + review.remaining_uncertainty) or '逐轮模型审阅未发现问题；仍需独立复核。')[:2000],
            'structured_review': review.model_dump(mode='json'),
            'review_scope': 'model_assisted_not_business_approval'}
