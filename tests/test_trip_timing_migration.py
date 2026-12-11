from copy import deepcopy
import json
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from beta.db import Base, Record, Job, put
from beta.domain import TripNeeds, Claim
from scripts.migrate_trip_timing_20261211 import converted_trip, migration_plan, apply_migration, LEGACY_TOPIC


def legacy():
    value=TripNeeds(customer_id='c').model_dump(mode='json')
    value['schema_version']=1
    value['dates']=Claim(value={'meaning':'departure','relation':'approximate','alternatives':[{'year':None,'month':4,'day':15}]},
        state='undecided',evidence=[{'source_id':'u','source_kind':'customer_event','quote':'四月十五左右出发'}]).model_dump(mode='json')
    return value


def test_one_time_conversion_preserves_original_claim_and_does_not_interpret_it():
    old=legacy(); before=deepcopy(old); new=converted_trip(old)
    assert new['schema_version']==2 and new['dates']=={LEGACY_TOPIC:old['dates']}
    assert old==before and converted_trip(new)==new
    with pytest.raises(ValueError): TripNeeds.model_validate(old)
    old['dates']=Claim().model_dump(mode='json')
    assert converted_trip(old)['dates']=={}


def test_transactional_migration_preserves_non_trip_records_and_old_history(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'migration.db'));Base.metadata.create_all(engine)
    sessions=sessionmaker(engine,expire_on_commit=False)
    with sessions() as db:
        old=legacy(); put(db,'trip',old,id='t')
        put(db,'session',{'trip_id':'t'},id='s')
        put(db,'travel_plan',{'trip_id':'t','version':3,'constraints':{'dates':old['dates']}},id='p')
        untouched={}
        for kind in ('user','budget','catalog','message','plan_history','evaluation','cost'):
            untouched[kind]={'content':'unchanged '+kind}
            put(db,kind,untouched[kind],id='keep-'+kind)
        db.commit()
        plan=migration_plan(db)
        assert len(plan)==3 and db.get(Record,'t').payload==old
        result=apply_migration(db,tmp_path/'protected-backup.json');db.commit()
        backup=json.loads((tmp_path/'protected-backup.json').read_text(encoding='utf-8'))
        assert len(backup['changes'])==result['changed_records']==3
        assert db.get(Record,'t').payload['dates'][LEGACY_TOPIC]==old['dates']
        assert db.get(Record,'p').payload['constraints']=={'dates:'+LEGACY_TOPIC:old['dates']}
        assert db.get(Record,'p').payload['version']==4
        assert db.get(Record,'s').revision==2
        assert migration_plan(db)==[]
        for kind,payload in untouched.items():assert db.get(Record,'keep-'+kind).payload==payload
        with pytest.raises(FileExistsError):apply_migration(db,tmp_path/'protected-backup.json')


def test_active_job_stops_migration_before_backup_or_mutation(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'active.db'));Base.metadata.create_all(engine)
    with sessionmaker(engine,expire_on_commit=False)() as db:
        old=legacy();put(db,'trip',old,id='t')
        db.add(Job(kind='reply',owner='s',status='running',dedup_key='j'));db.commit()
        with pytest.raises(ValueError,match='Drain'):
            apply_migration(db,tmp_path/'must-not-exist.json')
        assert not (tmp_path/'must-not-exist.json').exists()
        assert db.get(Record,'t').payload==old
