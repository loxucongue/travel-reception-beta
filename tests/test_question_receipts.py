from sqlalchemy import select

from test_boundaries import client, create_session, env
from beta.advisor_context import conversation_focus, guest_focus
from beta.catalog_actions import Present
from beta.catalog_execution import CatalogExecutor
from beta.consultation import record_reply
from beta.customer_events import receive_customer
from beta.db import Record, uid


def test_asked_topics_are_optional_session_local_receipts(env):
    _,release,session=create_session(client(env))
    with env[1]() as db:
        owner=db.get(Record,session['id'])
        receive_customer(db,owner,'想看雪','2026-12-12T07:20:00Z')
        args={'kind':'consultation','customer_message':'几位一起去？','asked_for':['party_size','party_size']}
        executor=CatalogExecutor(db,owner,release['data'],owner.revision)
        key=uid()
        result=executor.execute('present',args,key)
        assert result['turn_complete']
        executor.execute('present',args,key)
        receive_customer(db,owner,'能住雪乡吗？','2026-12-12T07:22:00Z')
        db.commit()
    with env[1]() as db:
        owner=db.get(Record,session['id'])
        trip=db.get(Record,owner.payload['trip_id'])
        assert not (trip.payload.get('party_size') or {}).get('value')
        history=list(db.scalars(select(Record).where(Record.owner==owner.id,Record.kind=='message')
                                .order_by(Record.created_at,Record.id)))
        for timed in (True,False):
            p=conversation_focus(history,timed=timed)['progress']
            assert p['already_asked']=={'party_size':{'latest_message':result['message_id'],
                'times_in_recent_history':1,'later_guest_messages':1}}
        record_reply(db,owner,{'kind':'reply','asked_for':['dates'],'follow_up':'哪天？'},result['message_id'])
        assert db.get(Record,result['message_id']).payload['asked_for']==['party_size']
        denied=CatalogExecutor(db,owner,release['data'],owner.revision).execute('present',
            dict(args,asked_for=['dates'],answer_to='absent'),uid())
        assert denied['status']=='not_applicable'
        assert 'dates' not in conversation_focus(history)['progress']['already_asked']


def test_questions_do_not_promote_assumptions_or_create_tasks():
    assert not Present(kind='consultation',customer_message='好').asked_for
    context={'trip':{'pending_questions':[{'topic':'cost','source_id':'ev','remaining':'确认儿童费用',
             'status':'partial','quote':'guest wording','answer_id':'a'}]},'unfinished_help':[{'source_id':'m'}]}
    p=guest_focus(context,{'policy':{},'modes':{'here':{'proactive_contact':False}},'tools':[]},'here')
    assert p['concerns_to_review']==[dict(topic='cost',source_id='ev',quote='guest wording',status='partial',remaining='确认儿童费用')]
    assert p['outstanding_promises']==[dict(source_id='m',status='pending')]
    assert p['checks_started_task_ids']==[]
    assert p['contact']['blocked']=='external_contact_invitation_disabled'


def test_only_verified_work_belongs_to_checks_in_progress():
    data={'trip':{},'unfinished_help':[dict(source_id='shared',task_id='task_'+s,status=s)
              for s in ('claimed','pending','needs_review','checking')]}
    p=guest_focus(data,{'policy':{},'modes':{'here':{'proactive_contact':False}},'tools':[]},'here')
    assert p['checks_started_task_ids']==['task_checking']


def test_current_date_meaning_outlives_a_stale_topic_name():
    claim={'state':'known','value':{'meaning':'return','place':'','relation':'not_after'},
           'evidence':[{'source_kind':'customer_event','source_id':'m','quote':'back by Friday'}]}
    cfg={'tools':[],'policy':{},'modes':{'m':{'proactive_contact':True}}}
    def project():
        return guest_focus({'trip':{'dates':{'leave_city':claim}}},cfg,'m')['guest_sources'][0]
    row=project()
    assert row['field']=='dates' and row['event']=='return' and row['place']==''
    assert 'local departure day' in row['unconfirmed'] and row['guest_evidence']['words']=='back by Friday'
    claim['value']['place']='London'
    assert 'unconfirmed' not in project() and project()['place']=='London'


def test_concern_quote_suffices_only_when_known_and_backed_by_this_guest(env):
    import pytest
    from beta.catalog_execution import SourceExcerptMismatch
    from beta.catalog_actions import UpdateTrip
    _,release,session=create_session(client(env))
    with env[1]() as db:
        owner=db.get(Record,session['id'])
        guest=receive_customer(db,owner,'不住雪乡可以吗？','2026-12-12T07:20:00Z')
        executor=CatalogExecutor(db,owner,release['data'],owner.revision)
        args=dict(field='concerns',topic='stay',state='known',source_id=guest.id,quote='不住雪乡可以吗？')
        with pytest.raises(ValueError):
            UpdateTrip(**dict(args,state='inferred'))
        with pytest.raises(ValueError):
            UpdateTrip(**dict(args,field='party_size',topic=''))
        with pytest.raises(SourceExcerptMismatch):
            executor.execute('update_trip',dict(args,quote='怕冷'),uid())
        assert executor.execute('update_trip',args,uid())['status']=='success'
        trip=db.get(Record,owner.payload['trip_id']).payload
        assert trip['concerns']['stay']['value']==args['quote']
        assert trip['pending_questions'][0]['source_id']==guest.id


def test_one_sentence_two_promises_only_one_is_being_checked():
    from types import SimpleNamespace

    cfg = {'policy':{},'modes':{'here':{'proactive_contact':False}},'tools':[]}
    history = [SimpleNamespace(id='reply',payload={'role':'assistant','content':'我可以問問車次和住宿。'}),
               SimpleNamespace(id='now',payload={'role':'user','content':'您好！很高興認識你'})]
    tasks = [dict(source_id='other', task_id=str(i), status='pending') for i in range(4)]
    tasks += [dict(source_id='reply',task_id='train',status='pending'),
              dict(source_id='reply',task_id='hotel',status='checking')]
    data = dict(trip={}, unfinished_help=tasks, conversation_focus=conversation_focus(history))
    p = guest_focus(data, cfg, 'here')
    assert p['exchange']['previous_reply_position'] == 1
    assert p['exchange']['previous_reply_work'] == [
        dict(work_id='train',receipt='pending',checking_evidenced=False),
        dict(work_id='hotel',receipt='checking',checking_evidenced=True)]
    assert [r['task_id'] for r in p['outstanding_promises']][:2] == ['train','hotel']
    assert p['checks_started_task_ids'] == ['hotel']
    tasks[-1]['status'] = 'needs_review'
    p = guest_focus(data, cfg, 'here')
    assert p['checks_started_task_ids'] == []
    assert not any(r['checking_evidenced'] for r in p['exchange']['previous_reply_work'])
    history.insert(1,SimpleNamespace(id='later',payload={'role':'assistant','content':'等您消息'}))
    data['conversation_focus'] = conversation_focus(history)
    assert 'previous_reply_work' not in guest_focus(data,cfg,'here')['exchange']
