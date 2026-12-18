"""Verify final writes, not just the options in a model request."""
import asyncio
import pytest
import json

from beta.catalog_runtime import reception
from beta.db import Job, Record
from test_advisor_service import trial
from test_advisor_delivery import agent, messages
from test_advisor_execution_receipts import env
from test_guided_delivery import records


def test_timer_cannot_collect_documents_by_supplying_arbitrary_offer_copy(env):
    snap=trial()
    with env[0]() as db:
        job=db.get(Job,'j')
        job.kind='followup'
        job.payload={**job.payload,'purpose':'contact_invitation'}
        db.flush()
        result=agent(db,snap).execute('present',dict(kind='consultation',display_language='en',
             customer_message='Please send documentation.',invitation='line'),'injected')
        assert result['reason']=='choose_reviewed_offer_or_wait'
        assert not messages(db) and not records(db,'presentation')


def test_ordinary_customer_question_still_allows_free_answer(env):
    snap=trial()
    with env[0]() as db:
        result=agent(db,snap).execute('present',dict(kind='consultation',display_language='en',
              customer_message='Which part would you like to see?',asked_for=['interests']),'asked')
        assert result['status']=='success' and messages(db)[0].payload['content']=='Which part would you like to see?'


def test_clarify_only_the_visible_scoped_question_and_keep_script(env):
    from beta.advisor_service import continuation, short_menu, short_action
    from beta.catalog_release import compile_catalog_release
    from test_guided_delivery import fixture_data
    cfg, graph = fixture_data()
    desk = cfg['delivery_choices']
    desk['self_service'] = True
    desk['short_replies'] = trial()['config']['delivery_choices']['short_replies']
    desk['answers'] = {k:v for k,v in desk['answers'].items() if not v.get('promise_here')}
    line = desk['answers']['document']
    line['fields_only'] = True
    desk['answers']['clarify'] = dict(line)
    line['clarify_with'] = 'clarify'
    snap = compile_catalog_release(cfg,graph,trial=True)
    with env[0]() as db:
        e = agent(db,snap)
        args = dict(kind='reply', ids=['route'], display_language='zh', chinese_script='Hant',
                    reply_fields=['answer.document'])
        assert e.execute('present',args,'ask')['status']=='success'
        prior = continuation(snap,'sales',messages(db))
        assert prior=={'locale':'zh_hant','clarification':'clarify'}
        assert 'clarification' not in continuation(dict(snap,digest='changed'),'sales',messages(db))
        assert 'clarification' not in continuation(snap,'platform',messages(db))
        props = short_menu(snap['config'],{},prior)['function']['parameters']['properties']
        name, choice, error = short_action(dict(choice='answer.clarify',locale='same'),props,snap['config'])
        assert not error and name=='present' and choice['chinese_script']=='Hant'
        assert choice['ids']==['route'] and choice['reply_fields']==['answer.clarify']
        assert short_action(dict(choice='party',locale='en'),props,snap['config'])[1]['display_language']=='en'
        assert short_action(dict(choice='answer.document',locale='same'),props,snap['config'])[2]
        assert e.execute(name,choice,'next')['status']=='success'
        assert 'clarification' not in continuation(snap,'sales',messages(db))


def test_empty_focus_does_not_create_a_desk():
    from beta.advisor_service import brief
    assert brief({}, 'sales', {}, None) is None


def test_reviewed_terms_cannot_be_changed_by_unverified_prefix_or_suffix(env):
    from beta.catalog_release import compile_catalog_release
    from test_guided_delivery import fixture_data
    cfg, graph = fixture_data()
    cfg['delivery_choices']['answers']['document']['fields_only'] = True
    cfg['delivery_choices']['answers']['terms']['fields_only'] = True
    snap = compile_catalog_release(cfg, graph, trial=True)
    with env[0]() as db:
        e = agent(db, snap)
        args = dict(kind='reply', ids=['route'], display_language='en',
                    reply_fields=['answer.terms', 'answer.document'])
        for key in ('related_advice', 'follow_up'):
            selection = args if key == 'related_advice' else dict(args, reply_fields=['answer.terms'])
            rejected = e.execute('present', dict(selection, **{key:'That proves you qualify.'}), key)
            assert rejected['reason'] == 'reviewed_fields_only' and rejected['retryable']
            assert not messages(db) and not records(db, 'presentation') and not records(db, 'deliverable')
        assert e.execute('present', args, 'verified')['status'] == 'success'
        message, = messages(db)
        assert 'Which document type?' in message.payload['content']
        assert message.payload['asked_for'] == ['travel_document_type']


@pytest.mark.parametrize('another', [False, True])
def test_card_completion_stops_extra_model_claims(env,monkeypatch,another):
    # The scope and source checks have separate tests. Here a successful
    # model-selected presentation must end the turn without another request.
    from beta import advisor_service
    sessions,_=env
    snap=trial()
    with sessions() as db:
        db.get(Record,'r').payload=snap
        db.commit()

    def delivered(service,product,language,section,sections):
        assert product=='r' and section=='room'
        return dict(kind='recommendation',status='success',cards=[],detail={'key':section})
    monkeypatch.setattr(advisor_service,'show',delivered)
    calls=[]
    class Provider:
        def __init__(self,profile):pass
        async def stream(self,system,history,tools,*args,**kwargs):
            calls.append(True)
            if len(calls)==1:
                assert 'show_detail' in {t['function']['name'] for t in tools}
                yield dict(type='tool',name='show_detail',id='card',arguments=json.dumps(dict(
                    product_id='r',display_language='zh',section='room',more_questions=another)))
            else:
                assert another and len(calls)==2
                yield dict(type='tool',name='quick_reply',id='follow',arguments=json.dumps(dict(
                    choice='party',locale='en')))
    asyncio.run(reception(sessions,'j',Provider))
    with sessions() as db:
        job=db.get(Job,'j')
        assert job.status=='completed' and not job.result['sent']
        if another:
            assert len(calls)==2 and len(records(db,'presentation'))==1
            assert messages(db)[0].payload['content']=='How many?'
            return
        assert job.result['action']=='shared_card'
        assert db.get(Record,job.result['presentation_id']).owner==job.owner
        assert not messages(db) and len(calls)==1
