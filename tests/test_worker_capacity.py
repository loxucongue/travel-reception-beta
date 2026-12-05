import asyncio
import pytest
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


@pytest.mark.parametrize('worker_count',[1,2])
def test_background_can_start_after_two_receptions_without_waiting_for_them(env,monkeypatch,worker_count):
    async def scenario():
        both_started=asyncio.Event();background_started=asyncio.Event()
        finish=asyncio.Event();stop=asyncio.Event();receptions=set();backgrounds=[]
        async def fake_run(sessions,id):
            with sessions() as db:kind=db.get(Job,id).kind
            if kind=='summary':
                backgrounds.append(id);background_started.set()
            else:
                receptions.add(id)
                if len(receptions)==2:both_started.set()
            await finish.wait()
            with sessions() as db:db.get(Job,id).status='completed';db.commit()
        monkeypatch.setattr('beta.worker.run_job',fake_run)
        with env[1]() as db:
            for i in range(2):db.add(Job(kind='reception',owner='test',dedup_key=f'first-{i}',payload={}))
            db.commit()
        running=[asyncio.create_task(worker(env[1],stop)) for _ in range(worker_count)]
        try:
            await asyncio.wait_for(both_started.wait(),4)
            with env[1]() as db:
                for i in range(2):db.add(Job(kind='summary',owner='test',dedup_key=f'later-{i}',payload={}))
                db.commit()
            await asyncio.wait_for(background_started.wait(),3)
            await asyncio.sleep(.7)
            assert len(backgrounds)==1
            assert len(receptions)==2 and not finish.is_set()
        finally:
            stop.set();finish.set();await asyncio.wait_for(asyncio.gather(*running),4)
    asyncio.run(scenario())


@pytest.mark.parametrize('worker_count',[1,2])
def test_waiting_customer_has_priority_over_new_background(env,monkeypatch,worker_count):
    async def scenario():
        both_started=asyncio.Event();third_started=asyncio.Event()
        finish=asyncio.Event();release_one=asyncio.Event();stop=asyncio.Event();started=[]
        async def fake_run(sessions,id):
            with sessions() as db:kind=db.get(Job,id).kind
            started.append(kind)
            n=len(started)
            if n==2:both_started.set()
            if n==3:third_started.set()
            await (release_one if n==1 else finish).wait()
            with sessions() as db:db.get(Job,id).status='completed';db.commit()
        monkeypatch.setattr('beta.worker.run_job',fake_run)
        with env[1]() as db:
            for i in range(3):db.add(Job(kind='reception',owner='test',dedup_key=f'waiting-{i}',payload={}))
            db.add(Job(kind='summary',owner='test',dedup_key='background-waiting',payload={}))
            db.commit()
        running=[asyncio.create_task(worker(env[1],stop)) for _ in range(worker_count)]
        try:
            await asyncio.wait_for(both_started.wait(),4)
            await asyncio.sleep(.7)
            assert started==['reception','reception']
            release_one.set()
            await asyncio.wait_for(third_started.wait(),3)
            assert started[:3]==['reception']*3
        finally:
            stop.set();release_one.set();finish.set();await asyncio.wait_for(asyncio.gather(*running),4)
    asyncio.run(scenario())
