import asyncio
import json
import pytest
from sqlalchemy import select
from beta.catalog_actions import Read
from beta.catalog_runtime import reception
from beta.db import Job, Record
from beta.tool_failures import tool_failure
from test_runtime_safety import store, setup


@pytest.mark.parametrize('problem',['bad_json','too_many_dimensions'])
def test_read_argument_error_repairs_without_handoff_or_fake_outage(store,problem):
    sid,jid=setup(store)
    class Model:
        def __init__(self,_):self.round=0
        async def stream(self,system,messages,*args):
            self.round+=1
            if self.round==1:
                arguments='{' if problem=='bad_json' else json.dumps({'ids':['route'],'dimensions':['included']*20})
                yield {'type':'tool','id':'bad','name':'read_catalog','arguments':arguments}
            elif self.round==2:
                error=json.loads(messages[-1]['content'])
                assert error['status']=='invalid_arguments' and error['state_changed'] is False
                if problem=='too_many_dimensions':assert error['fields'][0]['path']==['dimensions']
                yield {'type':'tool','id':'corrected','name':'read_catalog','arguments':'{"ids":["route"],"dimensions":["included"]}'}
            else:
                assert self.round==3
                assert json.loads(messages[-1]['content'])['status']=='insufficient_data'
                yield {'type':'text','text':'No recorded details for that route; the service is not thereby unavailable.'}
    asyncio.run(reception(store,jid,Model))
    with store() as db:
        assert db.get(Job,jid).status=='completed'
        assert not db.get(Record,sid).payload.get('handoff')
        records=list(db.scalars(select(Record).where(Record.owner==sid,Record.kind=='tool')))
        assert len(records)==2
        assert records[0].payload['result']['status']=='invalid_arguments'
        assert records[1].payload['result']['status']=='insufficient_data'


def test_validation_details_do_not_copy_customer_input_and_technical_error_stays_distinct():
    try:Read.model_validate({'ids':['private-customer-token'],'dimensions':['x']*20})
    except ValueError as exc: result=tool_failure(exc)
    assert 'private-customer-token' not in json.dumps(result)
    assert result['status']=='invalid_arguments'
    assert tool_failure(ValueError('storage unavailable'))=={'status':'technical_failure','reason':'storage unavailable'}
