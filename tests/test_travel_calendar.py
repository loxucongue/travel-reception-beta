"""Calendar-only tests with the recorded order of customer corrections."""
from copy import deepcopy
from datetime import date

import pytest
from sqlalchemy import select

from beta.catalog_execution import CatalogExecutor
from beta.db import Record,put
from beta.source_reply import calendar_text
from beta.timing_check import check_timing,timing_review
from beta.travel_calendar import day_count, date_count_option
from test_catalog_execution import context,execute
from test_timing_evidence import desk,guest,save,ARRIVAL,TRAIN,LEAVING


ASK='8日嗎，因爲5/1從北京出發到西藏應該要7/1才能到拉薩？'
TRAIN_CHANGE='我們可以5/1從北京西到拉薩'
LATEST='最晚14/1回吧'
CALC={'start':'2027-01-07','end':'2027-01-14'}


def spoken(desk,words,mid,role='user'):
    with desk[0].begin() as db:
        put(db,'message',dict(role=role,content=words),owner='session',id=mid)
        if role=='user':
            db.get(Record,'session').revision+=1


def trace(desk,*,memory=True,question=ASK):
    desk[1]['config']['tools'].append('calculate_dates')
    if memory:
        save(desk,'first',TRAIN,6,'departure','北京西站')
        save(desk,'previous_arrival',ARRIVAL,6,'arrival')
        save(desk,'bound',LEAVING,13,'return')
    spoken(desk,'Are your dates flexible?','a','assistant')
    guest(desk,TRAIN_CHANGE+' '+LATEST)
    if memory:
        save(desk,'first',TRAIN_CHANGE,5,'departure','北京西站','new','change')
        save(desk,'bound',LATEST,14,'return','','new','limit','not_after')
    spoken(desk,'尚未確認交通安排','b','assistant')
    spoken(desk,question,'q')


def history(db):
    return db.scalars(select(Record).where(Record.owner=='session',Record.kind=='message')
                     .order_by(Record.created_at,Record.id)).all()


def parts(desk):
    with desk[0]() as db:
        return day_count(db,db.get(Record,'session'),db.get(Record,'trip'),recent=history(db))


@pytest.mark.parametrize('memory',[True,False])
@pytest.mark.parametrize('lang,script',[('en',None),('zh','Hant'),('zh','Hans')])
def test_count_excludes_prior_days_once_and_never_claims_tour_start(desk,memory,lang,script):
    trace(desk,memory=memory)
    with desk[0]() as db:
        s=db.get(Record,'session')
        trip=db.get(Record,'trip')
        before=deepcopy(trip.payload)
        executor=CatalogExecutor(db,s,desk[1],s.revision)
        review=timing_review(db,s,trip,recent=history(db))['day_count']
        assert review['calculate_dates']==CALC
        assert review['basis']==('outbound_to_return_limit' if memory else 'guest_date_pairs_only')
        assert review['first']=='2027-01-05'
        assert review['inclusive_total']==10
        assert review['excluded_before_split']==2 and review['inclusive_from_split']==8
        assert set(review['guest_event_ids'])=={'new','q'}
        assert review['context_year_sources']==['u']
        # Actual G choice: an arrival used as the start of a 5-day itinerary.
        old=executor.execute('calculate_dates',dict(start='2027-01-07',local_days=5),'local')
        hint=date_count_option(db,s,trip,old,recent=history(db))
        assert hint['calculate_dates']==CALC and 'presentation' not in hint
        assert executor.execute('present',dict(kind='reply',calendar_source_id='local',ids=[]),'wrong')['reason']=='local_start_not_sourced'
        # Explicit new choice for the difference only, not a replayed model decision.
        calc=executor.execute('calculate_dates',hint['calculate_dates'],'count')
        choice=date_count_option(db,s,trip,calc,recent=history(db))
        args=dict(choice['presentation'],display_language=lang)
        if script:
            args['chinese_script']=script
        preview=calendar_text({**calc,'calendar_partition':choice['parts']},lang=='en',script=='Hans')
        receipt=executor.execute('present',args,'shown')
        assert receipt['status']=='success' and receipt['calendar_partition']==choice['parts']
        shown=db.get(Record,receipt['message_id']).payload
        assert shown['content']==preview
        assert '8' in preview and '10' in preview and '40' not in preview
        assert 'local_start_sources' not in shown['source_receipt']
        assert trip.payload==before
        assert executor.execute('present',args,'shown')==receipt


def test_current_date_and_unrelated_clauses_cannot_replace_missing_guest_dates(desk):
    trace(desk,question='Are you sure?')
    assert parts(desk) is None
    spoken(desk,'7/1 or 8/1','other')
    assert parts(desk) is None


@pytest.mark.parametrize('question',[
    '5/1 and 21/1?', '5/1 or 7/1 or 8/1?', '5/1 and 7/1/2028?', '5/1 and 7/1 and 16/1?'])
def test_ambiguous_or_contradictory_choices_supply_no_result(desk,question):
    trace(desk,question=question)
    assert parts(desk) is None


def test_assistant_date_only_and_foreign_or_retracted_sources_are_ineligible(desk):
    trace(desk,memory=False)
    with desk[0].begin() as db:
        old=db.get(Record,'u')
        old.payload={**old.payload,'role':'assistant'}
    assert parts(desk) is None
    with desk[0].begin() as db:
        old=db.get(Record,'u')
        old.payload={**old.payload,'role':'user'}
        db.get(Record,'new').owner='other'
    assert parts(desk) is None


