"""Day-of-month, tour length, cached choices and a quoted price are independent."""
from copy import deepcopy
from types import SimpleNamespace as Row

import pytest

from beta.consultation_delivery import (
    actual_checks, exchange_evidence, last_displayed_estimate, remove_incidental_routes,
)
from beta.presentation_context import model_tool_result


def source_rows():
    s=Row(id='s', payload={'release_id':'r'})
    snapshot={'digest':'d','config':{'tools':['calculate_dates']}}
    calc=Row(owner='s',kind='tool',payload={
        'calendar_binding':{'source_revision':4}, 'name':'calculate_dates','release_digest':'d',
        'result':dict(operation='transit_estimate',status='success',assumed_departure='2027-02-07',
                      assumed_hours=40,earliest_local_date='2027-02-08',latest_local_date='2027-02-09')})
    receipt={'estimate_only':True,'release_digest':'d','source_revision':4,'calendar_source_id':'call'}
    displayed=Row(id='m',owner='s',payload={'role':'assistant','release_id':'r','source_receipt':receipt})
    history=[displayed,Row(payload={'role':'user'})]
    db=Row(get=lambda model,key:calc if key=='call' else None)
    return db,s,snapshot,history,calc


def test_only_arrival_assumptions_follow_a_visible_estimate_no_stay_or_tool_authority():
    db,s,snapshot,history,calc=source_rows()
    estimate=last_displayed_estimate(db,s,snapshot,history)
    assert estimate['message_id']=='m' and estimate['latest_local_date']=='2027-02-09'
    assert set(estimate)=={'message_id','assumed_departure','assumed_hours',
                           'earliest_local_date','latest_local_date','scope'}
    focus={'current_guest':{'local_stay':{'guest_words':'five days'}},
           'progress':{'trigger':'guest_message'}}
    data={'conversation_focus':focus,'_previous_outbound_display':estimate}
    exchange_evidence(data,[])
    linked=focus['transport_and_stay']
    assert linked['last_outbound_display']==estimate and linked['guest_local_start_sources']==[]
    assert linked['local_days_as_requested']=='five days'
    assert '_previous_outbound_display' not in data


@pytest.mark.parametrize('bad', [
    'advisor','non_user','other_session','other_tool','old_release','old_digest',
    'unsupported','wrong_revision','missing_call','not_estimate','missing_hours','failed'])
def test_reject_wrong_previous_calculations(bad):
    db,s,snapshot,history,calc=source_rows()
    if bad=='advisor':
        history[0].payload['actor']='advisor'
    elif bad=='non_user':
        history.append(Row(payload={'role':'assistant'}))
    elif bad=='other_session':
        calc.owner='another'
    elif bad=='other_tool':
        calc.payload['name']='quote'
    elif bad=='old_release':
        s.payload['release_id']='another'
    elif bad=='old_digest':
        calc.payload['release_digest']='older'
    elif bad=='unsupported':
        snapshot['config']['tools'].clear()
    elif bad=='wrong_revision':
        calc.payload['calendar_binding']['source_revision']=3
    elif bad=='missing_call':
        history[0].payload['source_receipt']['calendar_source_id']='other'
    elif bad=='not_estimate':
        calc.payload['result']['operation']='local_span'
    elif bad=='missing_hours':
        del calc.payload['result']['assumed_hours']
    elif bad=='failed':
        calc.payload['result']['status']='insufficient_data'
    assert last_displayed_estimate(db,s,snapshot,history) is None


def cached():
    lookup=dict(tool='read_catalog',source_call_id='lookup',arguments={'ids':['r','b','a','c','d']},
        previously_read_objects=[{'id':i,'kind':'route' if i!='d' else 'destination'}
                                 for i in ('r','b','a','c','d')])
    return {'conversation_focus':{'transport_and_stay':{'local_days_as_requested':'five'},
                'progress':{'trigger':'guest_message'},
                'current_guest':{'delivery':{'shown_by_product':{'c':{}}}}},
            '_discussed_route_ids':['b'],
            'current_product_evidence':{'products':[{'id':'r','kind':'route'}], 'release_digest':'v'},
            'retrieved_evidence':{'release_digest':'v','omitted_reload_if_needed':[lookup],
                                  'sources':[deepcopy(lookup)]}}


def test_shown_discussed_and_selected_routes_remain_even_when_lookups_condensed():
    data=cached()
    original=deepcopy(data['retrieved_evidence']['sources'])
    remove_incidental_routes(data)
    evidence=data['retrieved_evidence']
    old,=evidence['omitted_reload_if_needed']
    assert old['arguments']['ids']==['r','b','c','d']
    assert [i['id'] for i in old['previously_read_objects']]==['r','b','c','d']
    assert old['other_lookup_only_routes']==1 and old['directory_incomplete']
    assert old['source_call_id']=='lookup' and evidence['sources']==original
    assert '_discussed_route_ids' not in data


@pytest.mark.parametrize('reason',['no_stay','incomplete','planning','requested','other_version','timer'])
def test_no_suppression_for_new_lookups_or_unrelated_states(reason):
    data=cached()
    if reason=='no_stay':
        del data['conversation_focus']['transport_and_stay']
    elif reason=='incomplete':
        data['current_product_evidence']['omitted']=['more']
    elif reason=='planning':
        data['reference_plans']=['one']
    elif reason=='requested':
        data['retrieved_evidence']['omitted_reload_if_needed'][0]['requested_now']=True
    elif reason=='other_version':
        data['retrieved_evidence']['release_digest']='older'
    elif reason=='timer':
        data['conversation_focus']['progress']['trigger']='scheduled'
    old=deepcopy(data['retrieved_evidence'])
    remove_incidental_routes(data)
    assert data['retrieved_evidence']==old


def test_lookup_is_not_a_request_and_one_acknowledged_topic_does_not_cover_the_others():
    other=['pending','claimed','needs_review','cancelled','done','unknown']
    outstanding=[dict(status=s,topic='price',task_id=s) for s in other]
    assert actual_checks({'unfinished_help':outstanding})['checking_now']==[]
    outstanding.extend([dict(status='checking',task_id='q',topic='arrival',excerpt='private'),
                        dict(status='checking',task_id='r',topic='')])
    assert actual_checks({'unfinished_help':outstanding})['checking_now']==[
        {'task_id':'q','topic':'arrival'}]


def test_calendar_output_without_guest_start_keeps_arithmetic_separate_from_tour():
    raw={'operation':'local_itinerary','calendar_record_id':'src','status':'success',
         'start':'2027-02-08','end':'2027-02-15','local_days':8}
    before=deepcopy(raw)
    result=model_tool_result('calculate_dates', {'local_days':8,'start':'2027-02-08'},
                             raw, missing_local_start=True)
    assert raw==before
    assert result['arithmetic_status']=='success' and result['status']=='insufficient_data'
    assert result['model_proposal_only']=={'local_days':8}
    assert 'requested_local_days' not in result and '2027-02-' not in str(result)
    assert 'presentation_arguments' not in result
