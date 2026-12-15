from copy import deepcopy
from types import SimpleNamespace

import pytest

from beta.advisor_context import (consultation_options, conversation_focus, delivery_progress,
                                  guest_focus, prepare_advisor_context, service_evidence)
from beta.catalog_actions import Present
from beta.presentation_context import model_tool_result


def test_delivery_groups_actual_receipts_without_transferring_a_quote():
    data = dict(active_release_id='active', recorded_introductions=[
        dict(product_id='north',release_id='active',complete=False,next_item_index=2,total_items=5),
        dict(product_id='north',release_id='active',complete=True,next_item_index=5,total_items=5),
        dict(product_id='old',release_id='prior',complete=True),
        dict(product_id='south',release_id='active',complete=False)],
        recent_quote_displays=[
            dict(release_id='active',presentation_id='card',product_id='south',amount=100),
            dict(release_id='prior',presentation_id='other',product_id='north'),
            dict(release_id='active',product_id='plan')])
    original = deepcopy(data)
    result = delivery_progress(data)['shown_by_product']
    assert result == {
        'north':{'latest_intro':dict(complete=False,next_item_index=2,total_items=5),'full_intro_seen':True},
        'south':{'latest_intro':dict(complete=False),'quote_seen':True}}
    assert data == original
    assert delivery_progress({**data,'active_release_id':'other'}) == {}


@pytest.mark.parametrize('topic',['return_endpoint','travel_document_type','service_language'])
def test_subsequent_guest_message_is_not_a_confirmed_answer(topic):
    question = Present(kind='consultation',customer_message='Could you confirm this?',asked_for=[topic])
    history = [SimpleNamespace(id=str(i),payload=dict(role='user',content='earlier')) for i in range(45)]
    history.append(SimpleNamespace(id='q',payload=dict(role='assistant',
                   content=question.customer_message,asked_for=question.asked_for)))
    focus = conversation_focus(history,timed=True)['progress']
    assert focus['asked_without_any_subsequent_guest_message']==[topic]
    assert focus['question_positions_in_visible_history']=={topic:40}
    assert focus['subsequent_guest_positions_by_question']=={topic:[]}
    history.append(SimpleNamespace(id='u',payload=dict(role='user',content='And the price?')))
    progress=conversation_focus(history)['progress']
    assert progress['question_positions_in_visible_history']=={topic:39}
    assert progress['asked_without_any_subsequent_guest_message']==[]
    assert progress['already_asked'][topic]['later_guest_messages']==1
    assert progress['subsequent_guest_positions_by_question']=={topic:[40]}
    assert 'confirmed' not in progress['already_asked'][topic]


def test_deadline_cannot_inherit_a_departure_place_without_evidence():
    from beta.advisor_context import service_evidence
    claim=dict(state='known',value=dict(meaning='departure',place='city A',relation='not_after'),
               evidence=[dict(source_kind='customer_event',source_id='e',quote='back by the 14th')])
    trip={'dates':{'old_departure':claim}}
    def info():
        return service_evidence('update_trip',{'field':'dates'},{'status':'success'},trip,{})
    assert info()['unresolved_deadlines'][0]['guest_words']=='back by the 14th'
    assert 'open_connection' in info() and 'return_constraints' not in info()
    claim['evidence'][0]['quote']='leave city A by the 14th'
    assert 'unresolved_deadlines' not in info()


def test_proactive_calendar_history_keeps_different_event_versions_in_order():
    cfg={'tools':['present'],'policy':{},'modes':{'platform':{'proactive_contact':False}}}
    def claim(rev,event,state,words):
        return dict(state=state,updated_event_revision=rev,value=dict(meaning=event),
                    evidence=[dict(source_kind='customer_event',source_id=str(rev),quote=words)])
    data={'conversation_focus':conversation_focus([],timed=True),'trip':{'dates':{
        'earlier':claim(2,'departure','known','13日離開'),
        'later':claim(3,'return','known','最晚14日回'),
        'idea':claim(4,'local_service','inferred','假如7日到')}}}
    displayed=data['conversation_focus']['progress']['recent_sourced_replies_newest_first']
    assert 'previous_calendar' not in guest_focus(data,cfg,'platform')['review_evidence']
    displayed.append({'calendar_shown':True})
    before=deepcopy(data)
    current=guest_focus(data,cfg,'platform')
    assert [(r['event'],r['state']) for r in current['guest_sources']]==[
        ('local_service','inferred'),('return','known'),('departure','known')]
    assert current['review_evidence']['previous_calendar']['new_connection_evidence'] is False
    assert data==before


