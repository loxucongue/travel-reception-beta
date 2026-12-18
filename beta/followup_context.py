"""Scheduled review uses delivery evidence, never silence as a guest signal."""
from sqlalchemy import select

from beta.db import Job, Record


def displayed_media(db, session):
    """All committed slices in this release. IDs stay outside the model prompt."""
    receipts = select(Record.payload['items'], Record.payload['cards']).where(
        Record.owner == session.id, Record.kind == 'presentation',
        Record.payload['release_id'].as_string() == session.payload['release_id'],
        Record.payload['kind'].as_string().in_(
            ('introduction', 'itinerary', 'comparison', 'recommendation')))
    seen = set()
    for items, cards in db.execute(receipts):
        seen.update(item['material_id'] for item in items or () if item.get('material_id'))
        seen.update(mid for card in cards or () for mid in card.get('material_ids', ()))
    return seen


def review_exchange(db, session, history, questions, *, job=None):
    """Link needs to actual messages without duplicating guest or advisor wording."""
    # Match the 1-based visible history in catalog_runtime. A presentation alone
    # has no text position and is covered by the independent display receipts.
    visible = list(enumerate(history[-40:], 1))
    guest = {m.id: i for i, m in visible if m.payload.get('role') == 'user'}
    replies = {m.id: i for i, m in visible if m.payload.get('role') == 'assistant'}
    last_guest = max(guest.values(), default=None)
    result = {'latest_guest': last_guest, 'latest_reply': max(replies.values(), default=None)}
    advisors = [i for i, m in visible if m.id in replies and m.payload.get('actor') == 'advisor'
                and last_guest and i > last_guest]
    if advisors:
        result['advisor_since_guest'] = advisors[-2:]
    jobs = {m.payload['job_id']: (i, m.id) for i, m in visible
            if m.id in replies and m.payload.get('job_id')}
    if jobs:
        # A plan or wait is not outreach. Link the completed result to the
        # actual visible reply even when earlier turns share the same revision.
        actual = select(Job.id, Job.result['message_id'].as_string()).where(
            Job.owner == session.id, Job.kind == 'followup', Job.status == 'completed',
            Job.id.in_(jobs))
        timed = sorted(jobs[jid][0] for jid, mid in db.execute(actual) if jobs[jid][1] == mid)
        if timed:
            result['previous_timed_replies'] = timed[-3:]
    links = [{'guest': guest[q['source_id']], 'reply': replies[q['answer_id']]}
             for q in questions if q.get('session_id') == session.id
             and q.get('source_id') in guest and q.get('answer_id') in replies
             and q.get('status') in ('answered', 'partial')
             and replies[q['answer_id']] > guest[q['source_id']]]
    if links:
        result['recorded_answer_links'] = links[:3]
    if job and job.payload.get('opportunity'):
        data = job.payload['opportunity']
        review = {'stage': data['stage'], 'product_id': data['product_id']}
        if job.payload['purpose'] == 'contact_invitation':
            if data['quote_id']:
                review['previously_displayed'] = 'A priced rehearsal card, possibly conditional. No current fare or booking is established.'
            else:
                review['consultation_positions'] = sorted(guest[i] for i in data['question_sources'] if i in guest)
            review['decision'] = (
                'Would one concrete service make it easier for this guest to take their next step now? '
                'Consider one natural invitation only if that helps. No request, new consent or urgency '
                'is implied. Wait if there is no reason beyond collecting a contact.')
        elif data['stage'] == 'topic':
            from beta.followup_opportunities import remaining_topics
            snapshot = db.get(Record, session.payload['release_id']).payload
            review['options'] = remaining_topics(db, session, snapshot, data['product_id'])[:3]
            review['decision'] = (
                'These are methods, not product claims. Choose at most one useful new angle or wait. '
                'Use previously_shown_fact_ids only as background. A different photo by itself '
                'may not add value. Check prior text as well. Verify details in read_catalog before '
                'making a claim. If a relevant picture helps, present a recommendation with its '
                'material_ids and explain why it matters. Stay on the current platform without '
                'asking for contact. If they are still considering an invitation and nothing '
                'new is important to them, wait.')
        result['opportunity'] = review
    return result


REVIEW_INSTRUCTION = (
    'Timer only, no new guest speech or consent. Compare the guest’s own words with replies '
    'and displays already given (1-based history positions; a reply does not prove resolution). '
    'If the latest invitation is still unanswered, let them consider it unless you have a new, time-sensitive reason. '
    'A different image of a subject just explained does not itself give a new reason. '
    'What one new detail would help their decision now? A route difference can clarify a trade-off '
    'without deciding personal suitability. A fresh image needs a relevant reason; explain it '
    'naturally, not via internal labels. If the guest needs space or only repetition, speculation '
    'or a contact request remains, choose wait.'
)
