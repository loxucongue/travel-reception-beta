from concurrent.futures import ThreadPoolExecutor
from datetime import date
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
import pytest
from beta.db import Base, Record, put
from beta.domain import TripNeeds
from beta.catalog import Catalog, Entity
from beta.catalog_actions import read_call
from beta.catalog_execution import CatalogExecutor

E = {'source_id':'original','source_kind':'business_document','quote':'day'}


@pytest.fixture
def context(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'test.db'))
    Base.metadata.create_all(engine)
    factory=sessionmaker(engine,expire_on_commit=False)
    with factory() as db:
        trip=put(db,'trip',TripNeeds(customer_id='customer').model_dump(mode='json'),id='trip')
        session=put(db,'session',{'trip_id':trip.id,'release_id':'release','mode':'platform'},id='session')
        put(db,'message',{'role':'user','content':'We are 3 adults. Please replace day two.'},owner=session.id,id='message')
        db.commit()
    modules=[Entity(id=id,kind='module',names={'en':id},evidence=[E],status='approved',source_version='v1') for id in ('a','b','c')]
    snapshot={'catalog':Catalog(entities=modules).model_dump(mode='json'),'digest':'frozen','config':{
        'tools':['search_catalog','read_catalog','revise_plan','check_plan','update_trip','present','schedule_followup','handoff'],
        'skills':{},'modes':{'platform':{'proactive_contact':False}},'policy':{'daily_followups':1}}}
    return factory,snapshot


def execute(context, name, args, call_id='call'):
    factory,snapshot=context
    with factory() as db:
        session=db.get(Record,'session')
        result=CatalogExecutor(db,session,snapshot,session.revision).execute(name,args,call_id)
        db.commit()
        return result


def test_source_excerpt_error_is_repairable_without_weakening_provenance(context):
    from beta.catalog_execution import SourceExcerptMismatch
    args={'field':'party_size','value':3,'state':'known','source_id':'message','quote':'We have three adults'}
    with pytest.raises(SourceExcerptMismatch) as caught:
        execute(context,'update_trip',args,'bad-quote')
    result=caught.value.tool_result
    assert result['status']=='invalid_arguments' and result['state_changed'] is False
    assert result['source_excerpt']=='We are 3 adults. Please replace day two.'
    factory,_=context
    with factory() as db:
        assert db.get(Record,'trip').payload['party_size']['state']=='unknown'
        foreign=put(db,'message',{'role':'user','content':'Private other conversation'},owner='other')
        foreign_id=foreign.id;db.commit()
    with pytest.raises(ValueError) as other:
        execute(context,'update_trip',{**args,'source_id':foreign_id},'cross-session')
    assert other.value.tool_result['code']=='invalid_customer_source'
    assert 'Private other conversation' not in str(other.value.tool_result)
    corrected=execute(context,'update_trip',{**args,'quote':'We are 3 adults'},'corrected')
    assert corrected['status']=='success' and corrected['claim']['value']==3


def test_local_plan_replacement_keeps_other_days_and_survives_reopen(context):
    plan=execute(context,'revise_plan',{'operation':'create','module_ids':['a','b'],'expected_version':0},'create')['plan']
    revised=execute(context,'revise_plan',{'plan_id':plan['id'],'operation':'replace','position':1,'module_ids':['c'],'expected_version':1},'edit')['plan']
    assert [i['module_id'] for i in revised['items']]==['a','c']
    with pytest.raises(ValueError,match='version'):
        execute(context,'revise_plan',{'plan_id':plan['id'],'operation':'remove','position':0,'expected_version':1},'stale')
    # Same call ID returns its original outcome, not another mutation.
    again=execute(context,'revise_plan',{'plan_id':plan['id'],'operation':'replace','position':1,'module_ids':['c'],'expected_version':1},'edit')['plan']
    assert again==revised


