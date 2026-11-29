import copy
import pytest
from beta.learning import Improvement, compile_improvement
from beta.catalog_release import compile_catalog_release, default_configuration


def proposal(**changes):
    value=dict(category='fact',title='酒店纠正',explanation='Correct recorded fact',change_type='knowledge',
        proposed_text='Corrected hotel',source_event_ids=['m'],scope=['西藏'],route_ids=['r'],
        replaces_facts={'r':['f']},uncertainties=[],validation_variants=[
            {'kind':'paraphrase','turns':['Which hotel?'],'rubric':'Correct fact'},
            {'kind':'counterexample','turns':['Another route?'],'rubric':'Do not transfer fact'}])
    return Improvement(**{**value,**changes})


def base():
    e={'source_id':'original','source_kind':'business_document'}
    return compile_catalog_release(default_configuration('c'),{'entities':[{
        'id':'r','kind':'route','names':{'zh':'西藏线路'},'source_version':'v1','status':'approved',
        'evidence':[e],'facts':[{'id':'f','key':'hotel','value':'Old hotel','evidence':[e],
                               'status':'approved','audience':'customer'}]}]})


def test_correction_isolated_scoped_and_trial_only():
    source=base();before=copy.deepcopy(source)
    result=compile_improvement(source,proposal(),'annotation','candidate')
    assert source==before
    assert result['trial_only']
    fact=result['catalog']['entities'][0]['facts'][0]
    assert fact['key']=='hotel' and fact['value']=='Corrected hotel'
    assert fact['scope']['product_ids']==['r']
    assert result['digest']!=source['digest']


def test_wrong_scope_uncertain_and_case_are_not_silently_published():
    for p in (proposal(route_ids=['other']),proposal(uncertainties=['needs confirmation']),proposal(change_type='case')):
        with pytest.raises(ValueError):compile_improvement(base(),p,'a','c')


def test_method_changes_skill_not_product():
    source=base()
    result=compile_improvement(source,proposal(category='communication',change_type='skill',route_ids=[],replaces_facts={}), 'a','c')
    assert result['catalog']==source['catalog']
    assert 'candidate_c' in result['config']['skills']


def test_scoped_case_loads_only_for_selected_entities_and_cannot_publish():
    from beta.catalog_actions import read_call
    source=base()
    result=compile_improvement(source,proposal(change_type='case',replaces_facts={},category='communication'),'a','c')
    assert result['catalog']==source['catalog']
    assert read_call(result,'load_skill',{'name':'candidate_c','entity_ids':['r']})['status']=='success'
    assert read_call(result,'load_skill',{'name':'candidate_c','entity_ids':['other']})['status']=='not_applicable'
    assert read_call(result,'load_skill',{'name':'candidate_c'})['status']=='not_applicable'
    with pytest.raises(ValueError,match='Unreviewed method'):
        compile_catalog_release(result['config'],result['catalog'])
    cfg=copy.deepcopy(result['config']);cfg['tools'].remove('load_skill')
    disabled=compile_catalog_release(cfg,result['catalog'],trial=True)
    assert disabled['config']['scoped_methods']=={}
    assert read_call(disabled,'load_skill',{'name':'candidate_c','entity_ids':['r']})['status']=='not_applicable'
