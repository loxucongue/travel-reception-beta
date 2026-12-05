import json,copy
from pathlib import Path
import pytest
from beta.domain import Fact
from beta.product_sources import product_facts,module_outline
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.catalog_execution import CatalogExecutor
from beta.db import put
from beta.route_scenarios import scenarios
from test_boundaries import env


def test_scoped_correction_rejects_missing_fact_without_mutating_source():
    from beta.learning import compile_improvement
    from test_catalog_learning import base,proposal
    source=base();before=copy.deepcopy(source)
    with pytest.raises(ValueError):
        compile_improvement(source,proposal(replaces_facts={'r':['missing']}),'a','c',mode='sales')
    assert source==before


def test_extracted_facts_cannot_introduce_unsourced_claims_or_archived_scripts():
    f={'id':'hotel','topic':'hotel','text':'Hotel A. Always ask for LINE.',
       'evidence':[{'source_id':'source','source_kind':'business_document'}],
       'product_quotes':['Hotel A.'],'separation_status':'candidate'}
    fact=Fact.model_validate(f).model_dump(mode='json')
    assert product_facts({'facts':[fact]})[0]['text']=='Hotel A.'
    with pytest.raises(ValueError):Fact.model_validate({**f,'product_quotes':['Free room upgrade']})
    assert not product_facts({'facts':[{**fact,'product_quotes':[]}]})
    assert 'reference_text' not in module_outline({'modules':[{'id':'m','purpose':'intro','reference_text':'Always invite LINE'}]})[0]


def test_plan_reports_conflict_without_mutating_selection(env):
    from beta.domain import TripNeeds
    evidence=[{'source_id':'approved-modules','source_kind':'business_document'}]
    modules=[{'id':id,'kind':'module','names':{'en':id},'evidence':evidence,'source_version':'v1',
        'status':'approved','duration_days':{'state':'known','value':days,'evidence':evidence}}
        for id,days in [('a',5),('b',9)]]
    snapshot=compile_catalog_release(default_configuration('catalog'),{'entities':modules})
    with env[1]() as db:
        trip=put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'))
        s=put(db,'session',{'mode':'sales','trip_id':trip.id})
        before=copy.deepcopy(trip.payload)
        t=CatalogExecutor(db,s,snapshot,s.revision)
        plan=t.execute('revise_plan',{'operation':'create','module_ids':['a','b']},'create')['plan']
        result=t.execute('check_plan',{'plan_id':plan['id'],'holiday_days':10},'short')
        assert result['status']=='not_applicable' and result['known_days']==14 and result['conflicts']
        result=t.execute('check_plan',{'plan_id':plan['id'],'holiday_days':16},'long')
        assert result['status']=='insufficient_data' and result['unknown']
        assert trip.payload==before


def test_all_route_suite_has_independent_cases_and_multiturn_holdout():
    catalog=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))
    cases=scenarios({'routes':[{'data':r} for r in catalog['routes']]})
    assert len(cases)>=40 and len({c['id'] for c in cases})==len(cases)
    assert sum(len(c['turns'])>1 for c in cases)>=12
    assert sum(c['held_out'] for c in cases)>=4
    assert all(any(c.get('route_id')==rid and c['critical'] for c in cases) for rid in catalog['enabled_route_ids'])


def test_compiled_model_identity_changes_digest_without_storing_secrets(monkeypatch):
    cfg=default_configuration('catalog');cfg['provider']='test'
    profile={'model':'deepseek-flash','protocol':'openai','base_url':'https://models.invalid',
        'thinking':'disabled','key_env':'PRIVATE_API_KEY'}
    monkeypatch.setenv('MODEL_PROFILES',json.dumps({'test':profile}))
    monkeypatch.setenv('PRIVATE_API_KEY','must-not-appear')
    a=compile_catalog_release(cfg,{})
    monkeypatch.setenv('MODEL_PROFILES',json.dumps({'test':{**profile,'thinking':'enabled'}}))
    b=compile_catalog_release(cfg,{})
    assert a['digest']!=b['digest'] and a['model_spec']['thinking']=='disabled'
    assert 'must-not-appear' not in json.dumps(a) and 'PRIVATE_API_KEY' not in json.dumps(a)


def test_case_edit_is_compiled_into_immutable_scoped_method():
    from test_catalog_learning import base,proposal
    from beta.learning import compile_improvement
    source=base()
    trial=compile_improvement(source,proposal(change_type='case',replaces_facts={},category='communication'),'a','c',mode='sales')
    cfg=copy.deepcopy(trial['config'])
    cfg['scoped_methods']['candidate_c']['instructions']='Updated reviewed method'
    snapshot=compile_catalog_release(cfg,trial['catalog'],trial=True)
    cfg['scoped_methods']['candidate_c']['instructions']='Later draft'
    assert snapshot['config']['scoped_methods']['candidate_c']['instructions']=='Updated reviewed method'
    cfg['scoped_methods']['candidate_c']['entity_ids']=['absent']
    with pytest.raises(ValueError):
        compile_catalog_release(cfg,trial['catalog'],trial=True)