def test_local_edits_preserve_assumptions_unless_explicitly_replaced(context):
    original = execute(context,'revise_plan',{'operation':'create','module_ids':['a','b'],
        'assumptions':['Transport connection still needs confirmation']},'original')['plan']
    revised = execute(context,'revise_plan',{'plan_id':original['id'],'operation':'replace',
        'position':1,'module_ids':['c'],'expected_version':1},'replacement')['plan']
    assert revised['assumptions'] == original['assumptions']
    assert [i['module_id'] for i in revised['items']] == ['a','c']
    cleared = execute(context,'revise_plan',{'plan_id':original['id'],'operation':'insert',
        'position':2,'module_ids':['b'],'expected_version':2,'assumptions':[]},'clear')['plan']
    assert cleared['assumptions'] == []
    factory,_ = context
    with factory() as db:
        histories = list(db.scalars(select(Record).where(Record.kind=='plan_history').order_by(Record.created_at)))
        assert [h.payload['assumptions'] for h in histories] == [original['assumptions'], original['assumptions']]
        assert db.get(Record,original['id']).payload == cleared


def test_saved_plan_permission_is_checked_and_denial_is_recorded(context):
    from beta.catalog import ScopedRule
    plan=execute(context,'revise_plan',{'operation':'create','module_ids':['a','b']},'create')['plan']
    factory,snapshot=context
    snapshot['rules']=[ScopedRule(id='deny',key='tool:check_plan',value=False,kind='permission',
        scope={'product_ids':['b']},evidence=[E],status='approved').model_dump(mode='json')]
    result=execute(context,'check_plan',{'plan_id':plan['id'],'holiday_days':10},'denied')
    assert result['reason']=='tool_permission_denied'
    with factory() as db:
        assert db.get(Record,'denied').payload['result']==result


def test_local_edit_preserves_constraints_and_unresolved_items(context):
    from beta.domain import Claim
    plan=execute(context,'revise_plan',{'operation':'create','module_ids':['a','b']},'new-plan')['plan']
    factory,_=context
    constraint=Claim(value='Keep departure flight',state='known',
        evidence=[{'source_id':'message','source_kind':'customer_event','quote':'Please replace day two.'}]).model_dump(mode='json')
    with factory() as db:
        row=db.get(Record,plan['id'])
        row.payload={**row.payload,'constraints':{'departure':constraint},'unconfirmed':['Operator must confirm connection']}
        db.commit()
    revised=execute(context,'revise_plan',{'plan_id':plan['id'],'operation':'remove',
        'position':1,'expected_version':1},'local-remove')['plan']
    assert revised['constraints']=={'departure':constraint}
    assert 'Operator must confirm connection' in revised['unconfirmed']
    assert [i['module_id'] for i in revised['items']]==['a']


def test_missing_edit_position_never_silently_removes_first_day(context):
    plan=execute(context,'revise_plan',{'operation':'create','module_ids':['a','b']},'new-plan')['plan']
    with pytest.raises(ValueError,match='explicit zero-based position'):
        execute(context,'revise_plan',{'plan_id':plan['id'],'operation':'remove','expected_version':1},'missing-position')
    factory,_=context
    with factory() as db:
        assert db.get(Record,plan['id']).payload==plan


def test_typed_needs_and_source_evidence(context):
    args={'field':'party_size','value':3,'state':'known','source_id':'message','quote':'3 adults'}
    assert execute(context,'update_trip',args)['claim']['value']==3
    with pytest.raises(ValueError): execute(context,'update_trip',{**args,'value':'3'},'wrong-type')
    with pytest.raises(ValueError): execute(context,'update_trip',{**args,'quote':'six'},'wrong-source')


