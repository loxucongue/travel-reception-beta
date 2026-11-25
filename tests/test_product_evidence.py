import json,copy
from pathlib import Path
import pytest
from beta.domain import Fact
from beta.product_sources import product_facts,module_outline
from beta.config import compile_release,seed_config
from beta.tools import Tools
from beta.db import put
from beta.route_scenarios import scenarios
from test_boundaries import env


def test_scoped_correction_replaces_old_evidence_only_in_new_version():
    catalog=json.loads(Path('seed/catalog-separated.json').read_text(encoding='utf8'))
    route=catalog['routes'][0];rid=route['id'];fid=route['facts'][0]['id']
    cfg=seed_config();cfg.update(route_ids=['route'],destinations=route['destinations'],knowledge_ids=['correction'])
    item={'id':'correction','data':{'status':'approved','source':'annotation:reviewed','content':'Corrected fact',
          'destinations':route['destinations'],'route_ids':[rid],'replaces_facts':{rid:[fid]}}}
    original=copy.deepcopy(route)
    result=compile_release(cfg,[item],[{'id':'route','data':route}],trial=True)
    assert route==original
    assert result['routes'][0]['data']['facts'][0]['status']=='retired'
    assert fid not in {f['id'] for f in product_facts(result['routes'][0]['data'])}
    invalid=copy.deepcopy(item);invalid['data']['replaces_facts']={rid:['missing']}
    with pytest.raises(ValueError,match='Missing'):compile_release(cfg,[invalid],[{'id':'route','data':route}],trial=True)
    other=copy.deepcopy(item);other['id']='other';cfg['knowledge_ids'].append('other')
    with pytest.raises(ValueError,match='conflicting'):compile_release(cfg,[item,other],[{'id':'route','data':route}],trial=True)


def test_extracted_facts_cannot_introduce_unsourced_claims_or_archived_scripts():
    f={'id':'hotel','topic':'hotel','text':'Hotel A. Always ask for LINE.',
       'evidence':[{'source_id':'source','source_kind':'business_document'}],
       'product_quotes':['Hotel A.'],'separation_status':'candidate'}
    fact=Fact.model_validate(f).model_dump(mode='json')
    assert product_facts({'facts':[fact]})[0]['text']=='Hotel A.'
    with pytest.raises(ValueError):Fact.model_validate({**f,'product_quotes':['Free room upgrade']})
    assert not product_facts({'facts':[{**fact,'product_quotes':[]}]})
    assert 'reference_text' not in module_outline({'modules':[{'id':'m','purpose':'intro','reference_text':'Always invite LINE'}]})[0]


def test_route_planning_reports_conflict_without_mutating_selection(env):
    catalog=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))
    routes=[{'id':r['id'],'data':r} for r in catalog['routes'] if r['id'] in ('beijing_micro_5d','peach_9d_2027')]
    cfg=seed_config();cfg['route_ids']=[r['id'] for r in routes];cfg['destinations']=['北京','西藏']
    snapshot=compile_release(cfg,[],routes,trial=True)
    with env[1]() as db:
        s=put(db,'session',{'mode':'zh_sales','selected_route':'beijing_micro_5d'})
        t=Tools(db,s,snapshot)
        args={'route_ids':['beijing_micro_5d','peach_9d_2027'],'days':10}
        result=t.execute('plan_routes',args,'short-holiday')
        assert result['data']['status']=='constraint_conflict'
        assert result['data']['known_route_days']==14 and result['data']['conflicts']
        result=t.execute('plan_routes',{**args,'days':16},'long-holiday')
        assert result['data']['status']=='reference_pending_transport' and result['data']['unconfirmed']
        assert s.payload['selected_route']=='beijing_micro_5d'


def test_all_route_suite_has_independent_cases_and_multiturn_holdout():
    catalog=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))
    cases=scenarios({'routes':[{'data':r} for r in catalog['routes']]})
    assert len(cases)>=40 and len({c['id'] for c in cases})==len(cases)
    assert sum(len(c['turns'])>1 for c in cases)>=12
    assert sum(c['held_out'] for c in cases)>=4
    assert all(any(c.get('route_id')==rid and c['critical'] for c in cases) for rid in catalog['enabled_route_ids'])


def test_compiled_model_identity_changes_digest_without_storing_secrets(monkeypatch):
    cfg=seed_config();cfg['provider']='test'
    profile={'model':'model-A','protocol':'openai','base_url':'https://models.invalid',
        'thinking':'disabled','key_env':'PRIVATE_API_KEY'}
    monkeypatch.setenv('MODEL_PROFILES',json.dumps({'test':profile}))
    monkeypatch.setenv('PRIVATE_API_KEY','must-not-appear')
    a=compile_release(cfg,[])
    monkeypatch.setenv('MODEL_PROFILES',json.dumps({'test':{**profile,'thinking':'enabled'}}))
    b=compile_release(cfg,[])
    assert a['digest']!=b['digest'] and a['model_spec']['thinking']=='disabled'
    assert 'must-not-appear' not in json.dumps(a) and 'PRIVATE_API_KEY' not in json.dumps(a)


def test_case_edit_is_compiled_from_canonical_record_not_archived_embedded_copy():
    catalog=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))
    route=copy.deepcopy(catalog['routes'][0]);case=copy.deepcopy(route['scenarios'][0])
    case.update(id='scoped-case',reference_answer='Updated business answer')
    route['scenario_ids']=['scoped-case']
    cfg=seed_config();cfg['destinations']=route['destinations'];cfg['route_ids']=['r']
    with pytest.raises(ValueError,match='Scenario references'):
        compile_release(cfg,[],[{'id':'r','data':route}],scenarios=[],trial=True)
    snapshot=compile_release(cfg,[],[{'id':'r','data':route}],scenarios=[{'id':'case-record','data':case}],trial=True)
    case['reference_answer']='Later draft'
    assert snapshot['routes'][0]['data']['scenarios'][0]['reference_answer']=='Updated business answer'
    assert len(snapshot['routes'][0]['data']['scenarios'])==1
