from copy import deepcopy
import json
import pytest

from beta.catalog import Catalog, Entity, CatalogFact
from beta.catalog_release import default_configuration, compile_catalog_release
from beta.advisor_context import advisor_context, prepare_advisor_context


def test_invitation_system_projection_preserves_receipt_not_reply_claims():
    context={'recorded_contact_invitations':[{'message_id':'m','invitation_id':'i',
        'content':'A previous reply contains a wrong date and an invitation.',
        'created_at':'2026-12-11T10:00:00','delivery_confirmed':False,
        'execution_state':'recorded_for_rehearsal'}],
        'invitation_history':{'has_older':True},'trip':{}}
    before=deepcopy(context)
    result=prepare_advisor_context(snapshot(),'sales',context)
    receipt=result['recorded_contact_invitations'][0]
    assert context==before
    assert 'content' not in receipt and receipt['message_id']=='m' and receipt['invitation_id']=='i'
    assert receipt['delivery_confirmed'] is False and result['invitation_history']==context['invitation_history']
    assert receipt['created_at']==context['recorded_contact_invitations'][0]['created_at']
    assert 'read_history' in receipt['content_location']


def snapshot(value='Twin room; subject to date confirmation.'):
    evidence=[{'source_id':'business-sheet','source_kind':'business_document'}]
    entity=Entity(id='route',kind='route',names={'en':'Sample route'},status='approved',
        source_version='v1', evidence=evidence,
        facts=[CatalogFact(id='room',key='room',value=value,status='approved',audience='customer',evidence=evidence)])
    return compile_catalog_release(default_configuration('catalog'),Catalog(entities=[entity]),trial=True)


def test_projection_reads_current_source_and_preserves_relationships_without_writes():
    snap=snapshot(); context={'trip':{'selected_route':{'state':'known','value':'route'},
        'recommended_routes':['route']},'method_entity_ids':['route']}
    before=deepcopy((snap,context)); result=prepare_advisor_context(snap,'sales',context)
    product=result['current_product_evidence']['products'][0]
    assert product['facts'][0]['value']=='Twin room; subject to date confirmation.'
    assert product['facts'][0]['evidence'][0]['source_id']=='business-sheet'
    assert product['relationships']==['inspected_this_turn','recorded_selection','recorded_recommendation']
    assert (snap,context)==before
    assert 'current_product_evidence' not in context


def test_inferred_choice_and_raw_customer_words_do_not_trigger_preload():
    result=advisor_context(snapshot(),'sales',{'trip':{'selected_route':{'state':'inferred','value':'route'}},
        'latest_message':'I choose Sample route'})
    assert result['products']==[]


def test_disabled_or_denied_read_does_not_leak_product_content():
    snap=snapshot('PRIVATE-MARKER')
    snap['config']['tools'].remove('read_catalog')
    c={'trip':{'discussing_routes':['route']}}
    assert 'PRIVATE-MARKER' not in json.dumps(advisor_context(snap,'sales',c))
    snap=snapshot('PRIVATE-MARKER')
    snap['rules']=[{'id':'no-read','kind':'permission','key':'tool:read_catalog','value':False,
        'scope':{'product_ids':['route']},'status':'approved','audience':'customer',
        'evidence':[{'source_id':'policy','source_kind':'business_document'}]}]
    assert 'PRIVATE-MARKER' not in json.dumps(advisor_context(snap,'sales',c))


def test_budget_omits_whole_fact_and_keeps_reload_not_false_exclusion():
    result=advisor_context(snapshot(),'sales',{'trip':{'discussing_routes':['route']}},max_chars=10)
    assert not result['products']
    assert result['omitted'][0]['reload']['arguments']=={'ids':['route'],'detail_level':'complete'}


def test_no_reuse_across_release_change_and_no_selected_state_for_recommendation():
    context={'trip':{'recommended_routes':['route']}}
    a=advisor_context(snapshot('first'),'sales',context)
    b=advisor_context(snapshot('corrected'),'sales',context)
    assert a['release_digest']!=b['release_digest']
    assert b['products'][0]['facts'][0]['value']=='corrected'
    assert b['products'][0]['relationships']==['recorded_recommendation']