def test_customer_count_range_survives_plan_and_later_exact_correction(context):
    factory,_=context
    with factory() as db:
        put(db,'message',{'role':'user','content':'2 to 3 people, at most 10 days'},owner='session',id='bounds')
        db.commit()
    args={'field':'party_size','state':'known','source_id':'bounds','quote':'2 to 3 people','value':{'min':2,'max':3}}
    assert execute(context,'update_trip',args,'range')['claim']['value']=={'min':2,'max':3}
    plan=execute(context,'revise_plan',{'operation':'create','module_ids':['a'],'bind_needs':[{'field':'party_size'}]},'range-plan')['plan']
    assert plan['constraints']['party_size']['value']=={'min':2,'max':3}
    assert execute(context,'update_trip',{'field':'duration','state':'known','source_id':'bounds',
        'quote':'at most 10 days','duration_details':{'days':{'min':None,'max':10}}},'duration-range')['claim']['value']=={'days':{'min':None,'max':10},'scope':'unspecified'}
    with factory() as db:
        put(db,'message',{'role':'user','content':'Now confirmed, two people.'},owner='session',id='exact')
        db.commit()
    execute(context,'update_trip',{**args,'source_id':'exact','quote':'two people','value':2},'exact-count')
    check=execute(context,'check_plan',{'plan_id':plan['id']},'check-range')
    assert check['needs_reassessment']
    assert check['customer_conditions'][0]['saved']['value']=={'min':2,'max':3}
    assert check['customer_conditions'][0]['current']['value']==2


@pytest.mark.parametrize('value',[{'min':3,'max':2},{'min':None,'max':None},{'min':True,'max':3},{'min':'2','max':3},{'min':0,'max':3}])
def test_invalid_count_bounds_do_not_mutate_needs(context,value):
    with pytest.raises(ValueError):
        execute(context,'update_trip',{'field':'party_size','state':'known','source_id':'message','quote':'3 adults','value':value})
    factory,_=context
    with factory() as db:assert db.get(Record,'trip').payload['party_size']['state']=='unknown'


def test_plan_binds_selected_customer_needs_and_reports_later_changes(context):
    execute(context,'update_trip',{'field':'party_size','value':3,'state':'known',
        'source_id':'message','quote':'3 adults'},'record-three')
    plan=execute(context,'revise_plan',{'operation':'create','module_ids':['a','b'],
        'bind_needs':[{'field':'party_size'}]},'plan-three')['plan']
    assert list(plan['constraints'])==['party_size']
    assert plan['constraints']['party_size']['value']==3
    assert plan['constraints']['party_size']['evidence'][0]['source_id']=='message'
    factory,_=context
    with factory() as db:
        put(db,'message',{'role':'user','content':'Actually four adults.'},owner='session',id='correction')
        db.commit()
    execute(context,'update_trip',{'field':'party_size','value':4,'state':'known',
        'source_id':'correction','quote':'four adults'},'record-four')
    check=execute(context,'check_plan',{'plan_id':plan['id']},'check-old')
    assert check['checks']['adjacent_place_continuity']['status']=='unknown'
    assert check['checks']['module_combination']['status']=='unknown'
    assert check['checks']['documented_overnight']['status']=='unknown'
    assert check['checks']['holiday_duration_fit']['status']=='not_checked'
    assert check['needs_reassessment']
    assert check['customer_conditions'][0]['status']=='changed'
    assert check['customer_conditions'][0]['saved']['value']==3
    assert check['customer_conditions'][0]['current']['value']==4
    with factory() as db:assert db.get(Record,plan['id']).payload==plan
    refreshed=execute(context,'revise_plan',{'operation':'update_constraints','plan_id':plan['id'],
        'expected_version':1,'bind_needs':[{'field':'party_size'}]},'refresh')['plan']
    assert refreshed['items']==plan['items'] and refreshed['version']==2
    assert refreshed['constraints']['party_size']['value']==4
    assert not execute(context,'check_plan',{'plan_id':plan['id']},'check-current')['needs_reassessment']


