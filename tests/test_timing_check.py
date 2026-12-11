from copy import deepcopy
from datetime import date
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from beta.db import Base,Record,put
from beta.domain import TripNeeds,Claim
from beta.catalog import Catalog
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.catalog_execution import CatalogExecutor
from beta.timing_check import compare_date


def window():
    return {'meaning':'departure','place':'Taiwan','relation':'window','alternatives':[
        {'year':2027,'month':4,'day':15},{'year':2027,'month':4,'day':20}]}


@pytest.mark.parametrize('day,match',[(10,False),(15,True),(20,True),(21,False)])
def test_inclusive_departure_window_is_not_a_return_deadline(day,match):
    result=compare_date(window(),date(2027,4,day))
    assert result['calendar_match']==match
    assert result['meaning']=='departure' and result['place']=='Taiwan'
    assert result['offset_days_from_stated_dates']==[day-15,day-20]


@pytest.mark.parametrize('relation,day,match',[
    ('not_before',14,False),('not_before',15,True),('not_after',15,True),('not_after',16,False),
    ('alternatives',15,True),('alternatives',16,False)])
def test_boundaries_and_discrete_options(relation,day,match):
    value=window();value.update(relation=relation,alternatives=value['alternatives'][:1])
    assert compare_date(value,date(2027,4,day))['calendar_match']==match


@pytest.mark.parametrize('missing',['year','day','meaning','tolerance'])
def test_unknown_does_not_become_a_pass_or_failure(missing):
    value=window()
    if missing in ('year','day'):value['alternatives'][0][missing]=None
    elif missing=='meaning':value['meaning']='unspecified'
    else:value.update(relation='approximate',alternatives=value['alternatives'][:1])
    result=compare_date(value,date(2027,4,15))
    assert result['status']=='insufficient_data' and 'calendar_match' not in result


@pytest.fixture
def env(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'timing.db'));Base.metadata.create_all(engine)
    snapshot=compile_catalog_release(default_configuration('c'),Catalog(),trial=True)
    with sessionmaker(engine,expire_on_commit=False)() as db:
        trip=TripNeeds(customer_id='c').model_dump(mode='json')
        trip['dates']={'departure':Claim(value=window(),state='known',evidence=[{
            'source_id':'u','source_kind':'customer_event','quote':'April 15–20 departure'}]).model_dump(mode='json')}
        put(db,'trip',trip,id='t')
        s=put(db,'session',{'mode':'sales','trip_id':'t'},id='s')
        put(db,'message',{'role':'user','content':'April 15–20 departure'},owner='s',id='u')
        db.commit()
        yield db,s,snapshot


def args(day=10):return {'proposals':[{'topic':'departure','candidate_date':f'2027-04-{day:02d}'}]}


def test_current_sources_readonly_idempotency_and_prefetch_ignored(env):
    db,s,snapshot=env;trip=db.get(Record,'t');before=deepcopy(trip.payload)
    e=CatalogExecutor(db,s,snapshot,s.revision)
    result=e.execute('check_timing',args(),'call',prepared_read={'status':'success'})
    assert result['status']=='conflict' and result['checks'][0]['evidence'][0]['source_id']=='u'
    assert e.execute('check_timing',args(),'call')==result
    assert trip.payload==before and result['state_changed'] is False
    with pytest.raises(ValueError,match='Idempotency'):e.execute('check_timing',args(15),'call')
    put(db,'message',{'role':'user','content':'April 10 departure instead'},owner='s',id='u2')
    changed=deepcopy(trip.payload);changed['dates']['departure'].update(
        value={'meaning':'departure','relation':'alternatives','alternatives':[{'year':2027,'month':4,'day':10}]},
        evidence=[{'source_id':'u2','source_kind':'customer_event','quote':'April 10 departure instead'}])
    trip.payload=changed;db.flush()
    updated=e.execute('check_timing',args(),'new-call')
    assert updated['status']=='success' and updated['checks'][0]['evidence'][0]['source_id']=='u2'


@pytest.mark.parametrize('invalid',['foreign','assistant','quote','missing'])
def test_invalid_source_never_exposes_customer_claim(env,invalid):
    db,s,snapshot=env;source=db.get(Record,'u')
    if invalid=='foreign':source.owner='other'
    elif invalid=='assistant':source.payload={**source.payload,'role':'assistant'}
    elif invalid=='quote':source.payload={**source.payload,'content':'unrelated private text'}
    else:db.delete(source)
    db.flush()
    result=CatalogExecutor(db,s,snapshot,s.revision).execute('check_timing',args(),'call')
    assert result['status']=='insufficient_data'
    assert 'evidence' not in result['checks'][0] and 'constraint' not in result['checks'][0]


def test_inferred_date_is_conditional_and_human_or_revision_stops_execution(env):
    db,s,snapshot=env;t=db.get(Record,'t');payload=deepcopy(t.payload)
    payload['dates']['departure']['state']='inferred';t.payload=payload;db.flush()
    e=CatalogExecutor(db,s,snapshot,s.revision)
    result=e.execute('check_timing',args(),'call')
    assert result['status']=='needs_customer_confirmation'
    assert result['checks'][0]['conditional_calendar_match'] is False
    assert 'calendar_match' not in result['checks'][0]
    s.revision+=1;db.flush()
    assert e.execute('check_timing',args(),'new')['status']=='not_applicable'
    s.payload={**s.payload,'handoff':True};db.flush()
    assert CatalogExecutor(db,s,snapshot,s.revision).execute('check_timing',args(),'human')['status']=='not_applicable'


def test_disabled_capability_has_no_execution(env):
    db,s,snapshot=env;snapshot=deepcopy(snapshot);snapshot['config']['tools'].remove('check_timing')
    result=CatalogExecutor(db,s,snapshot,s.revision).execute('check_timing',args(),'call')
    assert result['reason']=='capability_disabled' and db.get(Record,'call') is None
