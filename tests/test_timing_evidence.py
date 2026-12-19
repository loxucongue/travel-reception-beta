"""Offline regressions for timeline completeness and sourced tariff windows."""
from copy import deepcopy

import pytest

from beta.business_clock import frozen_business_time
from beta.db import Record, put
from beta.timing_check import timing_review
from test_catalog_execution import context, execute
from test_sales_quote_options import catalogue


TRAIN='我們原定1月6日從北京西站乘搭火車入藏'
ARRIVAL='原定6/1/2027抵達北京機場'
LEAVING='13/1/2027離開西藏'
ARRIVAL_AND_LEAVING=ARRIVAL+'，'+LEAVING
WORDS=TRAIN+'，有關組團的信息\n2. '+ARRIVAL_AND_LEAVING+'\n3. 打算乘搭火車入藏'
WIN={'start':'2027-01-06','end':'2027-01-13'}
PRICE={'product_id':'route','group_type':'shared','compare_party_sizes':[2,3]}


@pytest.fixture
def desk(context):
    factory,snap=context
    snap['catalog']=catalogue()
    cfg=snap['config']
    cfg['tools'].append('quote')
    cfg.update(party_comparison=True,connection_review=True,delivery_choices=dict(
        self_service=True,single_delivery=True,guided_delivery=True,answers={}))
    with factory() as db:
        put(db,'message',{'role':'user','content':WORDS},owner='session',id='u')
        db.commit()
    with frozen_business_time('2026-12-02T07:54:48.215Z'):
        yield context


def guest(desk,words,sid='new'):
    with desk[0]() as db:
        put(db,'message',{'role':'user','content':words},owner='session',id=sid)
        db.get(Record,'session').revision+=1
        db.commit()


def save(desk,topic,words,day,meaning,place='',sid='u',key=None,relation='approximate'):
    choice=dict(meaning=meaning,relation=relation,place=place,
                alternatives=[dict(year=2027,month=1,day=day)])
    return execute(desk,'update_trip',dict(field='dates',source_id=sid,topic=topic,quote=words,
                   state='known',date_choices=choice),key or topic)


def tariff(desk,window=WIN,key='fare',**extra):
    return execute(desk,'quote',dict(PRICE,departure_window=window,**extra),key)


def timeline(desk):
    with desk[0]() as db:
        return timing_review(db,db.get(Record,'session'),db.get(Record,'trip'))


def test_no_saved_dates_still_exposes_unassigned_bubbles_without_inventing_events(desk):
    with desk[0].begin() as db:
        session=db.get(Record,'session')
        trip=db.get(Record,'trip')
        history=[put(db,'message',{'role':role,'content':words},owner=session.id) for role,words in
                 [('user','12月3日'),('assistant','12月4日'),('user','May I ask?'),('user','1月6日到'),
                  ('user','最晚14/1回吧')]]
        review=timing_review(db,session,trip,recent=history)
        assert {m['literal'] for m in review['unassigned_mentions']}=={'1月6日','14/1'}
        assert not trip.payload.get('dates')
        assert not timing_review(db,session,trip,recent=history[:3])


def test_merged_date_action_preserves_known_arrival_and_unassigned_transport(desk):
    # Recorded third attempt: lookup before memory, then a single date with
    # no airport and a quote containing two events. Keep the partial claim.
    old=tariff(desk)
    assert old['effective_query']['departure_window'] is None
    assert old['party_context']['time_basis']['kind']=='open_tariff'
    action=save(desk,'timing_arrival',ARRIVAL_AND_LEAVING,6,'arrival')
    assert action['claim']['value']['alternatives'][0]['day']==6
    assert action['claim']['evidence'][0]['quote']==ARRIVAL_AND_LEAVING
    review=timeline(desk)
    assert action['timing_review']==review
    assert {m['literal'] for m in review['unassigned_mentions']}=={'1月6日','13/1/2027'}
    assert review['place_unrecorded'][0]['source_id']=='u'
    result=execute(desk,'present',dict(kind='quote',ids=['route'],quote_source_id='fare'),'old-card')
    assert result['reason']=='quote_context_changed'


