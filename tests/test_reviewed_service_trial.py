"""Test the menu, typed operations and durable presentation boundary."""
import pytest

from beta.advisor_service import groups, detail_tool
from beta.advisor_delivery import GuidedPresent, visible_contracts
from beta.catalog_release import release_tool_contracts
from beta.turn_brief import tool_menu, decode_action
from beta.advisor_context import additional_pictures
from test_advisor_service import trial
from test_advisor_delivery import agent
from test_advisor_execution_receipts import env
from test_guided_delivery import records


def image(name):
    return dict(kind='material',material_id=name,image_role=name,id='i-'+name)


def caption(name):
    return dict(kind='text',fact_id=name,fact_key='introduction_copy',value=name,
                evidence=[{'source_id':'approved'}],id='t-'+name)


def test_gallery_requires_an_explicit_binding_and_summary_keeps_intervening_terms():
    bad=[caption('route'),image('overview'),image('scene'),caption('room'),image('stay')]
    assert not groups(dict(status='success',items=bad))
    assert not groups(dict(status='success',items=bad[1:]))
    items=[image('overview'),caption('route'),caption('conditional'),image('scene'),caption('view'),
           caption('next day'),image('stay'),caption('room')]
    result=groups(dict(status='success',items=items))
    assert result['share_overview']['item_ids']==[x['id'] for x in items[:-2]]
    assert result['share_overview']['fact_ids']==['route','conditional','view','next day']
    assert result['stay']['text']=='room'
    items[2]['qualifying_facts']=['extra']
    assert 'share_overview' not in groups(dict(status='success',items=items))
    assert 'share_overview' not in groups(dict(status='success',items=items[3:]+items[:2]))


@pytest.mark.parametrize('script',['Hant','Hans'])
def test_declared_preference_survives_decode_and_validation(script):
    tool=detail_tool({'enum':['zh','en']})
    data=dict(product_id='route',display_language='zh',section='scene',chinese_script=script)
    name,args,error=decode_action('show_detail',data,[tool])
    assert not error and name=='present' and GuidedPresent.model_validate(args).chinese_script==script
    for invalid in [dict(chinese_script='x'),dict(display_language='en'),dict(reasons={}),
                    dict(another_key=''),dict(more_questions=1)]:
        assert decode_action('show_detail',dict(data,**invalid),[tool])[2]['status']=='invalid_arguments'


def test_typed_reviewed_mode_leaves_text_open_but_refuses_unreviewed_photo_pair(env):
    snapshot=trial()
    cfg=snapshot['config']
    cfg['delivery_choices']['reviewed_photos_only']=True
    offered=tool_menu(visible_contracts(release_tool_contracts(snapshot),cfg,'sales',{}),cfg,{})
    specs={item['function']['name']:item['function'] for item in offered}
    assert 'material_ids' not in specs['present']['parameters']['properties']
    assert 'fields-only' in specs['present']['description']
    assert 'chinese_script' in specs['show_detail']['parameters']['properties']
    with env[0]() as db:
        executor=agent(db,snapshot)
        args=dict(kind='recommendation',ids=['route'],display_language='en',reasons={'route':'A short tour.'})
        result=executor.execute('present',dict(args,material_ids=['x']),'photo')
        assert result['reason']=='reviewed_photo_required' and not result['displayed']
        assert not records(db,'presentation')
        assert executor.execute('present',args,'text')['status']=='success'


def test_timed_suggestions_exclude_other_modes_and_photos_already_displayed_by_hash():
    row=dict(product_id='r',modes=['sales'],text={'zh':'a'},material_ids=['m'])
    snapshot={'config':{'delivery_choices':{'reviewed_photos_only':True,'sections':{'extra_one':row}}},
              'catalog':{'materials':[{'id':'m','sha256':'hash'},{'id':'duplicate','sha256':'hash'}]}}
    ctx={'active_release_id':'s','recorded_introductions':[dict(product_id='r',complete=True,release_id='s')]}
    assert additional_pictures(snapshot,{'id':'r'},ctx,'sales')['options']==[dict(section='extra_one',languages=['zh'])]
    assert not additional_pictures(snapshot,{'id':'r'},ctx,'platform')
    ctx['_displayed_media']=['duplicate']
    assert not additional_pictures(snapshot,{'id':'r'},ctx,'sales')
