"""The available service and the guest-visible request are separate decisions."""
from copy import deepcopy

import pytest

from beta.advisor_service import scheduled_menu
from beta.followup_context import review_instruction, REVIEW_INSTRUCTION
from beta.turn_brief import tool_menu


@pytest.mark.parametrize('signals', [
    {'_invitation_permission': {'blocked':'contact_refused'}},
    {'recorded_contact_invitations':[{'id':'earlier'}]},
    {'invitation_history':{'has_older':True}},
    {'advisor_collaboration':{'control':'advisor'}},
    {'human_control':True},
])
def test_timer_protects_closed_opportunity(signals):
    assert 'closed' in review_instruction('contact_invitation', signals)
    assert review_instruction('value_followup', signals)==REVIEW_INSTRUCTION


def test_a_first_offer_need_not_be_urgent():
    assert 'first offer' in review_instruction('contact_invitation', {})
    assert 'wait' in review_instruction('contact_invitation', {})


def menu(allowed=True,*,priced=True,gap=None):
    text=lambda zh,en: {'zh_hans':zh,'en':en,'zh_hant':zh}
    channel=dict(name='A',question=text('留{channel}好吗？','Share {channel}?'),display=text('甲','A'))
    choices=dict(self_service=True,channels={'a':channel,'b':dict(channel,name='Hidden')},
        short_replies={
            'compare':dict(topic='',after_quote=True,text=text('对比费用','Compare costs')),
            'share':dict(topic='',after_quote=False,text=text('转给朋友','For friends')),
            'dates':dict(topic='dates',text=text('问日期','When?'))})
    props={'customer_message':{'type':'string','description':'Answer'}}
    if allowed:
        props['invitation']={'type':'string','enum':['a']}
    tools=[{'function':{'name':'consult_guest','description':'Offer','parameters':{'properties':props}}}]
    initial=deepcopy(tools)
    ctx={'_continuity':{'locale':'zh_hans'},'active_release_id':'r',
         'recent_quote_displays':[dict(product_id='route',release_id='r',has_price=priced)]}
    out=tool_menu(tools,{'tools':[],'delivery_choices':choices},ctx,gap=gap)
    assert initial==tools
    return out,{'delivery_choices':choices}


def test_only_offered_actions_visible_in_the_correct_language_and_timer():
    out,config=menu()
    speech=next(t['function'] for t in out if t['function']['name']=='consult_guest')
    invitation=speech['parameters']['properties']['invitation']
    assert invitation['enum']==['a'] and '留甲好吗？' in invitation['description']
    assert 'Hidden' not in str(out)
    [quick]=scheduled_menu(out,config)
    schema=quick['function']['parameters']
    assert schema['properties']['choice']['enum']==['compare']
    assert '对比费用' in str(schema) and '转给朋友' not in str(schema)
    assert schema['required'].count('invitation')==1


def test_unavailable_channel_removes_both_preview_and_service_action():
    out,config=menu(False)
    assert '留甲好吗' not in str(out) and '对比费用' not in str(out)
    assert not scheduled_menu(out,config)
    assert 'No invitation is available' in str(out)
    assert 'permitted invitation ID' not in str(out)


@pytest.mark.parametrize('priced,gap',[(False,None),(True,{'ids':['other']})])
def test_no_fare_service_on_a_gap_but_nonprice_help_is_preserved(priced,gap):
    out,config=menu(priced=priced,gap=gap)
    assert '对比费用' not in str(out) and '转给朋友' in str(out)
    assert not scheduled_menu(out,config)


def test_no_invitation_in_a_mixed_unpriced_reply_even_after_schema_projection():
    props={'kind':{'enum':['reply']},'related_advice':{'description':''},'follow_up':{'description':''}}
    offered=[{'function':{'name':'present','description':'','parameters':{'properties':props}}}]
    [tool]=tool_menu(offered,{'tools':[],'delivery_choices':{'self_service':True}},
        {'recorded_contact_invitations':[{'id':'seen'}]},gap={'ids':['route']})
    fields=tool['function']['parameters']['properties']
    assert 'follow_up' not in fields and 'invitation' not in fields
    assert 'No contact requests' in fields['related_advice']['description']
    assert 'independent answer' in fields['related_advice']['description']
