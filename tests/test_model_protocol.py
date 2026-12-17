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
    monkeypatch.setenv('MODEL_PROFILES',json.dumps({'test':{'protocol':protocol,'model':'deepseek-flash','base_url':'https://mock.invalid/v1','key_env':'TEST_FAKE_KEY','max_request_cny':1}}))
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


def test_explicit_diagnostic_observer_records_actual_input_without_secrets_or_reasoning(configured,monkeypatch):
    requests=install(monkeypatch,'openai',[{'choices':[{'delta':{'content':'ok'}}]},'[DONE]'])
    observed=[]
    provider=Provider('test',request_observer=observed.append)
    messages=[{'role':'assistant','content':'Previous public answer','reasoning_content':'ephemeral private reasoning'},
              {'role':'user','content':'Current question'}]
    async def run():return [e async for e in provider.stream('System facts',messages,[],100,10)]
    asyncio.run(run())
    wire=json.loads(requests[0].content)
    assert wire['messages'][1]['reasoning_content']=='ephemeral private reasoning'
    assert observed[0]['messages'][1]=={'role':'assistant','content':'Previous public answer'}
    assert observed[0]['messages'][0]==wire['messages'][0]
    assert observed[0]['messages'][-1]==wire['messages'][-1]
    assert 'synthetic-not-a-real-key' not in json.dumps(observed)
    assert 'ephemeral private reasoning' not in json.dumps(observed)
    assert Provider('test').request_observer is None


@pytest.mark.parametrize('value',[True,-1,2.1,float('inf'),float('nan'),'0.2'])
def test_invalid_temperature_cannot_reserve_or_send(configured,monkeypatch,value):
    requests=install(monkeypatch,'openai',[])
    provider=Provider('test');provider.cfg['temperature']=value
    async def run():return [e async for e in provider.stream('role',[],[],100,10)]
    with pytest.raises(ModelUnavailable,match='Temperature'):asyncio.run(run())
    assert not requests
    with configured() as db:assert db.get(Record,'model-budget').payload['reserved_cny']==0


@pytest.mark.parametrize('thinking',['disabled','enabled'])
def test_sampling_is_sent_when_effective_and_frozen(configured,monkeypatch,thinking):
    requests=install(monkeypatch,'openai',[{'choices':[{'delta':{'content':'ok'}}]},'[DONE]'])
    profiles=json.loads(__import__('os').environ['MODEL_PROFILES'])
    profiles['test'].update(thinking=thinking,temperature=.2)
    monkeypatch.setenv('MODEL_PROFILES',json.dumps(profiles))
    from beta.providers import public_profile,verify_profile
    expected=public_profile('test');provider=Provider('test')
    asyncio.run(collect());body=json.loads(requests[0].content)
    assert (body.get('temperature')==.2) if thinking=='disabled' else ('temperature' not in body)
    provider.cfg['temperature']=.8
    with pytest.raises(ModelUnavailable,match='compile a new version'):verify_profile(provider,'test',expected)


@pytest.mark.parametrize('alias',['flash','judge','summary','learning'])
@pytest.mark.parametrize('model',['deepseek-v4-pro','claude-unapproved'])
def test_alias_cannot_hide_unapproved_model(configured,monkeypatch,alias,model):
    requests=install(monkeypatch,'openai',[])
    cfg=json.loads(__import__('os').environ['MODEL_PROFILES'])['test']
    cfg['model']=model
    monkeypatch.setenv('MODEL_PROFILES',json.dumps({alias:cfg}))
    from beta.providers import available
    assert available()==[]
    with pytest.raises(ModelUnavailable,match='Flash'):Provider(alias)
    with configured() as db:assert db.get(Record,'model-budget').payload['reserved_cny']==0
    assert not requests


def test_changed_provider_settings_checked_before_reserving_or_sending(configured,monkeypatch):
    requests=install(monkeypatch,'openai',[])
    provider=Provider('test');provider.cfg['model']='unapproved'
    async def run():return [e async for e in provider.stream('role',[],[],100,10)]
    with pytest.raises(ModelUnavailable,match='Flash'):asyncio.run(run())
    assert not requests
    with configured() as db:assert db.get(Record,'model-budget').payload['reserved_cny']==0


def test_frozen_release_profile_cannot_drift_for_background_or_reception(configured,monkeypatch):
    requests=install(monkeypatch,'openai',[])
    from beta.catalog_release import compile_catalog_release,default_configuration
    from beta.providers import release_provider
    cfg=default_configuration('catalog');cfg['provider']='test'
    snapshot=compile_catalog_release(cfg,{})
    original=json.dumps(snapshot,sort_keys=True)
    profiles=json.loads(__import__('os').environ['MODEL_PROFILES'])
    profiles['test']['thinking']='enabled'
    monkeypatch.setenv('MODEL_PROFILES',json.dumps(profiles))
    with pytest.raises(ModelUnavailable,match='compile a new version'):release_provider(Provider,snapshot)
    assert json.dumps(snapshot,sort_keys=True)==original and not requests
    profiles['test']['model']='deepseek-v4-pro'
    monkeypatch.setenv('MODEL_PROFILES',json.dumps(profiles))
    with pytest.raises(ModelUnavailable,match='Flash'):compile_catalog_release(cfg,{})


