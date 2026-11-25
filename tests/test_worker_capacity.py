import asyncio
from beta.db import Job
from beta.worker import worker
from test_boundaries import env


def test_background_job_leaves_two_interactive_slots(env,monkeypatch):
    async def scenario():
        background_started=asyncio.Event();both_started=asyncio.Event();finish=asyncio.Event();stop=asyncio.Event()
        receptions=set()
        async def fake_run(sessions,id):
            with sessions() as db:kind=db.get(Job,id).kind
            if kind=='summary':background_started.set()
            else:
                receptions.add(id)
                if len(receptions)==2:both_started.set()
            await finish.wait()
            with sessions() as db:db.get(Job,id).status='completed';db.commit()
        monkeypatch.setattr('beta.worker.run_job',fake_run)
        with env[1]() as db:
            db.add(Job(kind='summary',owner='test',dedup_key='background',payload={}));db.commit()
        running=asyncio.create_task(worker(env[1],stop))
        try:
            await asyncio.wait_for(background_started.wait(),4)
            with env[1]() as db:
                for i in range(2):db.add(Job(kind='reception',owner='test',dedup_key='customer-'+str(i),payload={}))
                db.commit()
            await asyncio.wait_for(both_started.wait(),4)
            assert len(receptions)==2
        finally:
            stop.set();finish.set();await asyncio.wait_for(running,4)
    asyncio.run(scenario())