@pytest.mark.parametrize('direction',['departure','return'])
def test_same_day_events_and_distinct_departure_or_return_are_not_start_dates(desk,direction):
    # The first attempt called leaving a return. Neither interpretation can
    # establish the start day of a local tour, nor the customer's arrival home.
    save(desk,'a',ARRIVAL,6,'arrival','北京機場')
    save(desk,'b',TRAIN,6,'departure','北京西站')
    save(desk,'c',LEAVING,13,direction,'西藏')
    review=timeline(desk)
    assert 'unassigned_mentions' not in review and 'place_unrecorded' not in review
    assert {r['place'] for r in review['same_day_events']['2027-01-06']}=={'北京機場','北京西站'}
    for idx,start in enumerate(('2027-01-06','2027-01-08')):
        result=tariff(desk,dict(WIN,start=start),'query'+str(idx))
        assert result['effective_query']['departure_window'] is None
        assert not result['party_context']['customer_pricing']
    with desk[0]() as db:
        assert db.get(Record,'query0').payload['arguments']['departure_window']==WIN


def test_date_corrections_retire_only_one_leg(desk):
    save(desk,'a',ARRIVAL,6,'arrival','北京機場')
    save(desk,'b',TRAIN,6,'departure','北京西站')
    conflict=save(desk,'b',LEAVING,13,'departure','西藏',key='collision')
    assert conflict['reason']=='separate_timing_clauses'
    save(desk,'c',LEAVING,13,'departure','西藏')
    guest(desk,'更正，1月5日從北京西站出發')
    save(desk,'b','1月5日從北京西站出發',5,'departure','北京西站','new','fix')
    assert 'same_day_events' not in timeline(desk)
    assert 'unassigned_mentions' not in timeline(desk)
    assert save(desk,'different',TRAIN,6,'departure','北京西站')['reason']=='superseded_timing_source'
    with desk[0]() as db:
        dates=db.get(Record,'trip').payload['dates']
        assert [dates[k]['value']['alternatives'][0]['day'] for k in ('a','b','c')]==[6,5,13]


@pytest.mark.parametrize('meaning',['local_service','departure','unspecified'])
@pytest.mark.parametrize('words',['3月可以','March works'])
def test_guest_month_without_year_retains_comparison_and_only_march_dates(desk,meaning,words):
    guest(desk,words)
    execute(desk,'update_trip',dict(field='dates',source_id='new',topic='month',quote=words,
            state='known',date_choices=dict(meaning=meaning,relation='approximate',alternatives=[dict(month=3)])),'saved')
    result=tariff(desk,dict(start='2027-03-20',end='2027-04-10'))
    actual=dict(start='2027-03-20',end='2027-03-31')
    assert result['effective_query']['departure_window']==actual
    assert result['party_context']['time_basis']['stated_year'] is None
    assert result['party_comparison']['eligible_departure_dates']==['2027-03-26']
    card=execute(desk,'present',dict(kind='quote',ids=['route'],quote_source_id='fare'),'card')
    assert card['query']['departure_window']==actual
    assert card['query']['time_basis']['kind']=='month_filter'
    with desk[0]() as db:
        assert db.get(Record,'fare').payload['arguments']['departure_window']['end']=='2027-04-10'
    assert tariff(desk,dict(start='2027-03-01',end='2027-03-31'),'month')['effective_query']['departure_window']['start']=='2027-03-01'
    assert tariff(desk,None,'wrong',departure='2027-03-21')['reason']=='tour_start_not_supported'


def test_two_different_clauses_do_not_become_a_window_even_if_mislabeled(desk):
    execute(desk,'update_trip',dict(field='dates',source_id='u',topic='window',quote=ARRIVAL_AND_LEAVING,
           state='known',date_choices=dict(meaning='local_service',relation='window',
           alternatives=[dict(year=2027,month=1,day=n) for n in (6,13)])),'saved')
    assert tariff(desk)['effective_query']['departure_window'] is None