def test_offline_release_requires_recompile_before_real_provider_execution(configured,monkeypatch):
    requests=install(monkeypatch,'openai',[])
    from beta.providers import release_provider
    snapshot={'config':{'provider':'test'},'model_spec':None}
    with pytest.raises(ModelUnavailable,match='not frozen'):release_provider(Provider,snapshot)
    with configured() as db:assert db.get(Record,'model-budget').payload['reserved_cny']==0
    assert not requests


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


@pytest.mark.parametrize('tail',[
    [{'choices':[],'usage':{'prompt_tokens':20,'completion_tokens':100}},'[DONE]'],
    ['[DONE]'],
    [{'choices':[],'usage':{'prompt_tokens':20,'completion_tokens':100}}],
])
def test_truncated_stream_accounts_only_returned_complete_usage_without_accepting_tools(configured,monkeypatch,tail):
    from sqlalchemy import select
    requests=install(monkeypatch,'openai',[
        {'choices':[{'delta':{'tool_calls':[{'index':0,'id':'partial','function':{'name':'present','arguments':'{"ids":['}}]}}]},
        {'choices':[{'delta':{},'finish_reason':'length'}]},*tail])
    provider=Provider('test')
    provider.cfg['prices_cny_million']={'input':2,'output':8}
    events=[]
    async def run():
        async for event in provider.stream('role',[{'role':'user','content':'hi'}],[],100,10):events.append(event)
    with pytest.raises(ModelUnavailable):asyncio.run(run())
    assert len(requests)==1 and not any(e['type'] in ('tool','continuation') for e in events)
    with configured() as db:
        cost=db.scalar(select(Record).where(Record.kind=='cost'))
        if len(tail)==2:
            assert cost.payload['status']=='settled_upper_bound'
            assert cost.payload['charged_cny']==pytest.approx(.00084)
            assert db.get(Record,'model-budget').payload['reserved_cny']==pytest.approx(.00084)
        else:
            assert cost.payload['status']==('completed_reserved' if tail[-1]=='[DONE]' else 'reserved')
            assert db.get(Record,'model-budget').payload['reserved_cny']==cost.payload['reserved_cny']


def test_length_frame_usage_is_retained_and_later_text_is_not_emitted(configured,monkeypatch):
    from sqlalchemy import select
    install(monkeypatch,'openai',[
        {'usage':{'prompt_tokens':20,'completion_tokens':100},'choices':[{'delta':{},'finish_reason':'length'}]},
        {'choices':[{'delta':{'content':'must not continue'}}]},'[DONE]'])
    events=[]
    async def run():
        async for event in Provider('test').stream('role',[],[],100,10):events.append(event)
    with pytest.raises(ModelUnavailable,match='截断'):asyncio.run(run())
    assert not any(e['type']=='text' for e in events)
    with configured() as db:
        cost=db.scalar(select(Record).where(Record.kind=='cost'))
        assert cost.payload['usage']==[{'prompt_tokens':20,'completion_tokens':100}]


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
    assert records==[{'requested_model':'deepseek-flash','returned_model':'actual-model-version','response_id':'response-123'}]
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


def test_protocol_envelope_split_across_frames_is_neither_message_nor_action(configured,monkeypatch):
    from sqlalchemy import select
    requests=install(monkeypatch,'openai',[
        {'choices':[{'delta':{'content':'<｜'}}]},
        {'choices':[{'delta':{'content':'｜DSML｜｜ calls>'}}]},
        {'choices':[{'delta':{'tool_calls':[{'index':0,'id':'bad','function':{'name':'present','arguments':'{}'}}]}}]},
        {'choices':[],'usage':{'prompt_tokens':20,'completion_tokens':100}},'[DONE]'])
    events=[]
    provider=Provider('test')
    provider.cfg['prices_cny_million']={'input':2,'output':8}
    async def run():
        async for e in provider.stream('role',[],[],100,10):
            events.append(e)
    with pytest.raises(ModelUnavailable,match='envelope'):
        asyncio.run(run())
    assert len(requests)==1 and not any(e['type'] in {'tool','text','continuation'} for e in events)
    with configured() as db:
        cost=db.scalar(select(Record).where(Record.kind=='cost'))
        assert cost.payload['status']=='settled_upper_bound'


def test_ordinary_angle_brackets_remain_lossless(configured,monkeypatch):
    install(monkeypatch,'openai',[
        {'choices':[{'delta':{'content':part}}]} for part in ('2 <',' 3','<','ok>','<')
    ]+['[DONE]'])
    async def run():
        return ''.join([e['text'] async for e in Provider('test').stream('role',[],[],100,10)
                        if e['type']=='text'])
    assert asyncio.run(run())=='2 < 3<ok><'
