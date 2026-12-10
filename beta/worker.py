"""One durable worker. Restarted in-flight model calls are not silently replayed."""
import asyncio
import signal
from datetime import timedelta

from sqlalchemy import select, update, func, text

from beta.db import Job, Record, factory, now, put
from beta.execution_guard import Superseded
from beta.catalog_runtime import reception


async def run_job(sessions, id):
    async def heartbeat():
        while True:
            await asyncio.sleep(30)
            with sessions() as db:
                db.execute(update(Job).where(Job.id == id, Job.status == "running").values(lease_until=now() + timedelta(seconds=210)))
                db.commit()
    beat = asyncio.create_task(heartbeat())
    try:
        await _run_job(sessions, id)
    finally:
        beat.cancel()
        await asyncio.gather(beat, return_exceptions=True)


async def _run_job(sessions, id, provider_factory=None):
    # Rehearsal may inject its metered/frozen provider while retaining the same
    # durable failure and supersession handling as a normally claimed job.
    provider_args = {'provider_factory': provider_factory} if provider_factory is not None else {}
    try:
        with sessions() as db:
            kind = db.get(Job, id).kind
        if kind == "reception":
            await reception(sessions, id, **provider_args)
        elif kind == "learning":
            from beta.learning import learn
            await learn(sessions, id)
        elif kind == "candidate_check":
            from beta.learning import check_candidate
            check_candidate(sessions, id)
        elif kind == "evaluation":
            from beta.evaluation import evaluate
            await evaluate(sessions, id)
        elif kind == 'summary':
            from beta.memory import summarize
            await summarize(sessions,id, **provider_args)
        elif kind == 'source_import':
            from beta.console_imports import process_file
            await asyncio.to_thread(process_file, sessions, id)
        elif kind == "followup":
            from beta.followups import prepare_followup
            if prepare_followup(sessions, id):
                await reception(sessions,id, **provider_args)
        else:
            raise ValueError("Unsupported job kind")
    except Superseded as exc:
        with sessions() as db:
            job = db.get(Job, id)
            if job and job.status == "running":
                job.status = "cancelled"
                job.result = {"sent": False, "reason": str(exc) or "conversation_superseded_or_handed_off"}
                session = db.get(Record, job.owner)
                task = (session.payload.get('followup') or {}) if session else {}
                if (job.kind == 'followup' and session and session.revision == job.payload['revision']
                        and task.get('source_revision') == job.payload['revision'] and task.get('status') == 'pending'):
                    session.payload = {**session.payload, 'followup': {**task, 'status': 'cancelled',
                        'reason': job.result['reason']}}
                db.commit()
    except Exception as exc:
        with sessions() as db:
            job = db.get(Job, id)
            if job.status == "running":
                job.status = "failed"
                # Errors are type/message only; never store model request credentials.
                job.error = f"{type(exc).__name__}: {str(exc)[:300]}"
                db.commit()


    with sessions() as db:
        job=db.get(Job,id)
        if job and job.kind=='followup' and job.status in ('failed','cancelled','completed','interrupted'):
            from beta.human_control import retire_grant
            retire_grant(db,job)
            db.commit()


async def worker(sessions, stop):
    active = set()
    while not stop.is_set():
        with sessions() as db:
            # Lease > enforced model timeout. Unknown interrupted requests require explicit rerun.
            db.execute(update(Job).where(Job.status == "running", Job.lease_until < now()).values(status="interrupted", error="Worker lease expired; no automatic replay"))
            from beta.followup_schedule import cancel_orphans
            cancel_orphans(db)
            db.execute(update(Job).where(Job.status == "scheduled", Job.available_at <= now()).values(status="queued"))
            db.commit()
        active = {task for task in active if not task.done()}
        # One background job must not consume either of the two interactive
        # slots. Database counts still enforce limits across rolling workers.
        if len(active) < 3:
            with sessions() as db:
                # Serialize claims across a rolling overlap of worker processes.
                if db.bind.dialect.name == 'postgresql' and not db.scalar(text('SELECT pg_try_advisory_xact_lock(72819341)')):
                    await asyncio.sleep(0.2)
                    continue
                running = db.scalar(select(func.count()).select_from(Job).where(Job.status=='running',Job.kind=='reception'))
                waiting = db.scalar(select(Job).where(Job.status == "queued", Job.kind == "reception").order_by(Job.created_at).with_for_update(skip_locked=True).limit(1))
                job = waiting if running < 2 else None
                backgrounds = db.scalar(select(func.count()).select_from(Job).where(Job.status=='running',Job.kind.in_(['learning','candidate_check','evaluation','followup','summary','source_import'])))
                # Give queued customers priority, but running customers already
                # have their own slots. Requiring complete idleness starves
                # summaries under continuous traffic despite a free third slot.
                if waiting is None and not backgrounds:
                    job = db.scalar(select(Job).where(Job.status == "queued", Job.kind.in_(["learning", "candidate_check", "evaluation", "followup", "summary", "source_import"])).order_by(Job.created_at).with_for_update(skip_locked=True).limit(1))
                if job:
                    job.status = "running"
                    job.lease_until = now() + timedelta(seconds=210)
                    id = job.id
                    db.commit()
                    active.add(asyncio.create_task(run_job(sessions, id)))
        try:
            await asyncio.wait_for(stop.wait(), timeout=0.5)
        except TimeoutError:
            pass
    if active:
        await asyncio.gather(*active, return_exceptions=True)


async def main():
    _, sessions = factory()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    await worker(sessions, stop)


if __name__ == "__main__":
    asyncio.run(main())