def test_conflicting_facts_kept_together():
    snap=snapshot(); duplicate=deepcopy(snap['catalog']['entities'][0]['facts'][0])
    duplicate.update(id='room-second',value='Different source condition')
    snap['catalog']['entities'][0]['facts'].append(duplicate)
    facts=advisor_context(snap,'sales',{'method_entity_ids':['route']})['products'][0]['facts']
    assert len(facts)==2


def test_anchored_reference_dates_and_nights_stay_with_the_right_source():
    from beta.catalog_service import overnight_sequence
    from beta.advisor_context import attach_itinerary_anchors, _service_view
    facts=[dict(key='departure_schedule',id='ref',evidence=[],
                value=dict(start='2027-03-20',end='2027-04-10',weekdays=[5]))]
    product=dict(duration_days=dict(state='known',value=11),facts=facts,not_loaded=[])
    names=['A','B','A','C','C','C','D','E','D','C',None]
    days=[dict(day=n,module_id=f'd{n}',overnight=dict(state='known' if name else 'unknown',value=name))
          for n,name in enumerate(names,1)]
    schedule=dict(days=days,overnight_sequence=overnight_sequence(days,11))
    before=deepcopy(schedule)
    attach_itinerary_anchors(product,schedule)
    assert schedule==before
    span,=product['overnight_sequence']['consecutive_reference_stays']
    assert product['overnight_sequence']['documented_night_count']==10
    assert product['overnight_sequence']['night_labels'][1]==[2,'d2','B']
    assert span['reference_label']=='C' and span['source_modules']==['d4','d5','d6']
    assert span['previous_night']==dict(night=3,module_id='d3',reference_label='A')
    assert span['following_night']==dict(night=7,module_id='d7',reference_label='D')
    dates=product['reference_start_to_local_end']
    assert dates['source']=='ref' and dates['dates']=={
        '2027-03-20':'2027-03-30','2027-03-27':'2027-04-06',
        '2027-04-03':'2027-04-13','2027-04-10':'2027-04-20'}
    assert 'reference_start_to_local_end' not in _service_view(product)
    for alternatives in ([],facts*2,[dict(facts[0],value=dict(facts[0]['value'],weekdays=None))]):
        projected=dict(duration_days=product['duration_days'],facts=alternatives)
        attach_itinerary_anchors(projected,{})
        assert 'reference_start_to_local_end' not in projected


def test_search_index_drops_unrelated_copy_only_for_current_route():
    snap=snapshot()
    source=dict(source_call_id='old',tool='search_catalog',
                result=dict(matches=[dict(entity=dict(kind='route',id='alt',names={'zh':'另一条'},summary='OLD COPY'))]))
    context=dict(trip=dict(discussing_routes=['route']),retrieved_evidence=dict(
        release_digest=snap['digest'],sources=[source]),conversation_focus=dict(progress=dict(trigger='guest_message')))
    view=prepare_advisor_context(snap,'sales',context)
    result=view['retrieved_evidence']['sources'][0]['result']
    assert result['previous_candidates'][0]['id']=='alt' and 'OLD COPY' not in str(result)
    assert 'OLD COPY' in str(source)
    context['trip']={}
    assert 'OLD COPY' in str(prepare_advisor_context(snap,'sales',context))


def test_event_distances_preserve_corrections_and_use_local_business_day():
    from beta.business_clock import frozen_business_time
    from beta.advisor_context import days_from_consultation
    claim=dict(state='inferred',value=dict(meaning='arrival',place='A',relation='approximate',
        alternatives=[dict(year=2027,month=1,day=6),dict(month=1,day=6)]),
        evidence=[dict(source_id='original',quote='6 Jan',source_kind='customer_event')])
    with frozen_business_time('2026-12-01T17:00:00Z'):
        result=days_from_consultation(dict(active=claim,old=dict(claim,state='superseded'),
            unverified=dict(claim,evidence=[])))
        assert result['today']=='2026-12-02'
        event,=result['by_event']
        assert event['days_from_today']==35 and event['state']=='inferred'
        assert event['meaning']=='arrival' and event['relation']=='approximate'
        assert not days_from_consultation(dict(approx=dict(claim,value={'alternatives':[{'year':2027,'month':1}]})))


