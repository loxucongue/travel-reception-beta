"""Run one development turn with a supplied provider after offline prefix replay.

No default live provider. The caller owns the separate model budget, timeout
accounting, run log and request observer. No child session or customer data is
written to the provider's budget database. Never reattempt a failed turn here.
"""
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic

from beta.business_clock import frozen_business_time
from beta.catalog_execution import CatalogExecutor
from beta.catalog_runtime import reception
from beta.config import digest
from beta.customer_events import receive_customer
from beta.db import Job, Record, uid
from beta.evaluation_checkpoint import collect_turn
from scripts.advisor_dialogue_candidate import PIN
from scripts.advisor_dialogue_check import paths
from scripts.tibet_trace_check_20261216 import replay


# Reviewed development records only. The digest also pins privacy flags, all
# customer inputs, their original timestamps and the archived tool actions.
REVIEWED = {
    '870-B-3': '16385db8bd2c857263dfd9f70c80bcf63f232d2ae96ae08244bc65f64247a51d',
    '1468-B-2': '36c950f021e2c319ffb59b860609092a240d979dd3f61eb19536608bc004c51a',
    '1594-B-3': 'b295cb6518b232a98c667a85f75d18af4ef50dd0fe4ddfeb88c820cb9e055aca',
    '1658-B-2': '55ad87a5240a22d531cffa3f6d4a85ed8731fe7ab9697d2e37a3d6fab6009b0b',
    '1979-B-2': '3fbf2cb3a023a8fb35e75b0e5fd7dad2f45c1726f465613bf44f087f899590af',
}
# Explicitly pinned later development tapes. Never take a path or a digest
# from a command-line caller as proof of privacy review.
PAIRS = Path(__file__).resolve().parents[1] / 'private/advisor-coaching-20261216/flash/pairs/D'
PAIRS_DIGEST = 'ec5180e144d0395166f8f42e78946c3687e3d15deb856282b2a4f8543ef9bf39'
REVIEWED_PAIRS = {
    PAIRS / '1979-B-1.json': 'fdca6e7ad2a690e70ade287e8c0f760ec3d3ec65741ec836b431f8933727193b',
    PAIRS / '870-B-1.json': '0e19aaf60c92dcb58fb5aeada8e71f85afa6a3ff1b9589afb1298e44e0ac00fa',
}
BRANCHES = {
    'invited': ('assistant', '我可以把行程跟圖片整理在一起，方便加您的 LINE 嗎？'),
    'declined': ('user', '不用加我，直接在這裡聊就好。'),
}


def _baseline(path, turn, snapshot, variant):
    if path not in REVIEWED_PAIRS and path not in {p.resolve() for p in paths()}:
        raise ValueError('Only reviewed development tapes are eligible')
    source = path.read_bytes()
    if sha256(source).hexdigest() != REVIEWED_PAIRS.get(path, REVIEWED.get(path.stem)):
        raise ValueError('Archived tape changed')
    tape = json.loads(source)
    case = tape['case']
    if (tape['digest'] != (PAIRS_DIGEST if path in REVIEWED_PAIRS else PIN) or case['held_out'] is not False or case['privacy_review'] != 'reviewed'
            or tape['customer_tape_complete'] is not True or snapshot['trial_only'] is not True
            or tape['model_spec'] != snapshot['model_spec'] or snapshot['model_spec']['model'] != 'deepseek-flash'
            or digest({k:v for k,v in snapshot.items() if k != 'digest'}) != snapshot['digest']):
        raise ValueError('Review baseline, model or trial scope')
    if variant != 'original' and (variant not in BRANCHES or (case['source_conversation_id'], turn) != (870, 5)):
        raise ValueError('Synthetic branches are isolated to #870 turn 5')
    if type(turn) is not int or not 1 <= turn <= len(case['turns']):
        raise ValueError('Invalid guest turn')
    idx, = [i for i, row in enumerate(tape['dialogue']) if row.get('source_turn') == turn]
    row = tape['dialogue'][idx]
    if (row['input'] != case['turns'][turn-1] or row['business_time'] != case['turn_times'][turn-1]
            or row['job_status'] != 'completed'):
        raise ValueError('Wrong customer anchor')
    # Never replay the archived target answer or expose later turns to the provider.
    return {**tape, 'dialogue': tape['dialogue'][:idx]}, row['input'], row['business_time']


