"""Exercise the wire contract, current-price binding and committed desk records."""
import pytest
from sqlalchemy import select

from beta.advisor_delivery import DeliveryPresent, GuidedPresent, public_basis, visible_contracts
from beta.advisor_desk import Action, act
from beta.business_clock import frozen_business_time
from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.catalog_service import CatalogService
from beta.consultation import work_receipt
from beta.db import Record, put
from beta.presentation_context import model_tool_result
from test_advisor_delivery import agent, line, messages, setup
from test_advisor_execution_receipts import env
from test_sales_quote_options import catalogue, QUERY


def fixture_data():
    config, graph = setup()
    fares = catalogue()
    graph['entities'].extend(fares['entities'])
    graph['prices'] = fares['prices']
    config['party_comparison'] = True
    delivery = config['delivery_choices']
    delivery.update(guided_delivery=True, combined_answers=True)
    route = CatalogService(graph, mode='sales').entities['route']
    for name, text, action in (
        ('terms', 'Terms for this route', {}),
        ('meals', 'I will check meal arrangements.', {'promise_here':True}),
        ('room', 'I will check the room.', {'promise_here':True}),
        ('document', 'Which document type?', {'ask_for':'travel_document_type'})):
        delivery['answers'][name] = dict(product_id='route', modes=['sales'],
            public_digest=public_basis(route), dimensions=['fare_guide_language'],
            fact_ids=['route-guide'], text=line(text), **action)
    return config, graph


def snapshot():
    return compile_catalog_release(*fixture_data(), trial=True)


def records(db, kind):
    return list(db.scalars(select(Record).where(Record.owner=='s', Record.kind==kind)))


def test_only_guided_wire_supports_mixed_promises_and_old_configuration_does_not_change():
    def props(snap):
        wire=visible_contracts(release_tool_contracts(snap),snap['config'],'sales',{})
        return {v['function']['name']:v['function']['parameters']['properties'] for v in wire}

    old, graph = setup()
    old['delivery_choices']['combined_answers']=True
    legacy = compile_catalog_release(old,graph,trial=True)
    old['delivery_choices']['guided_delivery']=False
    assert compile_catalog_release(old,graph,trial=True)==legacy
    assert 'commitment' not in props(legacy)['present']
    current = props(snapshot())
    for tool in ('present','consult_guest'):
        assert {'commitment','other_commitments'} <= current[tool].keys()
    assert 'customer_message' not in current['present']
    assert 'related_advice' not in current['consult_guest']


@pytest.mark.parametrize('bad', [{'guided_delivery':False}, {'combined_answers':False},
                                 {'ask_for':'channel'}, {'ask_for':'unknown'}])
def test_incompatible_actions_cannot_be_frozen(bad):
    config, graph = fixture_data()
    delivery = config['delivery_choices']
    (delivery['answers']['document'] if 'ask_for' in bad else delivery).update(bad)
    with pytest.raises(ValueError):
        compile_catalog_release(config,graph,trial=True)


@pytest.mark.parametrize('prose', ['related_advice','follow_up'])
@pytest.mark.parametrize('scope', ['current_trip','reference'])
def test_no_generated_claims_even_when_a_comparison_failed(env, prose, scope):
    factory,_=env
    snap=snapshot()
    with frozen_business_time('2027-02-16T12:00:00+08:00'), factory() as db:
        e=agent(db,snap)
        result=e.execute('quote',dict(QUERY,query_scope=scope),'price')
        view=model_tool_result('quote',QUERY,result,snapshot=snap,mode='sales')
        assert 'comparison_delivery' in view
        for n,text in enumerate(['Same car and hotel guaranteed', 'Can I help?']):
            refused=e.execute('present',dict(kind='reply',quote_source_id='price',
                reply_fields=['answer.meals'], **{prose:text}),f'bad{n}')
            assert refused['reason']=='comparison_needs_sourced_fields'
            assert refused['retryable'] and not refused['state_changed']
        assert not records(db,'presentation') and not records(db,'deliverable') and not messages(db)


@pytest.mark.parametrize('language,script,prefix',[('zh','Hans','简'),('zh','Hant','繁'),('en',None,'English')])
def test_actual_comparison_and_approved_question_and_two_checks_commit_together(env,language,script,prefix):
    factory,_=env
    snap=snapshot()
    with frozen_business_time('2027-02-16T12:00:00+08:00'), factory() as db:
        e=agent(db,snap)
        calc=e.execute('quote',QUERY,'price')
        view=model_tool_result('quote',QUERY,calc,snapshot=snap,mode='sales')
        options=view['direct_answers']['reply_fields']
        assert options['answer.meals']['creates'] and options['answer.document']['asks']=='travel_document_type'
        assert not records(db,'deliverable')
        args=dict(kind='reply', quote_source_id='price', display_language=language,
                  reply_fields=['answer.terms','answer.meals','answer.room','answer.document'])
        if script:
            args['chinese_script']=script
        assert e.execute('present',dict(args,invitation='line'),'both')['reason']=='multiple_closing_questions'
        assert e.execute('present',dict(args,asked_for=['dates']),'tag')['reason']=='question_tag_mismatch'
        assert e.execute('present',dict(args,reply_fields=['answer.meals','answer.offer']),'wrong')['status']=='insufficient_data'
        assert not records(db,'deliverable') and not records(db,'presentation') and not messages(db)
        result=e.execute('present',args,'answer')
        db.commit()
        assert result['status']=='success' and not result['delivery_confirmed']
        assert e.execute('present',args,'answer')==result
        assert e.execute('present',args,'repeat')['already_presented']
        assert len(records(db,'presentation'))==1
        msg,=messages(db)
        assert msg.payload['asked_for']==['travel_document_type']
        for expected in ('10780','10580','200',prefix+' Terms for this route',prefix+' Which document type?'):
            assert expected in msg.payload['content']
        tasks=records(db,'deliverable')
        assert len(tasks)==2 and {task.payload['excerpt'] for task in tasks}=={
            prefix+' I will check meal arrangements.',prefix+' I will check the room.'}
        assert {task.payload['topic'] for task in tasks}=={'answer.meals','answer.room'}
        for task in tasks:
            assert task.payload['source_id']==msg.id and task.payload['excerpt'] in msg.payload['content']
            assert task.payload['channel']=='here' and work_receipt(db,db.get(Record,'s'),task)=='pending'
        assert not records(db,'contact_invitation')