def test_missing_need_does_not_create_a_plan_or_invent_a_customer_condition(context):
    result=execute(context,'revise_plan',{'operation':'create','module_ids':['a'],
        'bind_needs':[{'field':'duration'}]},'missing-duration')
    assert result=={'status':'insufficient_data','missing':['recorded_need:duration']}
    factory,_=context
    with factory() as db:
        assert not list(db.scalars(select(Record).where(Record.kind=='travel_plan')))


def test_whole_trip_time_scope_survives_context_plan_and_customer_correction(context):
    from beta.context import consultation_state
    factory,_=context
    original='10 days including travel from Taiwan and back'
    with factory() as db:
        put(db,'message',{'role':'user','content':original},owner='session',id='whole-trip')
        db.commit()
    args={'field':'duration','state':'known','source_id':'whole-trip','quote':original,
          'duration_details':{'days':10,'scope':'whole_trip'}}
    claim=execute(context,'update_trip',args,'whole-duration')['claim']
    assert claim['value']=={'days':10,'scope':'whole_trip'}
    with factory() as db:
        projected=consultation_state(db.get(Record,'trip').payload,{})
        assert projected['trip']['duration']==claim
    plan=execute(context,'revise_plan',{'operation':'create','module_ids':['a'],
        'bind_needs':[{'field':'duration'}]},'whole-plan')['plan']
    check=execute(context,'check_plan',{'plan_id':plan['id'],'holiday_days':10},'whole-check')
    journey=check['checks']['journey_to_and_from_itinerary']
    assert journey['status']=='not_checked' and journey['customer_duration']==claim
    assert not check['needs_reassessment']
    with factory() as db:
        put(db,'message',{'role':'user','content':'Actually 10 days locally; flights are extra days'},owner='session',id='local-only')
        db.commit()
    changed={**args,'source_id':'local-only','quote':'10 days locally; flights are extra days',
             'duration_details':{'days':10,'scope':'local_itinerary'}}
    execute(context,'update_trip',changed,'local-duration')
    result=execute(context,'check_plan',{'plan_id':plan['id'],'holiday_days':10},'after-correction')
    assert result['needs_reassessment']
    assert result['customer_conditions'][0]['current']['value']['scope']=='local_itinerary'
    assert result['customer_conditions'][0]['saved']['value']['scope']=='whole_trip'
    with pytest.raises(ValueError,match='Older evidence'):
        execute(context,'update_trip',args,'stale-whole-duration')


@pytest.mark.parametrize('details',[
    {'days':True}, {'days':'10'}, {'days':0}, {'days':366},
    {'days':{'min':11,'max':9}}, {'days':10,'scope':'assume_same_day_flight'},
])
def test_invalid_duration_structure_cannot_change_customer_state(context,details):
    with pytest.raises(ValueError):
        execute(context,'update_trip',{'field':'duration','state':'known','source_id':'message',
            'quote':'3 adults','duration_details':details},'bad-duration')
    factory,_=context
    with factory() as db:assert db.get(Record,'trip').payload['duration']['state']=='unknown'


def test_duration_contract_preserves_unknown_basis_and_does_not_reuse_old_scalar(context):
    from beta.catalog_actions import UpdateTrip
    base={'field':'duration','state':'known','source_id':'m','quote':'ten days'}
    assert UpdateTrip(**base,duration_details={'days':10}).duration_details.scope=='unspecified'
    with pytest.raises(ValueError,match='duration_details'):
        UpdateTrip(**base,value=10)
    with pytest.raises(ValueError):
        UpdateTrip(**base,duration_details={'days':None,'scope':'whole_trip'})
    pending=UpdateTrip(**{**base,'state':'undecided'},duration_details={'days':None,'scope':'whole_trip'})
    assert pending.duration_details.days is None
    with pytest.raises(ValueError):
        UpdateTrip(**{**base,'field':'party_size'},duration_details={'days':10})


