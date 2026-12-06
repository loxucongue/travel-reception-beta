from copy import deepcopy
import pytest
from test_catalog_learning import base,proposal
from beta.catalog_release import compile_catalog_release
from beta.catalog_actions import read_call
from beta.catalog_runtime import system_context,prompt
from beta.learning import compile_improvement


def change(**kwargs):
    return proposal(category='communication',change_type='skill',route_ids=[],replaces_facts={},
                    replaces_methods=['consultation'],proposed_text='Offer useful guidance before the next question.',**kwargs)


def test_base_replacement_is_active_once_and_other_mode_stays_unchanged():
    original=base();before=deepcopy(original)
    result=compile_improvement(original,change(),'a','first',mode='sales')
    assert original==before and result['catalog']==original['catalog']
    assert result['config']['skills']==original['config']['skills']
    assert read_call(result,'load_skill',{'name':'consultation'},mode='sales')['instructions']==change().proposed_text
    assert read_call(result,'load_skill',{'name':'consultation'},mode='platform')['instructions']==original['config']['skills']['consultation']['instructions']
    cached={'retrieved_evidence':{'release_digest':result['digest'],'sources':[
        {'tool':'load_skill','arguments':{'name':'candidate_first'},'result':{'status':'success','instructions':'stale'}}]}}
    methods,_=system_context(result,'sales',cached)
    assert sum(m['method_id']=='candidate_first' for m in methods)==1
    assert 'stale' not in str(methods)
    assert 'candidate_first' not in prompt(result,'platform')
    with pytest.raises(ValueError,match='Unreviewed method'):
        compile_catalog_release(result['config'],result['catalog'])


def test_repeated_edits_retire_only_mode_override_and_retirement_restores_base():
    original=base();one=compile_improvement(original,change(),'a','first',mode='sales')
    p=change().model_copy(update={'replaces_methods':['candidate_first'],'proposed_text':'Revised method'})
    two=compile_improvement(one,p,'a','second',mode='sales')
    assert two['config']['scoped_methods']['candidate_first']['status']=='retired'
    assert read_call(two,'load_skill',{'name':'consultation'},mode='sales')['instructions']=='Revised method'
    retire=p.model_copy(update={'replaces_methods':['candidate_second'],'method_operation':'retire'})
    restored=compile_improvement(two,retire,'a','third',mode='sales')
    assert read_call(restored,'load_skill',{'name':'consultation'},mode='sales')['instructions']==original['config']['skills']['consultation']['instructions']
    with pytest.raises(ValueError,match='existing mode-specific'):
        compile_improvement(one,change(),'a','duplicate',mode='sales')


def test_disabled_capability_removes_replacement_and_conflicting_overrides_fail():
    original=base();result=compile_improvement(original,change(),'a','one',mode='sales')
    cfg=deepcopy(result['config']);cfg['tools'].remove('load_skill')
    disabled=compile_catalog_release(cfg,result['catalog'],trial=True)
    assert not disabled['config']['skills'] and not disabled['config']['scoped_methods']
    cfg=deepcopy(result['config']);cfg['scoped_methods']['duplicate']=deepcopy(cfg['scoped_methods']['candidate_one'])
    with pytest.raises(ValueError,match='Multiple active replacements'):
        compile_catalog_release(cfg,result['catalog'],trial=True)
    p=change().model_copy(update={'route_ids':['r']})
    with pytest.raises(ValueError):compile_improvement(original,p,'a','c',mode='sales')
    with pytest.raises(ValueError):compile_improvement(original,change(method_operation='retire'),'a','c',mode='sales')


def test_tool_activation_uses_mode_override_and_current_permission():
    from test_scoped_rules import rule
    original=base()
    p=change().model_copy(update={'replaces_methods':['planning']})
    result=compile_improvement(original,p,'a','tool-method',mode='sales')
    ctx={'current_turn_actions':[{'tool':'check_plan','arguments':{}}],
         'retrieved_evidence':{'release_digest':result['digest'],'sources':[],
                               'successful_tools':['calculate_dates']}}
    methods,_=system_context(result,'sales',ctx)
    assert next(m for m in methods if m['name']=='planning')['instructions']==p.proposed_text
    methods,_=system_context(result,'platform',ctx)
    assert next(m for m in methods if m['name']=='planning')['instructions']==original['config']['skills']['planning']['instructions']
    graph=deepcopy(result['catalog'])
    graph['rules'].append(rule(key='tool:load_skill',kind='permission',value=False,
                              scope={'service_modes':['sales']}).model_dump(mode='json'))
    denied=compile_catalog_release(result['config'],graph,trial=True)
    ctx['retrieved_evidence']['release_digest']=denied['digest']
    assert not system_context(denied,'sales',ctx)[0]
