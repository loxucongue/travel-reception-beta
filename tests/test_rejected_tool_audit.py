import asyncio
import json
import pytest
from sqlalchemy import select
from beta.catalog_runtime import reception
from beta.db import Record
from test_runtime_safety import store, setup


@pytest.mark.parametrize('name,arguments',[
    ('update_communication', {'field':'channel_preference','value':'current_platform','source_id':'missing','quote':'hello'}),
    ('wait', {'reason':'no proactive message'}),
    ('read_catalog', '{not JSON'),
])
def test_failed_calls_preserve_input_and_result_without_changing_customer_state(store,name,arguments):
    sid,jid=setup(store)
    class Model:
        def __init__(self,_):self.round=0
        async def stream(self,system,messages,*args):
            self.round+=1
            if self.round==1:
                yield {'type':'tool','id':'rejected','name':name,
                       'arguments':arguments if isinstance(arguments,str) else json.dumps(arguments)}
            else:
                result=json.loads(messages[-1]['content'])
                if name=='update_communication':
                    assert result['status']=='invalid_arguments'
                    assert result['code']=='invalid_customer_source' and result['state_changed'] is False
                elif name=='read_catalog':
                    assert result['status']=='invalid_arguments'
                    assert result['reason']=='invalid_json_parameters' and result['state_changed'] is False
                else:
                    assert result['status'] in ('technical_failure','not_applicable')
                yield {'type':'text','text':'We can keep talking here.'}
    asyncio.run(reception(store,jid,Model))
    with store() as db:
        traces=list(db.scalars(select(Record).where(Record.kind=='tool',Record.owner==sid)))
        assert len(traces)==1
        assert traces[0].payload['arguments']==arguments
        assert traces[0].payload['result']['status']!='success'
        assert traces[0].payload['release_digest']
        assert not list(db.scalars(select(Record).where(Record.kind=='communication_change',Record.owner==sid)))
