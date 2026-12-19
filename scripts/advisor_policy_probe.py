"""Isolated three-way comparison of consultation guidance on public, reviewed prefixes.

No ability to allocate funds or pick a release. The caller must supply the
isolated ledger, a trial release and its separately reviewed frozen fixtures.
"""
from contextlib import aclosing
from datetime import datetime
import json

from sqlalchemy import select

from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.config import digest
from beta.customer_events import receive_customer
from beta.db import Job, Record, put, uid
from beta.domain import Customer, TripNeeds
from beta.evaluation_checkpoint import collect_turn
from beta.providers import Provider
from beta.reception_entry import entry_fields
from beta.turn_brief import packed
from scripts.replay_integrity import (
    assert_history_order, assert_wire_prefix, expected_dialogue, historical_prefix, seed_history,
)
from scripts.timed_rehearsal import arrivals

# No test-specific triggers, prices or customer quotations.
PROPOSED = (
    '像接待一位正在和你聊天的客人。先弄清你上次问了什么，他现在补了什么、还想解决什么。'
    '资料送出不代表他已看完；他补充的同行关系、人数或偏好本身不代表准备带走资料。'
    '寒暄、误点或礼貌结束，简单接住就好。若有实际问题，先在这里做一件能帮他决定的事。'
    '实际安排遇到限制，可提出有依据的替代方向，并讲清牺牲什么。'
    '把握他要做选择、请你安排、拿资料商量或深入了解后准备考虑的时机。'
    '首次有真实理由继续联系时，直接提出具体帮助，顺势轻问一次方便的渠道。'
    '先看历史是否已问过或他想自己再来；这种时候仍可在此帮忙，不再索取。'
    '客人没说为什么犹豫，先给他方便判断的依据，不替他编理由。'
)
LEGACY_LINES = (24, 100, 106, 109, 271, 273, 274, 281, 402)
METHODS = 'Active configured methods (only within their conditions and scope):'
FOCUS = 'Current conversation focus (original speech, not policy):'


def variant(system, arm, legacy):
    """Vary sales guidance only. Preserve tools, technical instructions and all receipts."""
    if arm == 'B':
        return system
    if arm not in ('A', 'C') or not legacy:
        raise ValueError('Missing reference or unrecognised policy')
    parts = system.split('\n')
    mi, fi = parts.index(METHODS) + 1, parts.index(FOCUS) + 1
    methods, focus = json.loads(parts[mi]), json.loads(parts[fi])
    contact = next(m for m in methods if m['name'] == 'contact')
    _, separator, operational = contact['instructions'].partition('\nRecord actual channel choice')
    if not separator:
        raise ValueError('Contact contract changed')
    # Keep the original protocol. Place the sales judgement once at the decision point.
    contact['instructions'] = (separator + operational).lstrip()
    if 'service_practice' in focus:
        focus['service_practice'].pop('method', None)
    task = focus['turn_task']
    if 'load_skill' not in focus.get('contact_choices', {}):
        task.get('contact', {}).pop('check', None)
    task['advisor_method'] = legacy if arm == 'A' else PROPOSED
    parts[mi], parts[fi] = packed(methods), packed(focus)
    return '\n'.join(parts)


def freeze_node(case, original, incoming, number, route):
    if (case['turns'] != original['turns'] or case['turn_times'] != original['turn_times']
            or case['source_conversation_id'] != original['source_conversation_id']
            or original['held_out'] or original['privacy_review'] != 'reviewed'):
        raise ValueError('Unreviewed or different history')
    parts = [e for e in arrivals(case, incoming) if e['source_turn'] == number]
    clock, message = case['turn_times'][number-1], case['turns'][number-1]
    prior, excluded = historical_prefix(original, clock, message)
    if not parts or any(datetime.fromisoformat(p['occurred_at']) >= datetime.fromisoformat(parts[0]['timestamp'])
                        for p in prior):
        raise ValueError('Overlapping dialogue cannot be treated as one group')
    return dict(prior=prior, excluded=excluded, clock=clock, parts=parts, route=route,
                mode=case['mode'], market=case.get('simulation_market', ''),
                entry=case.get('simulation_entry_id', ''), message=message)


async def exercise(sessions, release_id, node, arm, legacy, save, *, dry=False):
    """Each arm starts with a fresh trip. No receipts inferred from historical text."""
    observed = []
    with frozen_business_time(node['clock']):
        with sessions.begin() as db:
            release = db.get(Record, release_id)
            if (release.kind != 'release' or not release.payload.get('trial_only')
                    or release.payload['model_spec']['model'] != 'deepseek-flash'):
                raise ValueError('Development Flash releases only')
            entry = entry_fields(release.payload, node['mode'], node['market'], node['entry'])
            customer = put(db, 'customer', Customer().model_dump(mode='json'), owner='evaluation:policy')
            trip = TripNeeds(customer_id=customer.id, discussing_routes=[node['route']] if node['route'] else [])
            tr = put(db, 'trip', trip.model_dump(mode='json'))
            session = put(db, 'session', dict(release_id=release_id, trip_id=tr.id, mode=node['mode'],
                          evaluation='policy-prefix', **entry), owner='evaluation')
            rows = seed_history(db, session.id, node['prior'])
            for part in node['parts']:
                rows.append(receive_customer(db, session, part['input'], part['timestamp']))
            assert_history_order(db, session.id, [row.id for row in rows])
            expected = expected_dialogue(rows)
            task = Job(kind='evaluation_turn', status='running', dedup_key=uid(), owner=session.id,
                       payload={'revision': session.revision, 'message_id': rows[-1].id})
            db.add(task)
            db.flush()
            sid, jid = session.id, task.id

        def observe(body):
            assert_wire_prefix(body, expected)
            if body['model'] != 'deepseek-flash' or body.get('reasoning_effort') != 'low':
                raise ValueError('Flash configuration changed')
            observed.append(digest(body))
            save(f'{len(observed):03}', body)

        class ExperimentProvider(Provider):
            async def stream(self, system, messages, tools, max_tokens, timeout, *, allow_tools=True):
                alternate = variant(system, arm, legacy)
                if dry:
                    # Exercise input assembly and policy parsing without entering a billable provider.
                    assert_wire_prefix({'messages':[{}, *messages]}, expected)
                    save('dry', dict(tool_digest=digest(tools), prompt_chars=len(alternate)))
                    raise PreviewComplete()
                async with aclosing(super().stream(alternate, messages, tools, max_tokens, timeout,
                                                     allow_tools=allow_tools)) as stream:
                    async for event in stream:
                        yield event

        try:
            await reception(sessions, jid, lambda p: ExperimentProvider(p, request_observer=observe))
        except PreviewComplete:
            if dry:
                return
            raise
        except Exception as exc:
            with sessions.begin() as db:
                j = db.get(Job, jid)
                if j.status == 'running':
                    j.status, j.result = 'failed', {'error':type(exc).__name__}
            save('failure', dict(error=type(exc).__name__, requests=observed))
            raise
        with sessions() as db:
            row = collect_turn(db, jid, sid, node['message'])
            row['scheduled'] = [dict(kind=j.kind, status=j.status, purpose=j.payload.get('purpose'),
                                due=j.available_at.isoformat() if j.available_at else None)
                                for j in db.scalars(select(Job).where(Job.owner == sid, Job.id != jid))]
            row.update(node_digest=digest(node), requests=observed)
            save('result', row)
            if not observed or row['job_status'] != 'completed' or row['metrics'].get('sent'):
                raise ValueError('Incomplete or non-rehearsal outcome')
            return row


class PreviewComplete(Exception):
    """Input-only preflight stop."""
