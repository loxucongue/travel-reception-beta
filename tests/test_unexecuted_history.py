import json
import pytest

from beta.advisor_dialogue import past_lookup_index
from beta.business_clock import business_date
from beta.context import source_context
from beta.db import Record, put
from test_boundaries import env


@pytest.mark.parametrize('tool',['search_catalog','read_catalog','quote','compare_options'])
@pytest.mark.parametrize('wire',[True,False])
def test_denied_lookup_is_only_an_audit_record(env,tool,wire):
    with env[1]() as db:
        arg={'ids':['route'],'kinds':['knowledge'],'product_id':'route'}
        valid=put(db,'tool',dict(name=tool,release_digest='fixed',arguments=arg,
                  result={'status':'not_applicable','reason':'outside_season',
                          'source_as_of':business_date().isoformat()}),owner='s')
        payload=dict(name=tool,release_digest='fixed',arguments=json.dumps(arg) if wire else arg,
                     result={'status':'not_applicable','reason':'action_not_open','state_changed':False})
        blocked=put(db,'tool',payload,owner='s')
        for limit in (1,10000):
            context=source_context(db,'s',{'digest':'fixed'},max_chars=limit)
            past_lookup_index({'retrieved_evidence':context})
            ids=[s['source_call_id'] for s in context['sources']+context['omitted_reload_if_needed']]
            assert ids==[valid.id]
        assert db.get(Record,blocked.id).payload==payload
