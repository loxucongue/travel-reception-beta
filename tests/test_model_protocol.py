import asyncio
import json

import httpx
import pytest

from beta.db import Base, Record, factory, put
from beta.providers import Provider, ModelUnavailable


@pytest.fixture
def configured(tmp_path, monkeypatch):
    monkeypatch.setenv('DATABASE_URL','sqlite:///' + str(tmp_path/'budget.db'))
    monkeypatch.setenv('PAID_MODELS_ENABLED','true')
    monkeypatch.setenv('TEST_FAKE_KEY','synthetic-not-a-real-key')
    engine,sessions=factory();Base.metadata.create_all(engine)
    with sessions() as db:
        put(db,'budget',{'approved':True,'limit_cny':2,'reserved_cny':0},id='model-budget');db.commit()
    return sessions


def install(monkeypatch,protocol,events):
    monkeypatch.setenv('MODEL_PROFILES',json.dumps({'test':{'protocol':protocol,'model':'synthetic','base_url':'https://mock.invalid/v1','key_env':'TEST_FAKE_KEY','max_request_cny':1}}))
    client=httpx.AsyncClient
    requests=[]
    def handler(request):
        requests.append(request)
        content=''.join('data: '+(e if isinstance(e,str) else json.dumps(e))+'\n\n' for e in events)
        return httpx.Response(200,headers={'content-type':'text/event-stream'},text=content)
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs: client(transport=httpx.MockTransport(handler),**kwargs))
    return requests


async def collect():
    return [e async for e in Provider('test').stream('role',[{'role':'user','content':'hi'}],[],100,10)]


def test_tool_free_request_explicitly_disables_tool_choice(configured, monkeypatch):
    requests = install(monkeypatch, 'openai', [
        {'choices':[{'delta':{'content':'No further tools.'},'finish_reason':'stop'}]}, '[DONE]'])
    asyncio.run(collect())
    body = json.loads(requests[0].content)
    assert body['tool_choice'] == 'none' and 'tools' not in body


def test_openai_tool_fragments_and_usage(configured,monkeypatch):
    requests=install(monkeypatch,'openai',[
        {'choices':[{'delta':{'tool_calls':[{'index':0,'id':'call','function':{'name':'calculate_dates','arguments':'{"start":'}}]}}]},
        {'choices':[{'delta':{'tool_calls':[{'index':0,'function':{'arguments':'"2026-01-01","end":"2026-01-02"}'}}]},'finish_reason':'tool_calls'}]},
        {'choices':[],'usage':{'prompt_tokens':20,'completion_tokens':30}},'[DONE]'])
    out=asyncio.run(collect())
    tool=next(e for e in out if e['type']=='tool')
    assert json.loads(tool['arguments'])['end']=='2026-01-02'
    assert len(requests)==1


def test_anthropic_tool_result_mapping(configured,monkeypatch):
    requests=install(monkeypatch,'anthropic',[
        {'type':'message_start','message':{'usage':{'input_tokens':5}}},
        {'type':'content_block_start','index':0,'content_block':{'type':'tool_use','id':'a','name':'load_skill','input':{}}},
        {'type':'content_block_delta','index':0,'delta':{'partial_json':'{"name":"consultation"}'}},
        {'type':'content_block_stop','index':0},
        {'type':'message_delta','delta':{'stop_reason':'tool_use'},'usage':{'output_tokens':5}},
        {'type':'message_stop'}])
    out=asyncio.run(collect())
    assert any(e.get('name')=='load_skill' for e in out)
    body=json.loads(requests[0].content)
    assert body['system'][0]['cache_control']['type']=='ephemeral'


@pytest.mark.parametrize('events',[
    [{'choices':[{'delta':{'content':'unfinished'}}]}],
    [{'choices':[{'delta':{},'finish_reason':'length'}]},'[DONE]'],
])
def test_incomplete_stream_never_accepted(configured,monkeypatch,events):
    install(monkeypatch,'openai',events)
    with pytest.raises(ModelUnavailable):asyncio.run(collect())


def test_budget_exhaustion_blocks_before_http(configured,monkeypatch):
    requests=install(monkeypatch,'openai',[{'choices':[{'delta':{'content':'ok'}}]},'[DONE]'])
    asyncio.run(collect());asyncio.run(collect())
    with pytest.raises(ValueError,match='budget exhausted'):asyncio.run(collect())
    assert len(requests)==2


@pytest.mark.parametrize('protocol',['openai','anthropic'])
def test_provider_reports_actual_model_without_guessing_or_credentials(configured,monkeypatch,protocol):
    metadata={'id':'response-123','model':'actual-model-version','private':'not-an-audit-field'}
    if protocol=='openai':
        events=[{**metadata,'choices':[{'delta':{'content':'hello'}}]},
                {**metadata,'choices':[]},'[DONE]']
    else:
        events=[{'type':'message_start','message':metadata},{'type':'message_stop'}]
    install(monkeypatch,protocol,events)
    out=asyncio.run(collect())
    records=[e['metadata'] for e in out if e['type']=='model_metadata']
    assert records==[{'requested_model':'synthetic','returned_model':'actual-model-version','response_id':'response-123'}]
    assert 'not-an-audit-field' not in json.dumps(out)
    assert 'synthetic-not-a-real-key' not in json.dumps(out)


def test_closing_retains_schemas_but_disables_execution(configured, monkeypatch):
    requests = install(monkeypatch, 'openai', [
        {'choices':[{'delta':{'content':'Partial answer.'},'finish_reason':'stop'}]}, '[DONE]'])
    tools = [{'type':'function','function':{'name':'read_catalog','description':'Read facts',
              'parameters':{'type':'object','properties':{}}}}]
    async def run():
        return [e async for e in Provider('test').stream('role',[
            {'role':'user','content':'compare'},
            {'role':'assistant','content':None,'tool_calls':[{'id':'previous','type':'function',
             'function':{'name':'read_catalog','arguments':'{}'}}]},
            {'role':'tool','tool_call_id':'previous','content':'{}'}],tools,100,10,allow_tools=False)]
    asyncio.run(run())
    body = json.loads(requests[0].content)
    assert body['tools'] == tools and body['tool_choice'] == 'none'
    assert body['messages'][-1]['tool_call_id'] == 'previous'