def test_plan_does_not_promote_inferred_preference_to_hard_customer_fact(context):
    execute(context,'update_trip',{'field':'interests','topic':'pace','state':'inferred',
        'value':'slow','source_id':'message','quote':'3 adults'},'inferred-example')
    # Whether this inference is sensible is judged by model/quality review, not by this storage test.
    plan=execute(context,'revise_plan',{'operation':'create','module_ids':['a'],
        'bind_needs':[{'field':'interests','topic':'pace'}]},'soft-plan')['plan']
    assert plan['constraints']['interests:pace']['state']=='inferred'
    assert plan['constraints']['interests:pace']['evidence'][0]['quote']=='3 adults'
    with pytest.raises(ValueError,match='no itinerary edit'):
        execute(context,'revise_plan',{'operation':'update_constraints','plan_id':plan['id'],
            'expected_version':1,'position':0,'bind_needs':[{'field':'interests','topic':'pace'}]},'bad-refresh')


def test_contact_policy_does_not_depend_on_output_language(context):
    result=execute(context,'schedule_followup',{'purpose':'contact_invitation','due_at':'2027-01-01T10:00:00+08:00'})
    assert result['reason']=='service_mode_disallows_proactive_contact'


def test_new_message_invalidates_old_action(context):
    factory,snapshot=context
    with factory() as db:
        session=db.get(Record,'session'); old=session.revision
        session.revision+=1; db.commit()
        result=CatalogExecutor(db,session,snapshot,old).execute('handoff',{'reason':'old'},'stale')
        assert result['status']=='not_applicable'
        assert not session.payload.get('handoff')


def test_reads_parallel_without_database_or_session_side_effects(context):
    factory,snapshot=context
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda id:read_call(snapshot,'read_catalog',{'ids':[id]},date(2026,11,28)),['a','b']))
    assert [r['items'][0]['id'] for r in results]==['a','b']
    with factory() as db:
        assert list(db.scalars(select(Record).where(Record.kind=='tool')))==[]
        assert 'seen_materials' not in db.get(Record,'session').payload


def test_selected_presentation_fields_persist_once_with_release_and_revision(context):
    args={'ids':['a'],'reasons':{'a':'A reference option'},'kind':'recommendation',
          'dimensions':['duration_days','unknown_field']}
    result=execute(context,'present',args,'show-source')
    assert result['cards'][0]['details']['unknown_field']=={'state':'unknown','value':None}
    assert execute(context,'present',args,'show-source')==result
    factory,_=context
    with factory() as db:
        cards=list(db.scalars(select(Record).where(Record.kind=='presentation')))
        assert len(cards)==1
        assert cards[0].payload['release_id']=='release'
        assert cards[0].payload['source_revision']==db.get(Record,'session').revision
        assert cards[0].payload['cards']==result['cards']


def test_unavailable_selected_material_does_not_record_a_presentation(context):
    args={'ids':['a'],'reasons':{},'kind':'comparison','dimensions':['duration_days'],
          'material_ids':['not-linked-to-this-product']}
    result=execute(context,'present',args,'bad-material')
    assert result['status']=='insufficient_data' and result['cards']==[]
    assert execute(context,'present',args,'bad-material')==result
    factory,_=context
    with factory() as db:
        assert not list(db.scalars(select(Record).where(Record.kind=='presentation')))


@pytest.mark.parametrize('field,state',[('interests','known'),('interests','inferred'),('concerns','inferred')])
def test_missing_need_value_does_not_write_empty_memory(context,field,state):
    args={'field':field,'topic':'accommodation','state':state,
          'source_id':'message','quote':'We are 3 adults.'}
    with pytest.raises(ValueError,match='explicit value'):
        execute(context,'update_trip',args,'missing-value')
    factory,_=context
    with factory() as db:
        assert db.get(Record,'trip').payload[field]=={}
        assert not list(db.scalars(select(Record).where(Record.kind=='need_change')))
    corrected=execute(context,'update_trip',{**args,'value':False},'explicit-value')
    assert corrected['claim']['value'] is False  # False is a value; correctness remains semantic review.


