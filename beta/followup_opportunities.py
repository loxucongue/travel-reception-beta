"""Finite, receipt-based reviews. A due review gives no authority to send."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from beta.business_clock import business_now
from beta.catalog_service import CatalogService
from beta.communication import CommunicationState, followup_block_reason, invitation_block_reason, invitation_recorded
from beta.context import latest_discussion, latest_display
from beta.db import Job, Record
from beta.quote_presentation import owned_calculation, pricing_context
from beta.scoped_rules import permission_denied


def _permitted(snapshot, mode, pid, *tools):
    return all(t in snapshot['config']['tools'] and
               not permission_denied(snapshot, t, [pid] if pid else [], mode) for t in tools)


def _focus(db, session):
    """Ambiguous comparisons are not an implicit choice of a route."""
    shown = latest_discussion(db, session.id) or latest_display(db, session.id)
    if shown.get('release_id') != session.payload['release_id']:
        return None
    ids = shown.get('ids', [shown.get('product_id')])
    if len(ids) != 1 or not ids[0]:
        return None
    trip = db.get(Record, session.payload['trip_id'])
    choice = trip.payload.get('selected_route', {})
    if choice.get('state') == 'known' and choice.get('value') != ids[0]:
        return None
    return ids[0]


def _quote_receipt(db, session, snapshot, pid, *, displayed_at=None):
    """Latest owned display, for review only. Never grants authority to reuse a fare."""
    revision = session.revision if displayed_at is None else displayed_at
    if not pid or not _permitted(snapshot, session.payload['mode'], pid, 'quote'):
        return None
    card = db.scalar(select(Record).where(
        Record.owner == session.id, Record.kind == 'presentation',
        Record.payload['kind'].as_string() == 'quote',
        Record.payload['release_id'].as_string() == session.payload['release_id'],
    ).order_by(Record.created_at.desc(), Record.id.desc()).limit(1))
    if (not card or card.payload.get('source_revision') != revision
            or card.payload.get('product_id') != pid or card.payload.get('status') != 'success'):
        return None
    source = owned_calculation(db, session, snapshot, card.payload.get('quote_source_id'))
    if not source:
        return None
    binding = source.payload['quote_binding']
    price = card.payload.get('quotation') or {}
    if (source.payload['arguments']['product_id'] == pid and binding['source_revision'] == revision
            and binding['pricing_context'] == pricing_context(db, session)
            and price == source.payload['result'] and price.get('quote_kind') != 'unpriced'
            and any(price.get(k) for k in ('offers', 'references', 'conditional_offers', 'conditional_references'))):
        return card.id


def _interrupted_quote(db, session, snapshot, pid, guest_id, response_id):
    """One new decision after a guest burst interrupted a short review.

    Only a real reply to that burst can qualify. A previous appointment is
    evidence, never an executable job or a transferable invitation grant.
    """
    if not pid or not response_id:
        return
    prior = db.scalar(select(Job).where(
        Job.kind == 'followup', Job.owner == session.id,
        Job.payload['revision'].as_integer() < session.revision,
    ).order_by(Job.created_at.desc(), Job.id.desc()).limit(1))
    if (not prior or prior.status != 'cancelled' or not prior.available_at
            or prior.result.get('reason') != 'customer_superseded'
            or prior.payload.get('purpose') != 'contact_invitation'
            or prior.payload.get('scheduling_source') != 'silence_policy'):
        return
    data = prior.payload.get('opportunity') or {}
    if (data.get('stage') != 'short' or data.get('interrupted_review_id') or not data.get('quote_id')
            or data.get('product_id') != pid or data.get('release_id') != session.payload['release_id']
            or data.get('mode') != session.payload['mode'] or data.get('digest') != snapshot['digest']
            or data.get('market') != session.payload.get('market', '')):
        return
    guest = db.get(Record, guest_id)
    if (not guest or guest.owner != session.id or guest.kind != 'message'
            or guest.payload.get('role') != 'user' or guest.payload.get('revision') != session.revision):
        return
    due = prior.available_at
    try:
        at = datetime.fromisoformat(guest.payload['occurred_at'])
        if at.tzinfo is None or at >= (due if due.tzinfo else due.replace(tzinfo=timezone.utc)):
            return
    except (KeyError, ValueError, TypeError):
        return
    latest = db.scalar(select(Record.id).where(
        Record.owner == session.id, Record.kind == 'message', Record.id != response_id,
        Record.payload['role'].as_string() == 'assistant',
    ).order_by(Record.created_at.desc(), Record.id.desc()).limit(1))
    if not latest or latest != prior.payload.get('response_id'):
        return
    trip = db.get(Record, session.payload['trip_id'])
    if any(q['session_id'] == session.id and q.get('product_id') in (pid, '')
           and q['status'] in ('open', 'partial') for q in trip.payload.get('pending_questions', ())):
        return
    if _quote_receipt(db, session, snapshot, pid, displayed_at=prior.payload['revision']) == data['quote_id']:
        return prior.id, data['quote_id']


def _question_sources(db, session, pid):
    """Count distinct sourced consultation events, not edits, bubbles or tool calls."""
    trip = db.get(Record, session.payload['trip_id'])
    queries = [q for q in trip.payload.get('pending_questions', ())
               if q['session_id'] == session.id and q['status'] not in ('withdrawn', 'corrected')
               and q.get('product_id') in (pid, '') and q['quote'].strip()]
    if not queries:
        return []
    sources = dict(db.execute(select(Record.id, Record.payload['content'].as_string()).where(
        Record.owner == session.id, Record.kind == 'message', Record.payload['role'].as_string() == 'user',
        Record.id.in_([q['source_id'] for q in queries]))).all())
    return sorted({q['source_id'] for q in queries if q['quote'] in (sources.get(q['source_id']) or '')})


def _shown_facts(db, session, pid):
    seen = set()
    rows = select(Record.payload).where(
        Record.kind.in_(('presentation', 'message')), Record.owner == session.id,
        Record.payload['release_id'].as_string() == session.payload['release_id'])
    for p in db.scalars(rows):
        if p.get('product_id') == pid:
            seen.update(i.get('fact_id') for i in p.get('items', ()))
        for card in p.get('cards', ()):
            if card['id'] == pid:
                for detail in card.get('details', {}).values():
                    seen.update(i.get('fact_id') for i in detail.get('items', ()) if isinstance(i, dict))
        receipt = p.get('source_receipt') or {}
        if receipt.get('product_id') == pid:
            for field in receipt.get('fields', {}).values():
                if isinstance(field, dict):
                    seen.add(field.get('fact_id'))
                    seen.update(field.get('fact_ids', ()))
    return seen


def remaining_topics(db, session, snapshot, pid):
    """Re-project at review time. Topic copy is advice, never a source of facts."""
    from beta.followup_context import displayed_media
    topics = snapshot['config'].get('followup_topics', {}).get(pid, ())
    mode = session.payload['mode']
    if not topics or not _permitted(snapshot, mode, pid, 'read_catalog', 'present'):
        return []
    entity = CatalogService(snapshot['catalog'], mode=mode).entities.get(pid)
    if not entity:
        return []
    facts = {f['id']: f['key'] for f in entity['facts']}
    media = set(entity['material_ids'])
    hashes = {m['id']: m['sha256'] for m in snapshot['catalog']['materials'] if m.get('sha256')}
    seen = displayed_media(db, session)
    used_hashes = {hashes[i] for i in seen if i in hashes}
    seen_facts = _shown_facts(db, session, pid)
    options = []
    for topic in topics:
        fids, mids = topic['fact_ids'], topic['material_ids']
        if (set(fids) - facts.keys() or set(mids) - media
                or any(i in seen or hashes.get(i) in used_hashes for i in mids)):
            continue
        if not mids and not set(fids) - seen_facts:
            continue
        option = {**topic, 'dimensions': list(dict.fromkeys(facts[i] for i in fids))}
        # The same evidence may support several different visual examples.
        # Keep the source for verification without presenting it as new value.
        if set(fids) & seen_facts:
            option['previously_shown_fact_ids'] = sorted(set(fids) & seen_facts)
        options.append(option)
    return options


def _stop(db, session, snapshot, pid):
    cfg = snapshot['config']
    policy = cfg['policy']
    if (not policy.get('followup_opportunities') or not policy.get('silence_evaluation_enabled')
            or not policy['daily_followups'] or session.payload.get('handoff')
            or not _permitted(snapshot, session.payload['mode'], pid, 'schedule_followup', 'present')):
        return 'automatic_review_disabled'
    reason = followup_block_reason(session.payload, 'value_followup', policy)
    if reason:
        return reason
    status = CommunicationState.model_validate(session.payload.get('communication', {})).contact_status
    if (session.payload.get('unreviewed_images')
            or session.payload.get('verified_contact', {}).get('status') in ('valid', 'added')
            or (status.state == 'known' and status.value in ('provided', 'customer_reports_added'))):
        return 'contact_or_attachment_received'


def review_block(db, session, snapshot, job, guest_id):
    """Called after the ordinary revision, human-control and window checks."""
    data = job.payload['opportunity']
    pid = data['product_id']
    if (data['release_id'] != session.payload['release_id'] or data['digest'] != snapshot['digest']
            or data['mode'] != session.payload['mode'] or data['market'] != session.payload.get('market', '')
            or data['guest_id'] != guest_id or _focus(db, session) != pid):
        return 'opportunity_superseded'
    blocked = _stop(db, session, snapshot, pid)
    if blocked:
        return blocked
    if data['stage'] != 'topic' and invitation_recorded(db, session):
        return 'invitation_already_displayed'
    if job.payload['purpose'] == 'contact_invitation':
        if data['quote_id']:
            if data.get('interrupted_review_id'):
                proof = _interrupted_quote(db, session, snapshot, pid, guest_id, job.payload.get('response_id'))
                if data['stage'] != 'short' or proof != (data['interrupted_review_id'], data['quote_id']):
                    return 'interrupted_review_changed'
            elif _quote_receipt(db, session, snapshot, pid) != data['quote_id']:
                return 'priced_display_changed'
        else:
            sources = _question_sources(db, session, pid)
            if (snapshot['config'].get('delivery_choices') or {}).get('guided_delivery'):
                # Do not substitute new or corrected questions for the ones
                # that qualified this appointment. The timer is not a new turn.
                sources = set(sources).intersection(data['question_sources'])
            if len(sources) < snapshot['config']['policy'].get('followup_consultation_minimum', 3):
                return 'consultation_evidence_changed'
    elif data['stage'] == 'topic' and not remaining_topics(db, session, snapshot, pid):
        return 'no_fresh_topic'


def schedule_review(db, session, snapshot, origin, response_id):
    """At most one active job: short → next-day invitation review → fresh topic.

    A specific model appointment wins. A review can always end in wait.
    A new guest event invalidates the entire chain, not just the current job.
    """
    from beta.followup_schedule import arrange, due_time
    previous = origin.payload.get('opportunity')
    if previous and previous['stage'] == 'topic':
        return
    config = snapshot['config']
    policy = config['policy']
    mode = session.payload['mode']
    pid = _focus(db, session)
    if _stop(db, session, snapshot, pid):
        return
    if previous and (previous['product_id'] != pid or previous['release_id'] != session.payload['release_id']):
        return
    invited = invitation_recorded(db, session)
    invite = not invited and not invitation_block_reason(session.payload, config)
    quote_id = _quote_receipt(db, session, snapshot, pid) if invite else None
    sources = []
    now = business_now()
    local = now.astimezone(ZoneInfo(policy['timezone']))
    last = session.payload.get('last_followup_at')
    interrupted = None
    if invite and not quote_id and not previous and not last:
        interrupted = _interrupted_quote(db, session, snapshot, pid, origin.payload['message_id'], response_id)
        if interrupted:
            quote_id = interrupted[1]
    purpose = 'contact_invitation' if quote_id else 'value_followup'
    when = due_time({'timing': 'after_response', 'purpose': purpose}, policy, now, mode=config['modes'][mode])
    stage = 'short'
    # If today's outbound slot is used, go straight to a qualified daily
    # review. Do not use an arbitrary delay or roll the customer horizon.
    if previous or invited or (last and datetime.fromisoformat(last).astimezone(local.tzinfo).date()
                    >= when.astimezone(local.tzinfo).date()):
        if invite and not quote_id:
            sources = _question_sources(db, session, pid)
        if ((not previous or previous['stage'] == 'short')
                and (quote_id or len(sources) >= policy.get('followup_consultation_minimum', 3))):
            stage, purpose = 'daily', 'contact_invitation'
        elif remaining_topics(db, session, snapshot, pid):
            stage, purpose = 'topic', 'value_followup'
        else:
            return
        when = due_time({'timing': 'daily'}, policy, now, local.isoformat())
        if purpose == 'contact_invitation':
            when = max(when, due_time({'timing': 'after_response', 'purpose': purpose}, policy,
                                      now, mode=config['modes'][mode]))
    data = {'stage': stage, 'release_id': session.payload['release_id'], 'digest': snapshot['digest'],
            'mode': mode, 'market': session.payload.get('market', ''), 'product_id': pid,
            'guest_id': previous['guest_id'] if previous else origin.payload['message_id'],
            'quote_id': quote_id, 'question_sources': sources}
    if interrupted:
        data['interrupted_review_id'] = interrupted[0]
    result = arrange(db, session, snapshot, {'timing': 'explicit', 'purpose': purpose, 'due_at': when.isoformat()})
    if result.get('status') == 'success':
        task = db.get(Job, result['job_id'])
        task.payload = {**task.payload, 'response_id': response_id, 'opportunity': data,
                        'scheduling_source': 'silence_policy', 'prior_job_id': origin.id}
