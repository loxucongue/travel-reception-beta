from copy import deepcopy
from beta.catalog_service import CatalogService


def service():
    evidence=[{'source_id':'source','source_kind':'business_document'}]
    def entity(id,kind,destination,status='approved'):
        return {'id':id,'kind':kind,'names':{'en':'Garden '+id},'destination_ids':destination,
                'status':status,'evidence':evidence,'source_version':'test',
                'facts':[{'id':id+'-private','key':'secret','value':'wholesale-unique',
                          'audience':'internal','status':'approved','evidence':evidence}]}
    destinations=[{'id':id,'kind':'destination','names':{'en':id},'status':'approved',
                   'evidence':evidence,'source_version':'test'} for id in ['a','b']]
    return CatalogService({'entities':[*destinations,entity('route','route',['a']),
        entity('visit','experience',[]),entity('other','experience',['b']),
        entity('unreviewed','experience',['b'],'imported')]})


def search(s,**filters):
    return s.search('Garden',filters.get('kinds',[]),filters.get('destination_ids',[]),{}, {})


def test_scope_feedback_does_not_silently_relax_filters_or_leak_unreviewed():
    s=service();before=deepcopy(s.entities)
    result=search(s,kinds=['route'],destination_ids=['a'])
    assert [x['entity']['id'] for x in result['matches']]==['route']
    excluded={x['id']:x for x in result['query_scope']['excluded_examples']}
    assert set(excluded)=={'visit','other'}
    assert excluded['visit']['excluded_by']==['kinds','destination_ids']
    assert 'wholesale-unique' not in str(result) and 'unreviewed' not in str(result)
    assert s.entities==before
    assert result['coverage']['eligible_after_explicit_filters']==1


def test_agent_can_explicitly_broaden_query_without_scope_side_effects():
    s=service()
    first=search(s,kinds=['experience'],destination_ids=['a'])
    assert first['matches']==[] and first['status']=='insufficient_data'
    assert first['query_scope']['matching_public_entries_excluded_by_scope']==3
    second=search(s,kinds=['experience'])
    assert {x['entity']['id'] for x in second['matches']}=={'visit','other'}
    assert search(s,kinds=['experience'],destination_ids=['a'])==first


def test_partial_destination_hit_does_not_establish_the_other_query_terms():
    result=service().search('Garden timetable 車次', ['route'], [], {}, {})
    assert result['matches'][0]['matched_query_words']==['garden']
    assert result['coverage']['query_words_absent_from_returned_entries']==['timetable','車次']
    assert service().search('', [], [], {}, {})['coverage']['query_words_absent_from_returned_entries']==[]


def test_no_scope_does_not_claim_missing_or_hide_remaining_results():
    result=search(service())
    assert result['query_scope']['excluded_examples']==[]
    assert result['query_scope']['matching_public_entries_excluded_by_scope']==0
    assert len(result['matches'])==3