def test_undecided_need_can_keep_null_value_with_source(context):
    result=execute(context,'update_trip',{'field':'dates','topic':'departure','state':'undecided',
        'source_id':'message','quote':'Please replace day two.'},'undecided')
    assert result['claim']['value'] is None
    assert result['claim']['state']=='undecided'


def test_date_alternatives_survive_reopen_and_explicit_correction(context):
    factory,_=context
    with factory() as db:
        put(db,'message',{'role':'user','content':'2027年9月或10月，还没决定'},owner='session',id='choices')
        db.commit()
    args={'field':'dates','topic':'departure','state':'undecided','source_id':'choices','quote':'2027年9月或10月',
        'date_choices':{'alternatives':[{'year':2027,'month':9},{'year':2027,'month':10}]}}
    saved=execute(context,'update_trip',args,'save-choices')['claim']
    assert [d['month'] for d in saved['value']['alternatives']]==[9,10]
    assert all(d['day'] is None for d in saved['value']['alternatives'])
    with factory() as db:
        assert db.get(Record,'trip').payload['dates']['departure']==saved
        put(db,'message',{'role':'user','content':'改成2027年10月8日'},owner='session',id='correction')
        db.commit()
    corrected=execute(context,'update_trip',{'field':'dates','topic':'departure','state':'known','source_id':'correction',
        'quote':'2027年10月8日','date_choices':{'alternatives':[{'year':2027,'month':10,'day':8}]}},'correct-date')['claim']
    assert corrected['value']['alternatives']==[{'year':2027,'month':10,'day':8}]
    with factory() as db:
        changes=list(db.scalars(select(Record).where(Record.kind=='need_change')))
        assert len(changes)==2
        assert any(c.payload['before']==saved for c in changes)
    with pytest.raises(ValueError,match='Older evidence'):
        execute(context,'update_trip',args,'stale-date')


@pytest.mark.parametrize('choices',[
    [{'year':2027,'month':2,'day':29}], [{'month':13}],
    [{'month':9},{'month':9}], [], [{'month':'9'}]])
def test_invalid_date_choices_never_write(context,choices):
    with pytest.raises(ValueError):
        execute(context,'update_trip',{'field':'dates','topic':'departure','state':'undecided','source_id':'message',
            'quote':'We are 3 adults.','date_choices':{'alternatives':choices}})
    with context[0]() as db:
        assert db.get(Record,'trip').payload['dates']=={}


def test_independent_city_dates_keep_sources_and_correct_only_target(context):
    factory, _ = context
    with factory() as db:
        put(db, 'message', {'role':'user','content':'1月6日抵达北京，1月13日离开西藏'}, owner='session', id='two-dates')
        db.commit()
    arrival = execute(context, 'update_trip', {'field':'dates','topic':'beijing_arrival','state':'known',
        'source_id':'two-dates','quote':'1月6日抵达北京',
        'date_choices':{'meaning':'arrival','place':'北京','alternatives':[{'month':1,'day':6}]}}, 'arrive')['claim']
    departure = execute(context, 'update_trip', {'field':'dates','topic':'tibet_departure','state':'known',
        'source_id':'two-dates','quote':'1月13日离开西藏',
        'date_choices':{'meaning':'departure','place':'西藏','alternatives':[{'month':1,'day':13}]}}, 'leave')['claim']
    plan = execute(context, 'revise_plan', {'operation':'create','module_ids':['a'],
        'bind_needs':[{'field':'dates','topic':'beijing_arrival'}, {'field':'dates','topic':'tibet_departure'}]}, 'date-plan')['plan']
    with factory() as db:
        dates = db.get(Record, 'trip').payload['dates']
        assert dates == {'beijing_arrival':arrival, 'tibet_departure':departure}
        assert arrival['value']['alternatives'][0]['year'] is None
        put(db, 'message', {'role':'user','content':'离开西藏改成最晚1月14日'}, owner='session', id='leave-correction')
        db.commit()
    execute(context, 'update_trip', {'field':'dates','topic':'tibet_departure','state':'known',
        'source_id':'leave-correction','quote':'离开西藏改成最晚1月14日',
        'date_choices':{'meaning':'departure','place':'西藏','relation':'not_after','alternatives':[{'month':1,'day':14}]}}, 'correct-leave')
    with factory() as db:
        trip = db.get(Record, 'trip').payload
        assert trip['dates']['beijing_arrival'] == arrival
        assert trip['dates']['tibet_departure']['value']['relation'] == 'not_after'
        assert trip['duration']['state'] == 'unknown'
    checked = execute(context, 'check_plan', {'plan_id':plan['id']}, 'check-dates')
    assert {c['field']:c['status'] for c in checked['customer_conditions']} == {
        'dates:beijing_arrival':'unchanged', 'dates:tibet_departure':'changed'}
    assert checked['needs_reassessment'] is True


