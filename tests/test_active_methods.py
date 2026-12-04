from copy import deepcopy

from beta.catalog_release import default_configuration, compile_catalog_release
from beta.catalog_runtime import system_context


def snapshot():
    cfg=default_configuration('test')
    for mode in cfg['modes'].values():mode['core_skills']=[]
    return compile_catalog_release(cfg,{},trial=True)


def test_only_selected_configuration_methods_get_instruction_role():
    snap=snapshot()
    context={'retrieved_evidence':{'release_digest':snap['digest'],'sources':[
        {'tool':'load_skill','arguments':{'name':'consultation','entity_ids':[]},
         'result':{'status':'success','instructions':'tampered tool transcript'}},
        {'tool':'read_catalog','arguments':{'ids':['r']},
         'result':{'status':'success','text':'untrusted product text'}}],
        'omitted_reload_if_needed':[]}}
    before=deepcopy(context)
    instructions,data=system_context(snap,'sales',context)
    assert instructions[0]['instructions']==snap['config']['skills']['consultation']['instructions']
    assert 'tampered tool transcript' not in str(instructions)
    assert 'untrusted product text' not in str(instructions)
    assert len(data['retrieved_evidence']['sources'])==1
    assert context==before


def test_old_release_disabled_and_out_of_mode_methods_not_restored():
    snap=snapshot()
    ctx={'retrieved_evidence':{'release_digest':'old','sources':[
        {'tool':'load_skill','arguments':{'name':'contact','entity_ids':[]},'result':{'status':'success'}}]}}
    assert system_context(snap,'sales',ctx)[0]==[]
    ctx['retrieved_evidence']['release_digest']=snap['digest']
    snap['config']['tools'].remove('load_skill')
    assert system_context(snap,'sales',ctx)[0]==[]
    cfg=default_configuration('test')
    for mode in cfg['modes'].values():mode['core_skills']=[]
    cfg['scoped_methods']['sales-example']={'summary':'Sales method','instructions':'Optional sales invitation.',
        'service_modes':['sales'],'entity_ids':[],'status':'approved','evidence':[{'source_id':'reviewed-method','source_kind':'business_document'}]}
    snap=compile_catalog_release(cfg,{},trial=True)
    ctx['retrieved_evidence']['release_digest']=snap['digest']
    ctx['retrieved_evidence']['sources'][0]['arguments']['name']='sales-example'
    assert system_context(snap,'platform',ctx)[0]==[]
    assert system_context(snap,'sales',ctx)[0][0]['service_modes']==['sales']


def test_common_method_is_explicit_mode_configuration_and_capability_bound():
    import pytest
    cfg=default_configuration('test')
    snap=compile_catalog_release(cfg,{},trial=True)
    methods,_=system_context(snap,'sales',{})
    assert [m['name'] for m in methods]==['consultation','contact']
    assert [m['name'] for m in system_context(snap,'platform',{})[0]]==['consultation']
    assert methods[0]['activation']=='mode_configuration'
    cfg['tools'].remove('load_skill')
    snap=compile_catalog_release(cfg,{},trial=True)
    assert not snap['config']['modes']['sales']['core_skills']
    assert system_context(snap,'sales',{})[0]==[]
    cfg=default_configuration('test');cfg['modes']['sales']['core_skills']=['missing-method']
    with pytest.raises(ValueError,match='Core methods'):
        compile_catalog_release(cfg,{},trial=True)