def test_unanswered_advisor_topics_survive_untagged_closing_but_are_not_guest_requests():
    history=[SimpleNamespace(id='g1',payload=dict(role='user',content='Do we have enough time?')),
             SimpleNamespace(id='a1',payload=dict(role='assistant',content='Which guide language?',
                                                   asked_for=['service_language'])),
             SimpleNamespace(id='g2',payload=dict(role='user',content='Thanks')),
             SimpleNamespace(id='a2',payload=dict(role='assistant',content='x'*250+'Take your time.')),
             SimpleNamespace(id='g3',payload=dict(role='user',content='I’ll discuss it with my friend.'))]
    result=conversation_focus(history)
    side=result['progress']['advisor_side']
    assert side['last_reply_id']=='a2' and side['last_reply_position']==4
    assert 'Take your time.' not in str(result) and 'Which guide language?' not in str(result)
    assert side['my_question_topics']==['service_language']
    assert [r['event_id'] for r in result['customer_statements_newest_first']]==['g3','g2','g1']
    assert 'advisor_side' not in conversation_focus(history,timed=True)['progress']
    assert 'advisor_side' not in conversation_focus(history[:1])['progress']
    history.append(SimpleNamespace(id='g4',payload=dict(role='user',content='Actually we need an English guide.')))
    assert conversation_focus(history)['customer_statements_newest_first'][0]['event_id']=='g4'


def test_timer_does_not_create_a_reply_or_advance_pending_tasks():
    cfg={'tools':['present'],'policy':{},'modes':{'platform':{'proactive_contact':False}}}
    data={'conversation_focus':conversation_focus([],timed=True),
          'unfinished_help':[dict(source_id='s',status='pending',excerpt='I will check this')]}
    before=deepcopy(data)
    current=guest_focus(data,cfg,'platform')
    assert current['review_evidence']['new_guest_message'] is False
    assert current['review_evidence']['external_verification_results_reported_by_timer'] is False
    assert current['review_evidence']['outstanding_task_count']==1
    assert current['contact']['blocked']=='external_contact_invitation_disabled'
    assert 'I will check' not in str(current)
    assert data==before
    data['conversation_focus']=conversation_focus([])
    assert 'review_evidence' not in guest_focus(data,cfg,'platform')


def test_changed_deadline_does_not_inherit_endpoint_evidence():
    snapshot={'config':{'tools':[],'policy':{},'modes':{'sales':{'proactive_contact':True}}},'digest':'v'}
    claim={'state':'known','value':{'meaning':'return','place':'原地','relation':'not_after'},
           'evidence':[{'source_kind':'customer_event','source_id':'old','quote':'从原地离开'},
                       {'source_kind':'customer_event','source_id':'new','quote':'周日之前回吧'}]}
    context={'trip':{'dates':{'old_departure':claim}},'conversation_focus':conversation_focus([])}
    before=deepcopy(context)
    view=prepare_advisor_context(snapshot,'sales',context)
    date=view['conversation_focus']['current_guest']['guest_sources'][0]
    assert date['place_evidence']['verbatim_in_latest_quote'] is False
    assert date['guest_evidence']['words']=='周日之前回吧'
    assert 'local departure day' in date['unconfirmed']
    assert context==before
    claim['evidence'][-1]['quote']='周日之前回原地'
    view=prepare_advisor_context(snapshot,'sales',context)
    assert 'place_evidence' not in view['trip']['dates']['old_departure']


