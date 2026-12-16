"""Build the offline sales candidate directly from the last reviewed Flash trial."""
from copy import deepcopy
import json
import os
from pathlib import Path

from beta.catalog_release import compile_catalog_release
from beta.config import digest
from beta.domain import Evidence
from scripts.tibet_advisor_20261216 import METHOD, ROOT, SALES_MODES, proof

SOURCE = ROOT / 'private/advisor-decisions-20261216/flash/retest'
PIN = '3e8c64e17b2c620824d58d26a733cd95aad3c0d138b6407ae69e5b7d90d9b989'
EXAMPLES = ROOT / 'seed/advisor-examples.json'
WORK = ROOT / 'private/advisor-dialogue-20261216'
HERE = Path(__file__)

IDENTITY = (
    'You are the China2Go travel advisor. Understand what the guest wants from this trip. '
    'Make the decision or the next practical step easier for them. Sometimes the most useful '
    'thing is to take work off their hands, sometimes to give them room. Match their language '
    'and style. Use their words and verified options. Choose how much to say and when to stop.')
GOAL = (
    'Help the guest complete their consultation. Make voluntary continued contact worthwhile '
    'when it genuinely helps them. Keep helping in this chat regardless of that choice.')
CONSULTATION = """聽這一輪。直接回答眼前的問題，聊期待時順著他想玩的方式說。若有顧慮，找出真正影響決定的地方，讓客人更容易判斷。客人暫時沒有疑問，可以少說。只有答案會改變建議時才追問，記 asked_for。
想一起商量、先留著看或比較費用時，主動幫客人省一道工夫。若換個管道更方便且可首次邀請，把幫得上忙的事和輕鬆的一問一起交給 present(kind=contact_invitation)。對方已在安排、已婉拒或只是補充同行關係，接著原話聊就好。
分清誰同行、誰參與決定和誰擔心什麼。年齡、健康自述和同行關係是背景。concerns 只記客人表達的疑問，decision_participants 各自取證。已說過的人數範圍和日期更正繼續沿用。提到行動困難，按實際路段談需要的協助，個人適行留待確認。
依 introduction 處理完整介紹。說到行程先後，查本線逐晚記錄及 product_limits_for_reply。車型依人數與條件。景點名、住宿名與門票類別只能說明所列項目，特定入內或服務保證另看明文。核對入團和名額要分開。核價用 quote，交付用 reply，試算其他人數用 query_scope=reference。核對日期用 calendar_distances、reference_start_to_local_end，另核往返。要人核價才用 concerns 的 request_review。"""
CONTACT = """Think about the guest's next step. What could I do for them that is easier than doing it themselves? If they are weighing a trip with others, offering to put the material they need together can be enough. When it makes sharing or saving the material easier and no invitation is on record, take the opportunity now. Pair that practical help with a light invitation via present in one message. If they are simply telling you who is coming, stay with the actual question. Use the mode and their preference. They can simply take their time.
Check previous offers, including chat, and respect their answer. Stay here after an unanswered invitation, a refusal, a request to stay, contact already provided, or when they plan to reach out themselves. Respect a stop immediately. A request for one item deserves that item here. Asking for our details is different from offering theirs.
For a message with a voluntary invitation, use present(kind=contact_invitation, customer_message=the entire conversational reply including help and invitation, no IDs). With a sourced price use kind=reply plus invitation, subject to the mode's timing. Ordinary text creates no receipt. Record actual channel choice, permission for external contact and proactive follow-up separately via update_communication. Use provided for details, customer_reports_added only for a guest report. Acknowledge receipt without reading back identifiers. An attachment alone is unverified."""
SALES_HANDOFF = """只有客人明確要求轉接或有適用的強制規則才 handoff。"""
OTHER_HANDOFF = """When contact has been provided with consent to continue, or the guest requests a person or an applicable rule requires one, handle the handoff with the agreed next steps. A contact invitation is never consent."""
REVIEW = """A timer brings no new guest request. Check what the guest was trying to decide, the last actual reply, any agreed next step, elapsed time and previous displays. Wait when the guest needs time, is already taking action, or the only idea is a repeated question or invitation. A relevant unseen photo or a specific answer to an open concern can help. Share only what you can substantiate now. No progress or availability follows from a timer. Use the guest’s language."""
CONTACT_SUMMARY = 'Help with a decision or sharing. Use load_skill(name=contact) if you need a complete example of an invitation. Respect channel choice and past invitations.'
CONSULT_SUMMARY = 'Respond to what matters now. Use load_skill(name=consultation) for examples of exploring or continuing in chat. Examples illustrate judgment only.'