def test_scope_and_free_commitments_in_a_mixed_reply(env):
    factory,_=env
    snap=snapshot()
    first='I will confirm the meal arrangements.'
    second='I will check the room type.'
    args=dict(kind='reply',ids=['r'],reply_fields=['answer.offer'],
              related_advice=f'{first} {second} Which travel document?',
              asked_for=['travel_document_type'],commitment={'excerpt':first},
              other_commitments=[{'excerpt':second}])
    with pytest.raises(ValueError):
        DeliveryPresent.model_validate(args)
    for bad in (dict(args,commitment={'excerpt':'not in this reply'}),
                dict(args,other_commitments=[{'excerpt':first}]),
                dict(args,other_commitments=[{'excerpt':'not in this reply'}])):
        with pytest.raises(ValueError):
            GuidedPresent.model_validate(bad)
    with factory() as db:
        e=agent(db,snap)
        result=e.execute('present',args,'mixed')
        assert result['status']=='success'
        msg,=messages(db)
        assert msg.payload['asked_for']==['travel_document_type']
        assert msg.payload['content'].startswith(args['related_advice'])
        assert {t.payload['excerpt'] for t in records(db,'deliverable')}=={first,second}
        db.rollback()
        assert not messages(db) and not records(db,'deliverable')


def test_no_automatic_task_for_a_conditional_offer_or_unselected_field(env):
    factory,_=env
    with factory() as db:
        e=agent(db,snapshot())
        args=dict(kind='reply',ids=['route'],reply_fields=['answer.terms'],
                  related_advice='I can check if you want.',follow_up='When can you go?',asked_for=['dates'])
        assert e.execute('present',args,'offer')['status']=='success'
        msg,=messages(db)
        assert msg.payload['asked_for']==['dates']
        assert not records(db,'deliverable') and not records(db,'contact_invitation')


def test_a_pending_review_is_not_a_promise_and_one_completed_check_does_not_complete_the_others(env):
    factory,_=env
    with frozen_business_time('2027-02-16T12:00:00+08:00'), factory() as db:
        e=agent(db,snapshot())
        put(db,'message',{'role':'user','content':'團費和午餐？朋友70歲，房間呢？'},owner='s',id='current')
        actor=put(db,'user',{'role':'admin'},id='reviewer')
        db.flush()
        e.execute('update_trip',dict(field='concerns',topic='eligibility',quote='朋友70歲',
            concern_product='route',source_id='current',state='known',request_review=True),'request')
        e.execute('quote',QUERY,'fare')
        args=dict(kind='reply',quote_source_id='fare',answer_to='eligibility',remaining='document type',
                  reply_fields=['answer.terms','answer.meals','answer.room','answer.document'])
        result=e.execute('present',args,'combined')
        db.commit()
        tasks={task.payload['topic']:task for task in records(db,'deliverable')}
        assert set(tasks)=={'eligibility','answer.meals','answer.room'}
        assert tasks['eligibility'].payload['purpose']=='verify_request'
        assert tasks['eligibility'].payload['source_id']=='current'
        assert tasks['answer.meals'].payload['source_id']==result['message_id']
        question,=db.get(Record,'t').payload['pending_questions']
        assert question['status']=='partial' and question['remaining']=='document type'
        assert messages(db)[0].payload['asked_for']==['travel_document_type']
        s=db.get(Record,'s')
        meal=tasks['answer.meals']
        act(db,s,actor,Action(action='done',request_id='meal-result',revision=s.revision,
                              target=meal.id,version=meal.revision,evidence='Rehearsal confirmation'))
        db.commit()
        assert work_receipt(db,s,meal)=='done'
        assert work_receipt(db,s,tasks['answer.room'])=='pending'
        assert work_receipt(db,s,tasks['eligibility'])=='pending'
        assert not result['delivery_confirmed']


def test_wrong_introduction_call_leaves_no_display_then_retries(env):
    factory,_=env
    with factory() as db:
        e=agent(db,snapshot())
        args=dict(kind='introduction',ids=['r'],display_language='zh')
        bad=e.execute('present',dict(args,follow_up='When?',asked_for=['dates']),'failed')
        assert bad['retryable'] and not bad['state_changed']
        assert not records(db,'presentation') and not messages(db)
        result=e.execute('present',args,'retry')
        assert result['complete'] and not result['delivery_confirmed']
        assert len(records(db,'presentation'))==1 and not records(db,'deliverable')