@pytest.mark.parametrize('tool',['calculate_dates','quote','update_trip'])
def test_return_evidence_keeps_guest_deadline_separate_from_departure(tool):
    def constraint(meaning, state, source_kind='customer_event'):
        return {'state':state, 'value':{'meaning':meaning, 'place':'Rome','relation':'not_after'},
                'evidence':[{'source_id':'e1','source_kind':source_kind,'quote':'Back by the 14th'}]}
    trip={'dates':{'old':constraint('return','superseded'),
                   'out':constraint('departure','known'),
                   'seller':constraint('return','known','advisor'),
                   'leave_city':constraint('return','known')}}
    focus={'progress':{'already_asked':{'dates':{},'return_endpoint':{}}}}
    original=deepcopy(trip)
    result=service_evidence(tool,{'field':'dates'},{'status':'success'},trip,focus)
    assert result['return_constraints']==[{'guest_event':'e1','guest_words':'Back by the 14th',
                                           'state':'known','relation':'not_after','endpoint_in_excerpt':None}]
    if tool=='update_trip':
        assert 'recent_question_topics' not in result
    else:
        assert result['recent_question_topics']==['dates','return_endpoint']
    assert trip==original
    trip['dates']['leave_city']['evidence'].append(
        {'source_id':'e2','source_kind':'customer_event','quote':'Back in Rome by the 14th'})
    assert service_evidence(tool,{'field':'dates'},{'status':'success'},trip,focus)['return_constraints'][0][
        'endpoint_in_excerpt']=='Rome'
    assert not service_evidence(tool,{'field':'dates'},{'status':'not_applicable'},trip,focus)


def test_local_math_without_customer_start_is_not_offered_as_sourced_reply():
    result={'status':'success','operation':'local_itinerary','start':'2027-01-06'}
    data=service_evidence('calculate_dates',{},result,{}, {})
    assert data['local_start_sources']==[] and data['presentation_gap']
    assert 'presentation_gap' not in result
    assert service_evidence('calculate_dates',{},dict(result,operation='difference'),{}, {})=={}


def test_contact_continuation_is_not_another_invitation_or_proof_of_receipt():
    cfg={'modes':{'sales':{'proactive_contact':True}},'policy':{},'tools':['present']}
    def guest(value,quote):
        return {'state':'known','value':value,'evidence':[
            {'source_kind':'customer_event','source_id':'message','quote':quote}]}
    data={'communication':{'external_consent':guest('allowed','You can add me')}}
    state=guest_focus(data,cfg,'sales')['contact']
    assert 'continuation' in state and 'first_invitation' not in state
    claim={'status':'success','claim':data['communication']['external_consent']}
    view=model_tool_result('update_communication',{'field':'external_consent'},claim)
    assert 'service_now' in view and 'service_now' not in claim
    data['communication']['channel_preference']=guest('current_platform','Keep it here')
    assert guest_focus(data,cfg,'sales')['contact']['blocked']=='customer_prefers_current_platform'
    data['communication']['proactive_permission']=guest('declined','No more messages')
    assert guest_focus(data,cfg,'sales')['contact']['blocked']=='customer_declined_proactive_contact'


@pytest.mark.parametrize('trigger,tools,visible',[
    ('guest_message',['read_catalog','present'],True),
    ('guest_message',['present'],False),
    ('guest_message',['read_catalog'],False),
    ('scheduled_review',['read_catalog','present'],False),
])
def test_offer_only_available_ordered_packages_without_assuming_choice(trigger,tools,visible):
    focus={'progress':{'trigger':trigger},'current_guest':{'delivery':{
        'shown_by_product':{'a':{'full_intro_seen':True},'b':{'latest_intro':{'complete':False}}}}}}
    def item(name,kind='route',sizes=(8,)):
        return {'kind':kind,'id':name,'relationships':['inspected_this_turn'],
                'available_introductions':[{'item_count':n} for n in sizes]}
    products=[item('a'),item('b'),item('hidden',sizes=()),item('spot','experience')]
    before=deepcopy(products)
    consultation_options(focus,products,tools)
    assert products==before
    assert ('available_introductions' in focus)==visible
    if visible:
        assert focus['available_introductions']['options']==[{
            'product_id':'b','relationships':['inspected_this_turn'],
            'ordered_package_sizes':[8],'latest_execution':{'complete':False}}]
