from copy import deepcopy
from types import SimpleNamespace

import pytest

from beta.advisor_context import consultation_options, conversation_focus, delivery_progress, guest_focus, prepare_advisor_context
from beta.catalog_actions import Present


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