def test_releasing_one_deadline_retains_other_timing_and_history(context):
    factory, _ = context
    with factory() as db:
        put(db,'message',{'role':'user','content':'5月1日出发，5月10日回。回程现在未定'},owner='session',id='timing')
        db.commit()
    for topic, quote, meaning, day in [('start','5月1日出发','departure',1),('home','5月10日回','return',10)]:
        execute(context,'update_trip',{'field':'dates','topic':topic,'state':'known','source_id':'timing','quote':quote,
            'date_choices':{'meaning':meaning,'alternatives':[{'month':5,'day':day}]}},'save-'+topic)
    execute(context,'update_trip',{'field':'dates','topic':'home','state':'undecided','source_id':'timing',
        'quote':'回程现在未定'},'unset-home')
    with factory() as db:
        dates=db.get(Record,'trip').payload['dates']
        assert dates['start']['state']=='known'
        assert dates['home']['value'] is None and dates['home']['state']=='undecided'
        history=list(db.scalars(select(Record).where(Record.kind=='need_change')))
        assert len(history)==3 and any(r.payload['topic']=='home' and r.payload['before'].get('state')=='known' for r in history)


@pytest.mark.parametrize('relation',['not_after','not_before'])
def test_bound_requires_one_endpoint_and_date_updates_require_a_topic(context,relation):
    args={'field':'dates','topic':'leave','state':'known','source_id':'message','quote':'We are 3 adults.',
        'date_choices':{'meaning':'departure','relation':relation,'alternatives':[{'month':1,'day':2},{'month':1,'day':3}]}}
    with pytest.raises(ValueError,match='one stated endpoint'):
        execute(context,'update_trip',args,'two-bounds')
    args['date_choices']['alternatives']=args['date_choices']['alternatives'][:1]
    args.pop('topic')
    with pytest.raises(ValueError,match='stable topic'):
        execute(context,'update_trip',args,'missing-topic')
    with context[0]() as db:
        assert db.get(Record,'trip').payload['dates']=={}


def test_source_failure_does_not_disclose_record_existence(context):
    from beta.catalog_execution import InvalidCustomerSource
    with context[0]() as db:
        put(db,'message',{'role':'user','content':'secret'},owner='foreign',id='foreign')
        put(db,'message',{'role':'assistant','content':'not customer'},owner='session',id='assistant')
        db.commit()
    outcomes=[]
    for source in ('nonexistent','foreign','assistant'):
        with pytest.raises(InvalidCustomerSource) as caught:
            execute(context,'update_trip',{'field':'party_size','state':'known','value':3,
                'source_id':source,'quote':'secret'},'call-'+source)
        outcomes.append(caught.value.tool_result)
    assert outcomes[0]==outcomes[1]==outcomes[2]