@pytest.mark.parametrize('change',['internal','expired','other_mode','retired'])
def test_fact_visibility_matches_customer_read(change):
    snap=snapshot('HIDDEN-MARKER'); fact=snap['catalog']['entities'][0]['facts'][0]
    if change=='internal':fact['audience']='internal'
    if change=='expired':fact['valid_until']='2000-01-01'
    if change=='other_mode':fact['scope']['service_modes']=['platform']
    if change=='retired':fact['status']='retired'
    result=advisor_context(snap,'sales',{'trip':{'discussing_routes':['route']}})
    assert 'HIDDEN-MARKER' not in json.dumps(result)


def test_latest_route_revision_does_not_preload_old_selection():
    old=advisor_context(snapshot(),'sales',{'trip':{'selected_route':{'state':'known','value':'route'}}})
    latest=advisor_context(snapshot(),'sales',{'trip':{'selected_route':{'state':'undecided','value':None}}})
    assert old['products'] and not latest['products']


def test_fresh_read_is_not_crowded_out_by_old_discussions():
    snap=snapshot()
    for id in ['old1','old2','old3']:
        entity=deepcopy(snap['catalog']['entities'][0]);entity['id']=id
        snap['catalog']['entities'].append(entity)
    result=advisor_context(snap,'sales',{'trip':{'discussing_routes':['old1','old2','old3']},
        'method_entity_ids':['route']})
    assert result['products'][0]['id']=='route'
    assert result['omitted'][0]['id']=='old3'


def test_candidate_methods_preserve_modes_and_product_data():
    from scripts.advisor_methods_20261211 import advisor_methods
    cfg=default_configuration('catalog'); before=deepcopy(cfg)
    cfg['skills']['reengagement']={'summary':'Followup','instructions':'Original method'}
    before=deepcopy(cfg)
    result=advisor_methods(cfg)
    assert cfg==before
    assert result['modes']['platform']==before['modes']['platform']
    assert result['policy']==before['policy'] and result['tools']==before['tools']
    compile_catalog_release(result,Catalog(),trial=True)


def test_focus_keeps_customer_correction_not_assistant_interpretation():
    from types import SimpleNamespace
    from beta.advisor_context import conversation_focus
    rows=[SimpleNamespace(id='c1',payload={'role':'user','content':'Depart between April 15 and 20'}),
          SimpleNamespace(id='a1',payload={'role':'assistant','content':'You only have six days'}),
          SimpleNamespace(id='c2',payload={'role':'user','content':'We hope to depart around April 15'})]
    result=conversation_focus(rows)
    assert [e['event_id'] for e in result['customer_statements_newest_first']]==['c2','c1']
    assert 'six days' not in json.dumps(result)
    assert rows[1].payload['content']=='You only have six days'


def test_focus_preserves_whole_sources_under_budget():
    from types import SimpleNamespace
    from beta.advisor_context import conversation_focus
    row=SimpleNamespace(id='long',payload={'role':'user','content':'abcdefgh'})
    result=conversation_focus([row],max_chars=5)
    assert not result['customer_statements_newest_first']
    assert result['omitted_customer_event_ids']==['long']


def test_receipts_describe_scope_without_reusing_words_or_price():
    from types import SimpleNamespace
    from beta.advisor_context import conversation_focus
    history=[SimpleNamespace(payload={'role':'assistant','content':'unverified 9876'}),
             SimpleNamespace(payload={'role':'assistant','content':'9876',
               'source_receipt':{'product_id':'r','presentation_id':'p','fields':{'included':'9876'}}})]
    focus=conversation_focus(history,timed=True)
    assert '9876' not in str(focus)
    p=focus['progress']
    assert p['trigger']=='scheduled_review' and p['other_seller_messages_without_receipts']==1
    assert p['recent_sourced_replies_newest_first']==[
        {'product_id':'r','fields':['included'],'quote_shown':True,'extra_question_appended':None,'calendar_shown':False}]


