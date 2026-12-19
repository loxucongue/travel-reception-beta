from beta.advisor_service import prepare_contact_method, scheduled_menu
from test_advisor_service_focus import context, exercise, menu


def test_timer_exposes_help_and_wait_together_only_after_permission_and_receipt():
    snap=exercise()
    ctx=dict(context(),conversation_focus={'progress':{'trigger':'followup'}},recorded_introductions=[])
    assert not prepare_contact_method(snap,'sales',ctx)
    assert prepare_contact_method(snap,'sales',ctx,quote_timer=True)
    snap['config']['delivery_choices']['short_replies']['save']={
        'topic':'','after_quote':True,'text':{'en':'Compare the estimates'}}
    available=scheduled_menu(menu(snap,dict(ctx,_prepared_contact=True)),snap['config'])
    assert {'quick_reply','wait'} <= {t['function']['name'] for t in available}
    for change in (dict(_invitation_permission='declined'),dict(active_release_id='different'),
                   dict(human_control=True),dict(recorded_contact_invitations=[{}]),
                   dict(invitation_history={'has_older':True}),dict(recent_quote_displays=[])):
        assert not prepare_contact_method(snap,'sales',dict(ctx,**change),quote_timer=True)

def test_method_in_this_request_requires_no_second_load_and_never_changes_permission():
    from beta.catalog_runtime import model_input
    snap=exercise()
    snap['config']['modes']['sales']['core_skills']=['contact']
    snap['config']['skills']['contact']['auto_events']=['guest_message']
    ctx=context()
    active=set()
    text,_=model_input(snap,'sales',ctx,resolved_methods=active)
    assert 'contact' in active and 'contact' in text
    def offer(**extra):
        wire=menu(snap,dict(ctx,**extra))
        return any('invitation' in t['function']['parameters']['properties'] for t in wire)
    assert offer(_resolved_methods=active)
    assert not offer(_resolved_methods=set())
    assert not offer(_resolved_methods=active,active_release_id='not-the-same')
    assert not offer(_resolved_methods=active,recorded_introductions=[])
    assert not offer(_resolved_methods=active,_invitation_permission='declined')
    assert not offer(_resolved_methods=active,recorded_contact_invitations=[{}])
