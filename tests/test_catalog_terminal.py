import asyncio
import json
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from beta.db import Base, Job, Record, put
from beta.domain import TripNeeds
from beta.catalog import Catalog
from beta.catalog_release import default_configuration, compile_catalog_release
from beta.catalog_runtime import reception


@pytest.mark.parametrize('action,kind', [('wait','followup'),('handoff','reception')])
def test_terminal_decision_does_not_generate_or_commit_message(tmp_path, action, kind):
    engine=create_engine('sqlite:///'+str(tmp_path/'terminal.db'))
    Base.metadata.create_all(engine)
    sessions=sessionmaker(engine,expire_on_commit=False)
    cfg=default_configuration('c');cfg['provider']='test'
    with sessions() as db:
        put(db,'release',compile_catalog_release(cfg,Catalog().model_dump(mode='json'),trial=True),id='r')
        put(db,'trip',TripNeeds(customer_id='c').model_dump(mode='json'),id='t')
        session=put(db,'session',{'release_id':'r','trip_id':'t','mode':'sales'},id='s')
        guest='Please connect me to a person.' if action=='handoff' else 'I will consider the trip.'
        put(db,'message',{'role':'user','content':guest},owner='s',id='guest')
        db.add(Job(id='j',kind=kind,owner='s',status='running',dedup_key='j',payload={'revision':session.revision,'purpose':'check'}))
        db.commit()
    class Model:
        def __init__(self,*args): self.calls=0
        async def stream(self,*args):
            self.calls+=1
            assert self.calls==1, 'Terminal decision must not invoke model again'
            yield {'type':'tool','id':'a','name':action,'arguments':json.dumps({
                'reason':'No further autonomous action appropriate',
                **(dict(source_id='guest',basis='customer_transfer',quote=guest) if action=='handoff' else {})})}
            yield {'type':'tool','id':'b','name':'present','arguments':json.dumps({'ids':['missing'],'reasons':{},'kind':'recommendation'})}
    asyncio.run(reception(sessions,'j',Model))
    with sessions() as db:
        assert db.get(Job,'j').status=='completed'
        assert db.get(Job,'j').result['sent'] is False
        assert not list(db.scalars(select(Record).where(Record.kind=='message',Record.payload['role'].as_string()=='assistant')))
        assert not list(db.scalars(select(Record).where(Record.kind=='presentation')))
        assert len(list(db.scalars(select(Record).where(Record.kind=='tool'))))==1