def test_general_inspection_does_not_displace_shown_product():
    shown={'release_id':'current','product_id':'route'}
    ctx={'method_entity_ids':['faq'],'active_release_id':'current','last_single_product_display':shown}
    view=advisor_context(snapshot(),'sales',ctx)
    assert view['products'][0]['relationships']==['previously_shown_only']
    ctx['active_release_id']='other'
    assert not advisor_context(snapshot(),'sales',ctx)['products']


def test_history_boundaries_need_guest_title_and_public_read_access():
    from types import SimpleNamespace
    from beta.advisor_context import candidate_boundaries
    snap=snapshot('Reachability requires confirmation')
    fact=snap['catalog']['entities'][0]['facts'][0]
    fact['key']='reference_scope'
    guest=SimpleNamespace(payload={'role':'user','content':'Sample route'})
    seller=SimpleNamespace(payload={'role':'assistant','content':'Sample route has a guarantee'})
    assert not candidate_boundaries(snap,'sales',{},[seller])
    limits=candidate_boundaries(snap,'sales',{},[guest,seller])
    assert 'Reachability requires confirmation' in str(limits)
    assert 'has a guarantee' not in str(limits)
    assert not candidate_boundaries(snap,'sales',{'last_single_product_display':{'product_id':'other'}},[guest])
    fact['audience']='internal'
    assert not candidate_boundaries(snap,'sales',{},[guest])
    fact['audience']='customer'
    snap['config']['tools'].remove('read_catalog')
    assert not candidate_boundaries(snap,'sales',{},[guest])


def test_guest_focus_preserves_whole_ranges_and_rebuilds_on_change():
    snap=snapshot()
    def claim(quote,value):
        return dict(state='known',value=value,evidence=[
            dict(source_id='g',source_kind='customer_event',quote=quote)])
    trip={'party_size':claim('2 or 3',{'min':2,'max':3}),
          'dates':{'holiday':claim('March or April',{'meaning':'holiday',
               'alternatives':[{'year':None,'month':3},{'year':None,'month':4}]})},
          'current_priority':dict(state='inferred',evidence=[
              dict(source_kind='advisor',source_id='a',quote='false commitment')])}
    context={'conversation_focus':{'trigger':'guest_message'},'trip':trip}
    def view():
        return prepare_advisor_context(snap,'sales',context)['conversation_focus']['current_guest']
    first=view()
    assert 'false commitment' not in str(first)
    assert first['guest_sources'][0]['whole_party_or_range']=={'min':2,'max':3}
    assert first['guest_sources'][1]['alternatives']==[{'year':None,'month':3},{'year':None,'month':4}]
    trip['dates']['holiday']=claim('April instead',{'meaning':'holiday','alternatives':[{'month':4}]})
    assert 'March' not in str(view())
    context['recorded_contact_invitations']=[{'message_id':'i'}]
    assert view()['contact']=={'invitation_on_record':True}
    assert 'current_guest' not in context['conversation_focus']

def test_adjoining_nights_do_not_cross_unknowns_or_borrow_the_last_day():
    from beta.advisor_context import attach_itinerary_anchors
    from beta.catalog_service import overnight_sequence
    labels=['A','A',None,'B','B','C','C',None]
    days=[dict(day=i,module_id=f'd{i}',overnight=dict(state='known',value=name))
          for i,name in enumerate(labels,1)]
    days[2]['overnight']=dict(state='inferred',value='guess')
    days[-1]['overnight']['state']='unknown'
    product={}
    attach_itinerary_anchors(product,dict(days=days,overnight_sequence=overnight_sequence(days,len(days))))
    a,b,c=product['overnight_sequence']['consecutive_reference_stays']
    assert not {'previous_night','following_night'}.intersection(a)
    assert 'previous_night' not in b and 'following_night' not in c
    assert b['following_night']['night']==6 and c['previous_night']['night']==5
    assert 'guess' not in str(product)
