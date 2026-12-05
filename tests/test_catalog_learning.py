import copy
import pytest
from beta.learning import Improvement, compile_improvement
from beta.learning import improvement_review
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


def test_repeated_method_revision_has_one_active_method_and_preserves_history():
    from beta.catalog_actions import read_call
    p=proposal(category='communication',change_type='skill',route_ids=[],replaces_facts={})
    source=compile_improvement(base(),p,'a','one',mode='sales')
    for old,new in [('one','two'),('two','three')]:
        before=copy.deepcopy(source)
        update=p.model_copy(update={'replaces_methods':['candidate_'+old]})
        result=compile_improvement(source,update,'a',new,mode='sales')
        assert source==before
        assert sum(m['status']!='retired' for m in result['config']['scoped_methods'].values())==1
        assert read_call(result,'load_skill',{'name':'candidate_'+old},mode='sales')['status']!='success'
        assert improvement_review(source,update,mode='sales')['method_changes']['replaced']
        source=result
    retired=compile_improvement(source,p.model_copy(update={'replaces_methods':['candidate_three'],'method_operation':'retire'}),'a','four',mode='sales')
    assert all(m['status']=='retired' for m in retired['config']['scoped_methods'].values())
    assert 'candidate_four' not in retired['config']['scoped_methods']


def test_method_replacement_cannot_cross_mode_or_product_scope():
    p=proposal(category='communication',change_type='case',replaces_facts={})
    source=compile_improvement(base(),p,'a','one',mode='sales')
    for update,mode in [({'replaces_methods':['missing']},'sales'),
                        ({'replaces_methods':['candidate_one']},'platform'),
                        ({'replaces_methods':['candidate_one'],'route_ids':[]},'sales'),
                        ({'method_operation':'retire'},'sales')]:
        with pytest.raises(ValueError):
            compile_improvement(source,p.model_copy(update=update),'a','two',mode=mode)


def test_correction_isolated_scoped_and_trial_only():
    source=base();before=copy.deepcopy(source)
    result=compile_improvement(source,proposal(),'annotation','candidate',mode='sales')
    assert source==before
    assert result['trial_only']
    fact=result['catalog']['entities'][0]['facts'][0]
    assert fact['key']=='hotel' and fact['value']=='Corrected hotel'
    assert fact['scope']['product_ids']==['r']
    assert result['digest']!=source['digest']


def test_wrong_scope_uncertain_and_case_are_not_silently_published():
    for p in (proposal(route_ids=['other']),proposal(uncertainties=['needs confirmation']),proposal(change_type='case')):
        with pytest.raises(ValueError):compile_improvement(base(),p,'a','c',mode='sales')


def test_method_changes_skill_not_product():
    source=base()
    result=compile_improvement(source,proposal(category='communication',change_type='skill',route_ids=[],replaces_facts={}), 'a','c',mode='sales')
    assert result['catalog']==source['catalog']
    assert result['config']['scoped_methods']['candidate_c']['service_modes']==['sales']
    assert result['config']['skills']==source['config']['skills']


@pytest.mark.parametrize('category', ['retrieval', 'planning'])
def test_retrieval_and_planning_methods_preserve_facts_and_mode(category):
    source=base()
    p=proposal(category=category,change_type='skill',route_ids=[],replaces_facts={})
    result=compile_improvement(source,p,'annotation','method',mode='platform')
    assert result['catalog']==source['catalog']
    assert result['config']['scoped_methods']['candidate_method']['service_modes']==['platform']
    assert improvement_review(source,p,mode='platform')['category']==category


@pytest.mark.parametrize('category,change', [('retrieval','knowledge'),('communication','knowledge'),
    ('context','case'),('execution','knowledge'),('display','skill'),('display','case')])
def test_code_defects_cannot_rewrite_correct_facts_or_methods(category,change):
    with pytest.raises(ValueError):
        proposal(category=category,change_type=change,replaces_facts={})
    # model_copy is used by internal callers and does not run pydantic validation.
    invalid=proposal().model_copy(update={'category':category,'change_type':change,'replaces_facts':{}})
    with pytest.raises(ValueError):compile_improvement(base(),invalid,'a','c',mode='sales')


def test_annotation_method_is_available_only_in_frozen_service_mode():
    from beta.catalog_actions import read_call
    from beta.catalog_runtime import prompt
    p=proposal(category='communication',change_type='skill',route_ids=[],replaces_facts={})
    result=compile_improvement(base(),p,'a','c',mode='platform')
    args={'name':'candidate_c'}
    assert read_call(result,'load_skill',args,mode='platform')['status']=='success'
    assert read_call(result,'load_skill',args,mode='sales')['status']=='not_applicable'
    assert read_call(result,'load_skill',args)['status']=='not_applicable'
    assert 'candidate_c' in prompt(result,'platform')
    assert 'candidate_c' not in prompt(result,'sales')
    view=improvement_review(base(),p,mode='platform')
    assert list(view['service_modes'])==['platform']
    assert view['operation']=='add_scoped_method'
    with pytest.raises(ValueError,match='Unknown annotation service mode'):
        compile_improvement(base(),p,'a','c',mode='invented')