def test_changed_return_invalidates_display_and_preserves_undecided(desk):
    trace(desk)
    execute(desk,'calculate_dates',CALC,'calc')
    spoken(desk,'回程時間可以調整','reopened')
    execute(desk,'update_trip',dict(field='dates',source_id='reopened',quote='回程時間可以調整',
                                  topic='bound',state='undecided'),'changed')
    assert parts(desk) is None
    rejected=execute(desk,'present',dict(kind='reply',calendar_source_id='calc'),'stale')
    assert rejected['reason']=='calendar_context_changed'
    with desk[0]() as db:
        review=check_timing(db,db.get(Record,'session'),db.get(Record,'trip'),
                            [dict(topic='bound',candidate_date=date(2027,1,14))])
        assert review['status']=='insufficient_data'


def test_reuses_only_the_matching_ordered_difference(desk):
    trace(desk)
    with desk[0]() as db:
        s=db.get(Record,'session')
        trip=db.get(Record,'trip')
        calc=CatalogExecutor(db,s,desk[1],s.revision).execute('calculate_dates',CALC,'calc')
        for patch in [dict(end='2027-01-15'),dict(start='2027-01-06'),dict(inclusive_calendar_days=7),
                      dict(status='not_applicable'),dict(operation='transit_estimate')]:
            assert date_count_option(db,s,trip,dict(calc,**patch),recent=history(db)) is None
        assert date_count_option(db,s,trip,calc)
        db.get(Record,'q').owner='other'
        assert date_count_option(db,s,trip,calc) is None


def test_typed_event_anchors_survive_year_boundary_and_split_messages(desk):
    spoken(desk,'Any other dates?','previous','assistant')
    spoken(desk,'2027-12-28 outbound, 2028-01-06 return','dates')
    for key,words,date_value,meaning,relation in [
        ('out','2027-12-28 outbound',dict(year=2027,month=12,day=28),'departure','alternatives'),
        ('limit','2028-01-06 return',dict(year=2028,month=1,day=6),'return','not_after')]:
        execute(desk,'update_trip',dict(field='dates',source_id='dates',quote=words,topic=key,state='known',
                date_choices=dict(meaning=meaning,relation=relation,alternatives=[date_value])),key)
    spoken(desk,'What are the dates?','a','assistant')
    spoken(desk,'Starting December 28','first')
    spoken(desk,'How many days counting from December 31?','second')
    view=parts(desk)
    assert view['inclusive_total']==10 and view['inclusive_from_split']==7
    assert view['excluded_before_split']==3


def test_previous_release_does_not_change_display(desk):
    trace(desk)
    desk[1]['config']['delivery_choices'].pop('single_delivery')
    execute(desk,'calculate_dates',CALC,'calc')
    result=execute(desk,'present',dict(kind='reply',calendar_source_id='calc'),'unchanged')
    assert result['status']=='success' and 'calendar_partition' not in result


@pytest.mark.parametrize('words',[
    '日期改成7/1', '改成7/1出發，14/1回', '5/1出發 7/1到 12/1返程',
    '5/1 到 7/1/28', '5/1 到 7/1，原本是31/2',
    '5/1 到 7/1，2月也在考慮', '5/1 到 7/1/0000'])
def test_new_or_invalid_date_cannot_silently_reuse_old_return_bound(desk,words):
    trace(desk,question=words)
    assert parts(desk) is None


@pytest.mark.parametrize('memory',[True,False])
def test_guest_year_must_be_supported_unambiguous_and_consistent(desk,memory):
    trace(desk,memory=memory)
    with desk[0].begin() as db:
        db.get(Record,'u').payload={'role':'user','content':'1月6日，13/1'}
        db.get(Record,'a').payload={'role':'assistant','content':'2027年1月5日'}
    assert parts(desk) is None
    with desk[0].begin() as db:
        db.get(Record,'u').payload={'role':'user','content':'1月6日，13/1/2027 or 13/1/2028'}
    assert parts(desk) is None
    if memory:
        with desk[0].begin() as db:
            db.get(Record,'u').payload={'role':'user','content':'13/1/2028'}
        assert parts(desk) is None


def test_adjacent_turn_omits_previous_bound_when_guest_reopens_it(desk):
    trace(desk)
    spoken(desk,'When are you returning?','a2','assistant')
    spoken(desk,'我回程時間可以調整','reopened')
    spoken(desk,'好呀','a3','assistant')
    spoken(desk,ASK,'q2')
    assert parts(desk) is None


def test_ambiguous_date_order_cannot_be_decided_by_one_model_guess(desk):
    trace(desk,memory=False,question='1/4 to 1/6')
    with desk[0].begin() as db:
        db.get(Record,'new').payload={'role':'user','content':'1/4 to 1/8'}
    assert parts(desk) is None


def test_retains_all_three_guest_days_when_repeated_in_current_turn(desk):
    trace(desk,question='1月5日出發，1月7日抵達，最晚1月14日回，這樣有多少天？')
    assert parts(desk)['inclusive_from_split']==8


@pytest.mark.parametrize('memory',[False,True])
def test_endpoint_clarification_is_optional_and_requires_a_sourced_return_bound(desk,memory):
    trace(desk,memory=memory)
    desk[1]['config']['delivery_choices']['advisor_decision']=True
    calc=execute(desk,'calculate_dates',CALC,'difference')
    with desk[0]() as db:
        choice=date_count_option(db,db.get(Record,'session'),db.get(Record,'trip'),calc,
                                 recent=history(db),allow_endpoint=True)
        assert ('optional_question' in choice)==memory
    args={**choice['presentation'],'display_language':'zh','asked_for':['return_endpoint']}
    result=execute(desk,'present',args,'shown')
    if memory:
        assert result['status']=='success' and result['calendar_question']=='return_endpoint'
        with desk[0]() as db:
            reply=db.get(Record,result['message_id'])
            assert reply.payload['content'].count('？')==1
    else:
        assert result['reason']=='date_count_only' and result['displayed'] is False