def _insert_branch(db, session, variant, snapshot, at):
    if variant == 'original':
        return None
    role, text = BRANCHES[variant]
    earlier = (datetime.fromisoformat(at) - timedelta(minutes=1)).isoformat()
    with frozen_business_time(earlier):
        if variant == 'declined':
            guest = receive_customer(db, session, text, earlier)
            name = 'update_communication'
            args = dict(field='external_consent', value='declined', quote=text, source_id=guest.id)
        else:
            name = 'present'
            args = dict(kind='contact_invitation', customer_message=text)
        executor = CatalogExecutor(db, session, snapshot, session.revision, origin_job_id='synthetic')
        result = executor.execute(name, args, 'synthetic:0:0')
        if result['status'] != 'success' or result.get('sent') or result.get('delivery_confirmed'):
            raise ValueError('Unable to construct the isolated contact branch')
        if variant == 'invited' and not result.get('invitation_id'):
            raise ValueError('Missing synthetic invitation receipt')
    # receive_customer refreshes its session. Persist local branch state before it runs.
    db.flush()
    return dict(role=role, content=text, business_time=earlier, synthetic=True)


async def run_node(path, turn, snapshot, provider_factory, *, variant='original'):
    """Return one collect_turn-compatible row, including failed attempts.

    Only the requested turn can reach provider_factory. A declined or invited
    variant adds one clearly attributed synthetic event to the original prefix.
    """
    if not callable(provider_factory):
        raise ValueError('A provider factory and separate budget are required')
    path = Path(path).resolve()
    prefix, text, at = _baseline(path, turn, snapshot, variant)

    async def target(sessions, sid, rows):
        if any(row.get('changes') or row.get('omitted_historical_status', 'cancelled') != 'cancelled'
               for row in rows):
            raise ValueError('Prefix did not reproduce the recorded actions')
        jid = uid()
        with frozen_business_time(at):
            with sessions() as db:
                session = db.get(Record, sid)
                branch = _insert_branch(db, session, variant, snapshot, at)
                receive_customer(db, session, text, at)
                db.add(Job(id=jid, kind='reception', owner=sid, status='running',
                           payload={'revision':session.revision}, dedup_key=jid))
                db.commit()
            started = monotonic()
            try:
                await reception(sessions, jid, provider_factory=provider_factory)
            except Exception as exc:
                # The provider can have charged even on a timeout. Retain tool
                # receipts, but never report a streaming draft as a sent reply.
                with sessions() as db:
                    job = db.get(Job, jid)
                    job.status = 'failed'
                    job.error = type(exc).__name__
                    job.result = {'total_seconds':monotonic()-started, 'sent':job.result.get('sent', False)}
                    db.commit()
            with sessions() as db:
                row = collect_turn(db, jid, sid, text)
                if row['metrics'].get('sent') or any(t['result'].get('sent') or t['result'].get('delivery_confirmed')
                                                     for t in row['tool_evidence']):
                    raise ValueError('Non-local action reported')
                invitations = row['invitation_history']['recorded_contact_invitations']
                row.update(source_turn=turn, business_time=at, variant=variant, synthetic_branch=branch,
                           source_conversation_id=prefix['case']['source_conversation_id'],
                           source_sha256=REVIEWED_PAIRS.get(path, REVIEWED.get(path.stem)),
                           new_invitations=sum(i.get('job_id')==jid for i in invitations))
                return row

    replayed = await replay(path, prefix, snapshot, after_replay=target)
    return replayed['continuation']
