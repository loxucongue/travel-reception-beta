from beta.context import source_context
from beta.db import put
from test_boundaries import env


def test_source_cache_keeps_evidence_not_assistant_or_failed_tools(env):
    with env[1]() as db:
        put(db,'message',{'role':'assistant','content':'invented hotel'},owner='s')
        put(db,'tool',{'name':'read_catalog','arguments':{'route_id':'a','section':'facts'},'release_digest':'fixed','result':{'status':'success','text':'source hotel','source':'v1'}},owner='s')
        put(db,'tool',{'name':'read_catalog','arguments':{'route_id':'a','section':'facts'},'result':{'status':'blocked','reason':'missing'}},owner='s')
        put(db,'tool',{'name':'update_trip','arguments':{},'result':{'status':'ok','data':{'value':6}}},owner='s')
        put(db,'tool',{'name':'read_catalog','arguments':{},'result':{'status':'ok','data':{'text':'other customer'}}},owner='other')
        result=source_context(db,'s',{'digest':'fixed'})
        assert result['release_digest']=='fixed' and len(result['sources'])==1
        assert result['sources'][0]['result']['text']=='source hotel'
        assert not result['omitted_reload_if_needed']
        small=source_context(db,'s',{'digest':'fixed'},max_chars=10)
        assert not small['sources'] and small['omitted_reload_if_needed']


def test_cache_never_reuses_other_release_and_omits_whole_results(env):
    with env[1]() as db:
        put(db,'tool',{'name':'read_catalog','arguments':{'ids':['a']},'release_digest':'old',
            'result':{'status':'success','text':'outdated price'}},owner='s')
        put(db,'tool',{'name':'read_catalog','arguments':{'ids':['b']},'release_digest':'fixed',
            'result':{'status':'success','text':'x'*1000}},owner='s')
        result=source_context(db,'s',{'digest':'fixed'},max_chars=200)
        assert not result['sources']
        assert result['omitted_reload_if_needed']==[{'tool':'read_catalog','arguments':{'ids':['b']}}]


def test_loaded_method_survives_newer_large_reads_with_bounded_evidence(env):
    """A loaded method must not disappear simply because product tables are newer."""
    with env[1]() as db:
        put(db,'tool',{'name':'load_skill','arguments':{'name':'discovery'},
            'release_digest':'fixed','result':{'status':'success','instructions':'Compare grounded alternatives.'}},owner='s')
        put(db,'tool',{'name':'read_catalog','arguments':{'ids':['old-route']},
            'release_digest':'fixed','result':{'status':'success','text':'large table '*1000}},owner='s')
        put(db,'tool',{'name':'quote','arguments':{'product_id':'current','party_size':4},
            'release_digest':'fixed','result':{'status':'success','amount':12580,'currency':'CNY'}},owner='s')
        result=source_context(db,'s',{'digest':'fixed'},max_chars=800)
        assert [e['tool'] for e in result['sources']]==['load_skill','quote']
        assert result['omitted_reload_if_needed']==[{'tool':'read_catalog','arguments':{'ids':['old-route']}}]
        assert result['sources'][1]['arguments']['party_size']==4
