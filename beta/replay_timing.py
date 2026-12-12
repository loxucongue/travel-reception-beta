"""Separate chronological evidence from assertions about a guest's response."""
from datetime import datetime, timedelta

from sqlalchemy import select

from beta.db import Job, Record
from beta.evaluation_background import run_background, instant


def timestamp(value):
    time = datetime.fromisoformat(value)
    if time.utcoffset() is None:
        raise ValueError("Source timestamps require an offset")
    return time


def timing_audit(dialogue, timeline=()):
    """A serial run cannot claim a reply caused a guest event before it existed."""
    turns = [row for row in dialogue if 'input' in row]
    arrivals = sorted(timestamp(m['timestamp']) for m in timeline
                      if m.get('direction')=='incoming' and not m.get('private') and m.get('timestamp'))
    gaps = []
    for n, (prev, current) in enumerate(zip(turns, turns[1:]), 1):
        start, end = timestamp(prev['business_time']), timestamp(current['business_time'])
        first = next((t for t in arrivals if start < t <= end),end)
        seconds = (first-start).total_seconds()
        if seconds < 0:
            raise ValueError("Out-of-order customer event")
        metrics = prev.get('metrics', {})
        effective = metrics.get('first_effective_seconds')
        complete = metrics.get('total_seconds')
        if effective is None:
            state = 'visibility_unknown'
        elif seconds <= effective:
            state = 'before_first_result'
        elif complete is None or seconds <= complete:
            state = 'possibly_interrupted'
        else:
            state = 'after_completion'
        gaps.append(dict(after_turn=n, gap_seconds=seconds, merged_gap_seconds=(end-start).total_seconds(), first_effective_seconds=effective,
                         complete_seconds=complete, timing=state))
    return {'gaps': gaps, 'review_required': any(x['timing'] != 'after_completion' for x in gaps),
            'attribution': 'historical_inputs_only'}


async def observe_tail(sessions, parent_id, key, sid, dialogue, provider_factory):
    """Explicitly requested observation, bounded by the configured customer window."""
    last = next(t for t in reversed(dialogue) if 'input' in t)
    with sessions() as db:
        session = db.get(Record, sid)
        if not session.payload.get('evaluation') or db.get(Job, parent_id).status != 'running':
            raise ValueError('Requires an active isolated evaluation')
        policy = db.get(Record, session.payload['release_id']).payload['config']['policy']
    end = timestamp(last['business_time']) + timedelta(days=policy['followup_horizon_days'])
    start = len(dialogue)
    await run_background(sessions, parent_id, key, sid, end, dialogue, provider_factory)
    with sessions() as db:
        jobs = list(db.scalars(select(Job).where(Job.owner == sid, Job.kind == 'followup')))
        remaining = [j for j in jobs if j.status == 'evaluation_pending']
        if any(row.get('job_status') in ('failed','interrupted') for row in dialogue[start:]):
            raise ValueError('Background observation failed; inspect recorded task')
        if any(instant(j.available_at) <= end for j in remaining):
            raise ValueError('Due task outstanding')
        return {'through': end.isoformat(), 'events': len(dialogue)-start,
                'outside_window': len(remaining),
                'jobs': [{'id': j.id, 'status': j.status, 'reason': (j.result or {}).get('reason'),
                          'action': (j.result or {}).get('action')} for j in jobs]}
