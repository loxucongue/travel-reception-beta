import pytest

from beta.catalog_execution import CatalogExecutor
from beta.consultation import work_receipt
from beta.db import Record,put
from beta.domain import Claim
from test_timing_check import env


def test_old_calendar_is_trace_only_while_current_reply_uses_existing_result(env):
    from beta.advisor_context import prepare_advisor_context,service_evidence
    db,s,snap=env
    trip_window(db,s,'')
    trip=db.get(Record,'t').payload
    previous=dict(tool='calculate_dates',source_call_id='old',
                  arguments={'start':'2027-01-01'},result={'inclusive_calendar_days':17})
    data={'trip':trip,'retrieved_evidence':{'release_digest':snap['digest'],'sources':[previous]}}
    view=prepare_advisor_context(snap,'sales',data)
    trace=view['retrieved_evidence']['sources'][0]
    assert trace['source_call_id']=='old' and 'result' not in trace and 'arguments' not in trace
    assert previous['result']['inclusive_calendar_days']==17
    result=dict(operation='difference',status='success',calendar_record_id='new')
    now=service_evidence('calculate_dates',{},result,trip,{})
    assert 'open_connection' in now


def test_calendar_clarification_does_not_publish_an_unverified_span_or_repeat():
    from beta.advisor_context import calendar_options
    args=dict(kind='reply',calendar_source_id='current')
    view=dict(status='success',calendar_record_id='current',presentation_arguments=args)
    focus=dict(progress=dict(trigger='guest_message'))
    service=dict(open_connection={'missing':'return endpoint'})
    choice=calendar_options(view,service,focus,True)
    assert choice['conditional_calendar_reply']==args
    assert choice['clarification']['asked_for']==['return_endpoint']
    service['presentation_gap']='missing arrival'
    assert 'conditional_calendar_reply' not in calendar_options(view,service,focus,True)
    focus['progress']['already_asked']={'return_endpoint':{},'dates':{}}
    assert 'clarification' not in calendar_options(view,service,focus,True)
    assert not calendar_options(view,service,focus,False)
    focus['progress']['trigger']='scheduled_review'
    assert not calendar_options(view,service,focus,True)


def test_package_choice_uses_current_receipts_not_the_quote():
    from beta.advisor_context import introduction_choice
    context=dict(active_release_id='current',conversation_focus=dict(progress=dict(trigger='guest_message')))
    tools=['read_catalog','present']
    read={'status':'success','items':[dict(kind='route',id='r',available_introductions=[{}]),
                                     dict(kind='route',id='other',available_introductions=[])]}
    def option():
        return introduction_choice('read_catalog',{},read,context,tools)
    assert option()['presentation_choice']['present_if_selected']==[dict(kind='introduction',ids=['r'])]
    quote=('quote',{'product_id':'r'},{'status':'success'},context,tools)
    assert not introduction_choice(*quote)
    assert not introduction_choice(*quote,{'another'})
    assert introduction_choice(*quote,{'r'})==option()
    context['recorded_introductions']=[dict(product_id='r',release_id='current',complete=True)]
    assert not introduction_choice(*quote,{'r'}) and not option()
    context['recorded_introductions'][0]['release_id']='previous'
    assert option()
    context['human_control']={'owner':'advisor'}
    assert not option()
    del context['human_control']
    context['conversation_focus']['progress']['trigger']='scheduled_review'
    assert not option()
    context['conversation_focus']['progress']['trigger']='guest_message'
    tools.remove('present')
    assert not option()


@pytest.mark.parametrize('status',['conflict','insufficient_data','needs_customer_confirmation','success'])
def test_timetable_never_established_by_calendar_math(status):
    from beta.advisor_context import service_evidence
    result=dict(status=status,journey=dict(status=status,missing=['after_allowance']))
    out=service_evidence('check_timing',{},result,{},{})
    assert out['journey_scope']['unverified']==['after_allowance']
    assert out['journey_scope']['transport_verified'] is False


def test_duration_directory_includes_unranked_options_respects_filters():
    from test_catalog_v2 import Catalog, CatalogService, entity, E
    def route(key, days):
        return entity(key, duration_days=dict(state='known', value=days, evidence=[E]))
    short=route('short',5).model_copy(update={'names':{'en':'Town'}, 'aliases':[]})
    hidden=route('hidden',3).model_copy(update={'status':'retired'})
    service=CatalogService(Catalog(entities=[route('long',9),short,hidden,entity('unknown')]))
    def directory(filters):
        result=service.search('Grassland',['route'],[],filters,{},limit=1)
        assert len(result['matches'])==1
        return result['local_duration_directory']
    five=dict(days=5,count=1,example_ids=['short'])
    assert directory({})['by_days']==[five,dict(days=9,count=1,example_ids=['long'])]
    assert directory({'duration_days':5})['by_days']==[five]
    assert directory({})['unknown_count']==1
    assert 'local_duration_directory' not in service.search('',['knowledge'],[],{},{})


