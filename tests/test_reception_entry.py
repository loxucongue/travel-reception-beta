from copy import deepcopy
from types import SimpleNamespace

import pytest

from beta.advisor_context import conversation_focus, product_references
from beta.catalog import Catalog
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.reception_entry import entry_fields, with_entry
from test_catalog_execution import context, execute
from test_introduction import catalog


def snapshot():
    graph=catalog()
    cfg=default_configuration('test')
    mode=cfg['modes']['platform']
    mode['markets']={'fixture':dict(name='Market',guidance='Use local tone',source='test')}
    cfg['entry_points']={'inbox':dict(name='Portal',mode='platform',market='fixture',
       products=['r'],labels=['3~4月｜登山 11日'],source='test')}
    return compile_catalog_release(cfg,graph,trial=True)


def test_entry_lookup_has_no_semantic_side_effects():
    snap=snapshot()
    with pytest.raises(ValueError):
        entry_fields(snap,'platform','','inbox')
    with pytest.raises(ValueError):
        entry_fields(snap,'sales','fixture','inbox')
    entry=entry_fields(snap,'platform','fixture','inbox')
    row=SimpleNamespace(id='guest',payload={'role':'user','content':'Hello'})
    ctx=dict(**entry,conversation_focus=conversation_focus([row]),trip={})
    original=deepcopy(ctx)
    hinted=with_entry(snap,'platform',ctx)
    assert product_references(snap,hinted)=={'r':['entry_reference_only']}
    assert original==ctx and hinted['trip']=={}
    for update in ({'method_entity_ids':['other']},{'trip':{'discussing_routes':['other']}},
                   {'conversation_focus':conversation_focus([row],timed=True)},
                   {'current_turn_actions':[{'tool':'quote'}]}):
        assert 'entry_candidates' not in with_entry(snap,'platform',{**ctx,**update})
    ctx.pop('entry_id')
    for text,found in [('3~4月|登山11日',True),('不要3~4月|登山11日',False),
                       ('3~4月｜登山 11日\n2人',True),('11日',False)]:
        row.payload['content']=text
        ctx['conversation_focus']=conversation_focus([row])
        assert ('entry_candidates' in with_entry(snap,'platform',ctx))==found


def test_out_of_scope_records_cannot_publish():
    snap=snapshot()
    for override in [{'short_intro_slots':{'r':[0,4]}},
            {'short_intro_slots':{'r':[0,0]}},
            {'followup_topics':{'r':[dict(topic_id='id',when='ask',angle='a',fact_ids=['other'])]}},
            {'entry_points':{'bad':dict(name='bad',mode='platform',products=['wrong'],source='t')}}]:
        with pytest.raises(ValueError):
            compile_catalog_release({**snap['config'],**override},snap['catalog'],trial=True)


def test_switch_preserves_unseen_slots_and_never_advances_trip(context):
    graph=catalog()
    original=graph['introductions'][0]
    graph['entities'].append({**deepcopy(graph['entities'][0]),'id':'second'})
    targets=deepcopy(original)
    targets.update(id='later',product_id='second')
    targets['items'].insert(1,{'id':'middle','kind':'fact','reference_id':'a'})
    graph['introductions'].append(targets)
    context[1]['catalog']=Catalog.model_validate(graph).model_dump(mode='json')
    # Sparse receipt arithmetic independently of compilation's text + image rule.
    context[1]['config']['short_intro_slots']={'second':[0,2]}
    switch=dict(kind='introduction',ids=['second'],introduction_variant='switch')
    assert execute(context,'present',switch,'before')['status']=='not_applicable'
    execute(context,'present',dict(kind='introduction',ids=['r']),'original')
    part=execute(context,'present',switch,'change')
    assert part['shown_indices']==[0,2] and not part['complete'] and part['next_item_index']==1
    again=execute(context,'present',switch,'duplicate')
    assert again['already_presented'] and not again['complete']
    rest=execute(context,'present',dict(kind='introduction',ids=['second']),'remaining')
    assert rest['shown_indices']==[1] and rest['complete'] and rest['next_item_index']==3
    assert execute(context,'present',switch,'last')['already_presented']


def test_grouped_guest_turn_keeps_the_button_before_a_separate_headcount():
    snap=snapshot()
    def event(i,role,text):
        return SimpleNamespace(id=str(i),payload=dict(role=role,content=text))
    messages=[event(i,'user','3~4月｜登山 11日') for i in range(4)]
    count=event(4,'user','2人')
    def check(events, **kwargs):
        context=dict(market='fixture',conversation_focus=conversation_focus(events),**kwargs)
        return with_entry(snap,'platform',context).get('entry_candidates',{})
    assert check([*messages,count])['ids']==['r']
    assert not check([*messages,event(5,'assistant','我在'),count])
    assert check([event(6,'user','你好'),count],entry_id='inbox')['basis']=='rehearsal_entry'
    assert not check([*messages,event(7,'assistant','我在'),event(8,'user','你好'),count],entry_id='inbox')