def test_method_requires_both_product_and_mode_and_rejects_unknown_mode():
    from beta.catalog_actions import read_call
    p=proposal(category='communication',change_type='case',replaces_facts={})
    result=compile_improvement(base(),p,'a','c',mode='sales')
    assert read_call(result,'load_skill',{'name':'candidate_c','entity_ids':['r']},mode='sales')['status']=='success'
    assert read_call(result,'load_skill',{'name':'candidate_c','entity_ids':['r']},mode='platform')['status']=='not_applicable'
    assert read_call(result,'load_skill',{'name':'candidate_c'},mode='sales')['status']=='not_applicable'
    cfg=copy.deepcopy(result['config'])
    cfg['scoped_methods']['candidate_c']['service_modes']=['invented']
    with pytest.raises(ValueError,match='unknown service mode'):
        compile_catalog_release(cfg,result['catalog'],trial=True)


def test_nonblocking_observations_do_not_replace_unresolved_evidence():
    p=proposal(review_notes=['Observe whether guests find the explanation useful'])
    assert compile_improvement(base(),p,'a','c',mode='sales')['trial_only']
    with pytest.raises(ValueError,match='uncertainties'):
        compile_improvement(base(),proposal(review_notes=p.review_notes,uncertainties=['Supplier has not confirmed the corrected hotel']),'a','c',mode='sales')


def test_review_shows_whole_replacement_not_only_claimed_improvement():
    source=base();fact=source['catalog']['entities'][0]['facts'][0]
    fact['value']='Hotel A; breakfast; transfers; admission tickets'
    before=copy.deepcopy(source)
    view=improvement_review(source,proposal(proposed_text='Hotel B'),mode='sales')
    assert view['products'][0]['replaced_facts'][0]['value']==fact['value']
    assert view['proposed_text']=='Hotel B'
    assert view['operation']=='replace_selected_facts'
    assert source==before


def test_learning_preserves_dates_and_service_scope():
    from beta.catalog_service import CatalogService
    from datetime import date
    source=base();f=source['catalog']['entities'][0]['facts'][0]
    f.update(valid_from='2027-03-01',valid_until='2027-04-30')
    f['scope']['service_modes']=['sales']
    before=copy.deepcopy(source)
    result=compile_improvement(source,proposal(),'a','c',mode='sales')
    corrected=result['catalog']['entities'][0]['facts'][0]
    assert corrected['valid_from']=='2027-03-01' and corrected['valid_until']=='2027-04-30'
    assert corrected['scope']['service_modes']==['sales']
    assert source==before
    assert CatalogService(result['catalog'],date(2027,3,15),mode='sales').read(['r'])['items'][0]['facts'][0]['value']=='Corrected hotel'
    assert not CatalogService(result['catalog'],date(2027,5,1),mode='sales').read(['r'])['items'][0]['facts']
    assert not CatalogService(result['catalog'],date(2027,3,15),mode='platform').read(['r'])['items'][0]['facts']


@pytest.mark.parametrize('field,value',[('audience','internal'),('status','imported'),('status','retired')])
def test_learning_does_not_turn_nonpublic_fact_into_public_candidate(field,value):
    source=base();source['catalog']['entities'][0]['facts'][0][field]=value
    before=copy.deepcopy(source)
    with pytest.raises(ValueError,match='explicit data review'):
        compile_improvement(source,proposal(),'a','c',mode='sales')
    assert source==before


def test_learning_does_not_merge_distinct_seasonal_conditions():
    source=base();facts=source['catalog']['entities'][0]['facts']
    facts[0]['valid_until']='2027-04-30'
    second=copy.deepcopy(facts[0]);second.update(id='f2',valid_until='2027-10-31')
    facts.append(second)
    with pytest.raises(ValueError,match='different applicability'):
        compile_improvement(source,proposal(replaces_facts={'r':['f','f2']}),'a','c',mode='sales')


def test_scoped_case_loads_only_for_selected_entities_and_cannot_publish():
    from beta.catalog_actions import read_call
    source=base()
    result=compile_improvement(source,proposal(change_type='case',replaces_facts={},category='communication'),'a','c',mode='sales')
    assert result['catalog']==source['catalog']
    assert read_call(result,'load_skill',{'name':'candidate_c','entity_ids':['r']},mode='sales')['status']=='success'
    assert read_call(result,'load_skill',{'name':'candidate_c','entity_ids':['other']})['status']=='not_applicable'
    assert read_call(result,'load_skill',{'name':'candidate_c'})['status']=='not_applicable'
    with pytest.raises(ValueError,match='Unreviewed method'):
        compile_catalog_release(result['config'],result['catalog'])
    cfg=copy.deepcopy(result['config']);cfg['tools'].remove('load_skill')
    disabled=compile_catalog_release(cfg,result['catalog'],trial=True)
    assert disabled['config']['scoped_methods']=={}
    assert read_call(disabled,'load_skill',{'name':'candidate_c','entity_ids':['r']})['status']=='not_applicable'
