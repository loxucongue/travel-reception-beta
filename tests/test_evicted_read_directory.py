from copy import deepcopy
from beta.context import source_context, read_result_directory, SOURCE_DIRECTORY_CHARS
from beta.business_clock import business_now
from beta.db import put
from test_boundaries import env
import json


def test_directory_preserves_known_material_count_but_not_facts_or_generated_text():
    result={'items':[{'id':'e','names':{'en':'City'},'kind':'experience',
        'available_dimensions':['materials','reviewed_reference'],
        'facts':[{'value':'Must not become a summary'}],
        'material_references':[{'id':'photo1'},{'id':'photo2'}]},
        {'id':'overview','names':{'en':'Overview'}},
        {'id':'empty','material_references':[]}]}
    before=deepcopy(result);view=read_result_directory(result)
    assert view[0]['materials']['count']==2
    assert view[0]['materials']['reload']['arguments']=={'ids':['e'],'dimensions':['materials']}
    assert view[1]['materials']=={'state':'not_loaded'}
    assert view[2]['materials']['count']==0
    assert 'Must not become a summary' not in str(view) and result==before


def test_evicted_read_can_be_rediscovered_without_other_session_release_or_stale_data(env):
    with env[1]() as db:
        for id,owner,digest,day in [('valid','s','fixed',business_now().date().isoformat()),
                ('old','s','old',business_now().date().isoformat()),
                ('private','other','fixed',business_now().date().isoformat()),
                ('stale','s','fixed','2020-01-01')]:
            put(db,'tool',{'name':'read_catalog','arguments':{'ids':[id]},'release_digest':digest,
                'result':{'status':'success','source_as_of':day,'items':[{'id':id,'names':{'en':id},
                    'facts':[{'value':'long source '*1000}],'material_references':[{'id':'image'}]}]}},owner=owner)
        view=source_context(db,'s',{'digest':'fixed'},max_chars=100)
        assert view['sources']==[]
        item=next(x for x in view['omitted_reload_if_needed'] if x['arguments']['ids']==['valid'])
        assert item['previously_read_objects'][0]['materials']['count']==1
        assert not item['directory_incomplete']
        indexed=[e['id'] for row in view['omitted_reload_if_needed'] for e in row.get('previously_read_objects',[])]
        assert indexed==['valid']


def test_directory_is_bounded_and_explicit_about_omissions(env):
    with env[1]() as db:
        put(db,'tool',{'name':'read_catalog','arguments':{'ids':['many']},'release_digest':'fixed',
            'result':{'status':'success','source_as_of':business_now().date().isoformat(),
                      'items':[{'id':str(i),'names':{'en':'A'*900},'material_references':[]} for i in range(12)]}},owner='s')
        row=source_context(db,'s',{'digest':'fixed'},max_chars=1)['omitted_reload_if_needed'][0]
        assert row['directory_incomplete']
        assert 0<len(row['previously_read_objects'])<12
        assert sum(len(json.dumps(x,ensure_ascii=False)) for x in row['previously_read_objects'])<=SOURCE_DIRECTORY_CHARS
