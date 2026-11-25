from beta.context import source_context
from beta.db import put
from test_boundaries import env


def test_source_cache_keeps_evidence_not_assistant_or_failed_tools(env):
    with env[1]() as db:
        put(db,'message',{'role':'assistant','content':'invented hotel'},owner='s')
        put(db,'tool',{'name':'read_route','arguments':{'route_id':'a','section':'facts'},'result':{'status':'ok','data':{'text':'source hotel','source':'v1'}}},owner='s')
        put(db,'tool',{'name':'read_route','arguments':{'route_id':'a','section':'facts'},'result':{'status':'blocked','reason':'missing'}},owner='s')
        put(db,'tool',{'name':'update_trip','arguments':{},'result':{'status':'ok','data':{'value':6}}},owner='s')
        put(db,'tool',{'name':'read_route','arguments':{},'result':{'status':'ok','data':{'text':'other customer'}}},owner='other')
        result=source_context(db,'s',{'digest':'fixed'})
        assert result['release_digest']=='fixed' and len(result['sources'])==1
        assert result['sources'][0]['result']['text']=='source hotel'
        assert not result['omitted_reload_if_needed']
        small=source_context(db,'s',{'digest':'fixed'},max_chars=10)
        assert not small['sources'] and small['omitted_reload_if_needed']
