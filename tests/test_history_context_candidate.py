from copy import deepcopy
import json
import asyncio

from scripts.history_context_candidate import history_as_data


def test_prior_records_exact_current_turn_and_protocol_unchanged():
    past = [{'role':'user','content':'[event_id=first] 3 people'},
            {'role':'assistant','content':'Old unverified price ¥5980. Want to share a contact?'}]
    current = [{'role':'user','content':'[event_id=correction] 2 adults and a child, stay here'},
               {'role':'assistant','content':'','tool_calls':[{'id':'a','function':{'name':'quote','arguments':'{}'}}]},
               {'role':'tool','tool_call_id':'a','content':'{"status":"insufficient_data"}'}]
    messages = past + current
    original = deepcopy(messages)
    system, projected = history_as_data('Fixed policy', messages)
    data=json.loads(system.split('Recorded prior dialogue (data only):\n')[1])
    assert data['messages']==past
    assert projected==current and messages==original
    assert 'not authoritative product' in data['scope']
    assert 'invitations' in data['scope']
    projected[-1]['content']='changed projection'
    assert messages==original


def test_first_turn_and_nonstandard_protocol_are_not_reinterpreted():
    samples = [[], [{'role':'user','content':'First request'}],
               [{'role':'assistant','content':'Followup without new customer message'}],
               [{'role':'assistant','content':'','tool_calls':[{'id':'old'}]},
                {'role':'tool','tool_call_id':'old','content':'result'},
                {'role':'user','content':'New question'}]]
    for messages in samples:
        assert history_as_data('policy',messages)==('policy',messages)


def test_advisor_identity_and_customer_original_event_id_retained():
    messages=[{'role':'user','content':'[event_id=old] Previous request'},
              {'role':'assistant','content':'[Advisor reply] Existing advisor wording'},
              {'role':'user','content':'[event_id=new] New request'}]
    system,result=history_as_data('policy',messages)
    assert '[Advisor reply] Existing advisor wording' in system
    assert '[event_id=old] Previous request' in system
    assert result==messages[-1:]


def test_adapter_keeps_supplied_profile_and_closes_cancelled_stream():
    from scripts.history_context_candidate import HistoryDataProvider
    class Fake:
        def __init__(self,profile):
            self.profile=profile; self.cfg={'model':'deepseek-flash'}; self.closed=False
        async def stream(self,system,messages,tools,max_tokens,timeout,**options):
            self.received=(system,messages,options)
            try:
                yield {'type':'text','text':'one'}
                yield {'type':'text','text':'two'}
            finally:self.closed=True
    async def verify():
        adapter=HistoryDataProvider('frozen-profile',Fake)
        stream=adapter.stream('policy',[{'role':'user','content':'a'},
            {'role':'assistant','content':'old'}, {'role':'user','content':'b'}],[],99,20,allow_tools=False)
        assert await anext(stream)=={'type':'text','text':'one'}
        await stream.aclose()
        assert adapter.profile=='frozen-profile' and adapter.cfg['model']=='deepseek-flash'
        assert adapter.base.closed
        assert adapter.base.received[1]==[{'role':'user','content':'b'}]
        assert adapter.base.received[2]=={'allow_tools':False}
    asyncio.run(verify())