def trip_window(db,s,endpoint='Home'):
    trip=db.get(Record,'t')
    dates={}
    for topic,day,place in [('departure',1,'Origin'),('return',13,endpoint)]:
        text=f'April {day} {topic} {place}'.strip()
        put(db,'message',dict(role='user',content=text),owner=s.id,id=topic)
        value=dict(meaning=topic,place=place,alternatives=[dict(year=2027,month=4,day=day)])
        dates[topic]=Claim(state='known',value=value,evidence=[dict(source_id=topic,
            source_kind='customer_event',quote=text)]).model_dump(mode='json')
    trip.payload={**trip.payload,'dates':dates}
    for leg in ['before','after']:
        put(db,'message',dict(role='user',content='one day '+leg),owner=s.id,id=leg)
    db.commit()
    return dict(proposals=[dict(topic=topic,candidate_date=f'2027-04-{day:02}')
                            for topic,day in [('departure',1),('return',13)]],
                journey=dict(local_days=11,**{leg:dict(extra_days=1,source_id=leg,quote='one day '+leg)
                                             for leg in ['before','after']}))


def test_flight_assumptions_are_conditional_not_bookings(env):
    db,s,snap=env
    args=trip_window(db,s)
    ex=CatalogExecutor(db,s,snap,s.revision)
    result=ex.execute('check_timing',args,'check')
    assert result['status']=='success' and not result['state_changed']
    info=result['journey']
    assert info['possible_local_starts']==dict(first='2027-04-02',last='2027-04-02')
    assert info['duration_only'] and info['transport_verified'] is False
    assert ex.execute('check_timing',args,'check')==result
    args['journey']['local_days']=12
    short=ex.execute('check_timing',args,'long')
    assert short['status']=='conflict' and short['journey']['minimum_shortfall_days']==1


@pytest.mark.parametrize('gap',['leg','wrong_owner','foreign_date','bad_quote','endpoint','stale_endpoint','correction','swapped'])
def test_no_assumed_connection(env,gap):
    db,s,snap=env
    args=trip_window(db,s,'' if gap=='endpoint' else 'Home')
    if gap=='leg':del args['journey']['after']
    if gap=='bad_quote':args['journey']['after']['quote']='unverified'
    if gap=='wrong_owner':db.get(Record,'after').owner='other'
    if gap=='foreign_date':db.get(Record,'return').owner='other'
    if gap=='stale_endpoint':
        trip=db.get(Record,'t')
        dates=trip.payload['dates']
        dates['return']['value']['place']='Assumed destination'
        trip.payload={**trip.payload,'dates':dates}
    if gap=='correction':args['proposals'][0]['candidate_date']='2027-04-03'
    if gap=='swapped':args['proposals'].reverse()
    result=CatalogExecutor(db,s,snap,s.revision).execute('check_timing',args,'check')
    assert result['status'] in ('conflict','insufficient_data')
    assert result['journey']['missing'] and 'possible_local_starts' not in result['journey']
    assert not result['journey']['transport_verified']
    if gap in ('bad_quote','wrong_owner'):
        assert 'after' not in result['journey']['guest_assumptions']


def test_last_exchange_is_a_receipt_not_an_inferred_answer():
    from types import SimpleNamespace
    from beta.advisor_context import conversation_focus
    def message(key,role,**kwargs):
        return SimpleNamespace(id=key,payload=dict(role=role,content=key,**kwargs))
    history=[message('a1','assistant',asked_for=['dates']),message('u1','user'),
             message('a2','assistant',asked_for=['dates']),message('u2','user')]
    result=conversation_focus(history)['progress']
    assert result['last_exchange']['asked_before_this_guest_message']=={'dates':2}
    assert result['last_exchange']['guest_event']=='u2'
    assert result['subsequent_guest_positions_by_question']=={'dates':[4]}
    assert 'last_exchange' not in conversation_focus(history,timed=True)['progress']
    assert 'last_exchange' not in conversation_focus(history,max_chars=0)['progress']


@pytest.mark.parametrize('event,seen,linked',[('now',False,True),('earlier',False,False),('now',True,False)])
def test_new_party_size_is_context_not_an_automatic_quote_or_intro(event,seen,linked):
    from beta.advisor_context import consultation_options
    guest={'field':'party_size','state':'known','guest_evidence':dict(event_id=event,words='two')}
    focus={'progress':dict(trigger='guest_message'),'customer_statements_newest_first':[dict(event_id='now')],
           'current_guest':dict(guest_sources=[guest],delivery=dict(shown_by_product={'r':dict(full_intro_seen=seen)}))}
    product=dict(kind='route',id='r',relationships=['inspected_this_turn'],available_introductions=[dict(item_count=8)])
    consultation_options(focus,[product],['present','read_catalog'])
    options=focus.get('available_introductions',{})
    assert ('party_context' in options)==linked
    assert bool(options)==(not seen)
    if linked:
        assert options['party_context']['read_whole_event']=='now'
        assert options['options'][0]['relationships']==['inspected_this_turn']


def test_desk_state_needs_an_owned_current_operation(env):
    db,s,_=env
    task=put(db,'deliverable',dict(status='checking',owner_id='agent',last_event='evt'),owner=s.id)
    event=put(db,'desk_event',dict(item_id=task.id,request=dict(action='checking',actor='agent',
        target=task.id,version=task.revision-1)),owner='other',id='evt')
    db.flush()
    assert work_receipt(db,s,task)=='pending'
    event.owner=s.id
    assert work_receipt(db,s,task)=='checking'
    task.payload={**task.payload,'review_source':'correction'}
    task.revision+=1
    assert work_receipt(db,s,task)=='needs_review'