def test_sources_are_owned_and_open_reference_cannot_show_discarded_days(desk):
    # A bare local_service label on arbitrary text cannot establish a fare.
    save(desk,'a',ARRIVAL,9,'local_service')
    assert tariff(desk,None,departure='2027-01-09')['reason']=='tour_start_not_supported'
    assert tariff(desk,WIN,'reference',query_scope='reference')['effective_query']['departure_window']==WIN
    assert tariff(desk,dict(start='2025-02-01',end='2025-02-23'),'expired')['reason']=='past_departure_window'
    with desk[0]() as db:
        db.get(Record,'u').owner='other'
        db.commit()
    assert not timeline(desk)
    result=tariff(desk,WIN,'open')
    assert result['party_context']['time_basis']['kind']=='open_tariff'
    card=execute(desk,'present',dict(kind='quote',ids=['route'],quote_source_id='open'),'card')
    assert 'departure_window' not in card['query']
    assert card['quotation']['requires_confirmation']
    assert '北京機場' not in str(result)


def test_legacy_release_unchanged(desk):
    original=deepcopy(desk[1]['config'])
    original['delivery_choices'].pop('single_delivery')
    desk[1]['config']=original
    assert tariff(desk)['effective_query']['departure_window']==WIN


@pytest.mark.parametrize('reopened',[False,True])
def test_revised_train_does_not_move_arrival_or_set_return_endpoint(desk,reopened):
    # Recorded G actions. A separate counterfactual checks how to retain the
    # interim undecided return, which G did not record.
    from beta.connection_review import connection_questions
    save(desk,'timing_train_depart',TRAIN,6,'departure','北京西站')
    save(desk,'timing_arrival_beijing',ARRIVAL,6,'arrival',relation='alternatives')
    save(desk,'timing_leave_tibet',LEAVING,13,'return')
    guest(desk,'回程時間我們可以調整','opened')
    if reopened:
        change=execute(desk,'update_trip',dict(field='dates',source_id='opened',
            topic='timing_leave_tibet',state='undecided',quote='回程時間我們可以調整'),'reopened')
        assert change['claim']['value'] is None
        assert change['timing_review']['undecided_events'][0]['words']=='回程時間我們可以調整'
        assert '13/1/2027' not in str(timeline(desk))
    guest(desk,'我們可以5/1從北京西到拉薩 最晚14/1回吧')
    leaving=save(desk,'timing_train_depart','我們可以5/1從北京西到拉薩',5,'departure','北京西站','new','change-out')
    assert leaving['claim']['value']['place']=='' # the old place included a character absent from the new words
    assert leaving['claim']['evidence'][0]['quote']=='我們可以5/1從北京西到拉薩'
    returning=save(desk,'timing_leave_tibet','最晚14/1回吧',14,'return','','new','change-back','not_after')
    assert returning['timing_review']['return_bounds_only']==[
        dict(topic='timing_leave_tibet',words='最晚14/1回吧',source_id='new',endpoint=None)]
    assert 'unassigned_mentions' not in timeline(desk) and 'undecided_events' not in timeline(desk)
    assert '13/1/2027' not in str(timeline(desk))
    with desk[0]() as db:
        trip=db.get(Record,'trip').payload
        pair,=connection_questions(trip)
        assert pair['previous_arrival']['date']=='2027-01-06'
        assert pair['possible_departure']['date']=='2027-01-05'
        assert trip['dates']['timing_leave_tibet']['value']['place']==''
    later=tariff(desk,dict(start='2027-01-01',end='2027-01-14'),'later')
    assert later['effective_query']['departure_window'] is None


def test_exact_start_verified_then_changed_cannot_price_old_day(desk):
    guest(desk,'Start the tour on April 2, 2027.')
    def remember(day,words,sid):
        execute(desk,'update_trip',dict(field='dates',source_id=sid,topic='start',quote=words,state='known',
            date_choices=dict(meaning='local_service',alternatives=[dict(year=2027,month=4,day=day)])),sid+'-fact')
    remember(2,'April 2, 2027','new')
    assert tariff(desk,None,'before',departure='2027-04-02')['party_context']['time_basis']['kind']=='local_start'
    guest(desk,'Actually start here on 2027-04-09.','correction')
    remember(9,'2027-04-09','correction')
    assert tariff(desk,None,'now',departure='2027-04-09')['party_context']['time_basis']['source_id']=='correction'
    assert tariff(desk,None,'prior',departure='2027-04-02')['reason']=='tour_start_not_supported'
