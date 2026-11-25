"""One durable worker. Restarted in-flight model calls are not silently replayed."""
import asyncio
import signal
from datetime import timedelta

from sqlalchemy import select, update, func, text

from beta.db import Job, Record, factory, now, put
from beta.runtime import Superseded, reception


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


async def _run_job(sessions, id):
    try:
        with sessions() as db:
            kind = db.get(Job, id).kind
        if kind == "reception":
            await reception(sessions, id)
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
            await summarize(sessions,id)
        elif kind == "followup":
            with sessions() as db:
                job = db.get(Job, id)
                s = db.get(Record, job.owner)
                if not s or s.revision != job.payload['revision'] or s.payload.get('handoff'):
                    job.status = 'cancelled'
                else:
                    # A due task is a rehearsal review event, not a successful customer send.
                    put(db, 'progress', {'name':'followup_due','purpose':job.payload['purpose'],
                        'result':{'status':'review_due','rehearsal_only':True}},owner=s.id)
                    s.payload = {**s.payload, 'followup':{**s.payload.get('followup',{}),'status':'review_due'}}
                    job.status = 'completed'
                    job.result = {'rehearsal_review_due':True,'sent':False}
                db.commit()
        else:
            raise ValueError("Unsupported job kind")
    except Superseded:
        pass
    except Exception as exc:
        with sessions() as db:
            job = db.get(Job, id)
            if job.status == "running":
                job.status = "failed"
                # Errors are type/message only; never store model request credentials.
                job.error = f"{type(exc).__name__}: {str(exc)[:300]}"
                db.commit()


async def worker(sessions, stop):
    active = set()
    while not stop.is_set():
        with sessions() as db:
            # Lease > enforced model timeout. Unknown interrupted requests require explicit rerun.
            db.execute(update(Job).where(Job.status == "running", Job.lease_until < now()).values(status="interrupted", error="Worker lease expired; no automatic replay"))
            db.execute(update(Job).where(Job.status == "scheduled", Job.available_at <= now()).values(status="queued"))
            db.commit()
        active = {task for task in active if not task.done()}
        if len(active) < 2:
            with sessions() as db:
                # Serialize claims across a rolling overlap of worker processes.
                if db.bind.dialect.name == 'postgresql' and not db.scalar(text('SELECT pg_try_advisory_xact_lock(72819341)')):
                    await asyncio.sleep(0.2)
                    continue
                running = db.scalar(select(func.count()).select_from(Job).where(Job.status=='running',Job.kind=='reception'))
                if running >= 2:
                    await asyncio.sleep(0.2)
                    continue
                job = db.scalar(select(Job).where(Job.status == "queued", Job.kind == "reception").order_by(Job.created_at).with_for_update(skip_locked=True).limit(1))
                backgrounds = db.scalar(select(func.count()).select_from(Job).where(Job.status=='running',Job.kind.in_(['learning','candidate_check','evaluation','followup','summary'])))
                if job is None and not active and not backgrounds and not running:
                    job = db.scalar(select(Job).where(Job.status == "queued", Job.kind.in_(["learning", "candidate_check", "evaluation", "followup", "summary"])).order_by(Job.created_at).with_for_update(skip_locked=True).limit(1))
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