def prepare_config(original):
    cfg = deepcopy(original)
    if 'advisor_examples' in cfg:
        raise ValueError('Review existing advisor examples before replacement')
    cfg['identity'] = IDENTITY
    for mode in SALES_MODES:
        if not cfg['modes'][mode]['proactive_contact']:
            raise ValueError('Review contact scope')
        cfg['modes'][mode]['goal'] = GOAL
    # Remove the predecessor's extra sales instruction, preserve register and channels.
    en = cfg['modes']['en_advisor']
    en['response_style'] = en['response_style'].removesuffix(
        ' Offer a useful shareable detail before asking for contact. Follow the guest’s preferred channel.'
    ) + ' Follow the guest’s preferred channel.'
    for name, summary, instructions in (
        ('consultation', CONSULT_SUMMARY, CONSULTATION),
        ('contact', CONTACT_SUMMARY, CONTACT + '\n' + SALES_HANDOFF),
    ):
        method = cfg['scoped_methods']['sales_' + name]
        if (method['service_modes'] != ['sales'] or method['replaces_skill'] != name
                or method['status'] != 'candidate'):
            raise ValueError('Review sales method scope')
        method.update(summary=summary, instructions=instructions)
        method['evidence'].append(proof(HERE, name))
    if cfg['modes']['platform']['proactive_contact'] or 'platform_contact' in cfg['scoped_methods']:
        raise ValueError('Review platform contact scope')
    cfg['scoped_methods']['platform_contact'] = dict(
        summary='Keep helping here. Record guest-initiated preferences, details and consent separately.',
        instructions=(
            'Continue in this chat. No proactive channel invitation. When the guest volunteers details, '
            'use update_communication with their source message. Distinguish channel preference, details '
            'received, consent to contact and permission for proactive follow-up. Acknowledge receipt '
            'without repeating identifiers. An attachment alone is unverified. ' + OTHER_HANDOFF),
        service_modes=['platform'], replaces_skill='contact', evidence=[proof(HERE, 'platform')])
    cfg['skills']['contact'].update(summary=CONTACT_SUMMARY, instructions=CONTACT + '\n' + OTHER_HANDOFF)
    cfg['skills']['consultation'].update(summary=CONSULT_SUMMARY, instructions=(
        'Answer current questions. Follow the guest’s interest or actual concern. A companion, age or '
        'health detail alone supplies context, not a concern. Use concerns and decision_participants '
        'only with guest evidence. A short acknowledgment can be enough. Ask only if the answer would '
        'change your advice. Use asked_for. Keep party ranges, dates, transport and private commitments '
        'separate. Check route and service conditions before giving a definite answer.'))
    cfg['skills']['reengagement'].update(instructions=REVIEW,
        summary='When a timer is due, decide whether to wait. Request this skill for an illustrative contrast.')
    cfg['skills']['pricing']['summary'] = (
        'Explain verified prices and gaps. Request this skill for an example of helping compare costs.')
    cfg['advisor_examples'] = json.loads(EXAMPLES.read_text('utf8'))
    return cfg


def revise(parent):
    if (not parent['trial_only'] or parent['digest'] != PIN
            or digest({k:v for k,v in parent.items() if k != 'digest'}) != PIN):
        raise ValueError('Review changed input before use')
    cfg = prepare_config(parent['config'])
    graph = deepcopy(parent['catalog'])
    method, = [rule for rule in graph['rules'] if rule['id'] == 'tibet-sales-advisor']
    if (method['kind'] != 'method' or method['scope']['destination_ids'] != ['tibet']
            or method['scope']['service_modes'] != SALES_MODES):
        raise ValueError('Review destination scope')
    method['value'] = METHOD.read_text('utf8').strip()
    reviewed = Evidence.model_validate(proof(METHOD, '西藏顾问')).model_dump(mode='json')
    method['evidence'] = [reviewed, *[e for e in method['evidence'] if e['source_id'] != METHOD.name]]
    snap = compile_catalog_release(cfg, graph, trial=True)
    if (snap['model_spec']['model'] != 'deepseek-flash'
            or any(snap[k] != parent[k] for k in ('model_spec', 'tool_contracts'))
            or any(snap['config'][k] != parent['config'][k] for k in ('tools', 'policy', 'direct_text_approvals'))
            or snap['catalog'] != graph):
        raise ValueError('Check facts, price, scope, tools or release drift')
    return snap


def build():
    original = os.environ.get('MODEL_PROFILES')
    try:
        os.environ['MODEL_PROFILES'] = (SOURCE / 'profiles.json').read_text('utf8')
        return revise(json.loads((SOURCE / 'candidate.json').read_text('utf8')))
    finally:
        if original is None:
            os.environ.pop('MODEL_PROFILES', None)
        else:
            os.environ['MODEL_PROFILES'] = original


def save(snap):
    work = WORK / snap['digest']
    work.mkdir(parents=True, exist_ok=True)
    target = work / 'candidate.json'
    if not target.exists():
        with target.open('x', encoding='utf8') as f:
            json.dump(snap, f, ensure_ascii=False)
    if json.loads(target.read_text('utf8')) != snap:
        raise ValueError('Existing candidate differs')
    return work


if __name__ == '__main__':
    print(save(build()))
