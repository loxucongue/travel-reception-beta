"""A topic label must not silently join different dated travel events."""
from copy import deepcopy

from beta.catalog_release import compile_catalog_release
from beta.db import put, Record
from test_advisor_delivery import agent
from test_advisor_execution_receipts import env
from test_service_decisions import candidate, menu


def setup(env):
    base=candidate()
    cfg=deepcopy(base['config'])
    cfg['connection_review']=True
    cfg['tools']=sorted(set(cfg['tools']+['calculate_dates','present','update_trip']))
    snap=compile_catalog_release(cfg,base['catalog'],trial=True)
    args=dict(field='dates',state='known',topic='leg',source_id='u',quote='4月15至20日出发',
              date_choices=dict(meaning='departure',relation='window',
                 alternatives=[dict(year=2027,month=4,day=d) for d in [15,20]]))
    with env[0]() as db:
        db.get(Record,'r').payload=snap
        assert agent(db,snap).execute('update_trip',args,'before')['status']=='success'
        put(db,'message',{'role':'user','content':'4月16日抵达'},owner='s',id='v')
        db.get(Record,'s').revision+=1
        db.commit()
    return snap, dict(args,source_id='v',quote='4月16日抵达',
                      date_choices=dict(meaning='arrival',relation='approximate',
                                        alternatives=[dict(year=2027,month=4,day=16)]))


def test_role_change_needs_a_distinct_key_or_a_sourced_correction(env):
    snap,args=setup(env)
    fn=next(t['function'] for t in menu(snap,{}) if t['function']['name']=='update_trip')
    assert 'replaces_event_id' in fn['parameters']['properties']
    with env[0]() as db:
        ex=agent(db,snap)
        old=db.get(Record,'t').revision
        for i,attempt in enumerate([args,dict(args,replaces_event_id='other')]):
            result=ex.execute('update_trip',attempt,f'retry{i}')
            assert result['reason']=='date_event_conflict' and result['recorded_event']['source_id']=='u'
            assert db.get(Record,'t').revision==old
        assert ex.execute('update_trip',dict(args,topic='other'),'new-leg')['status']=='success'
        assert [a['value']['meaning'] for a in db.get(Record,'t').payload['dates'].values()]==['departure','arrival']


def test_intentional_correction_can_change_meaning_without_an_extra_fact(env):
    snap,args=setup(env)
    with env[0]() as db:
        ex=agent(db,snap)
        corrected=dict(args,replaces_event_id='u')
        result=ex.execute('update_trip',corrected,'fix')
        assert result['status']=='success'
        assert result==ex.execute('update_trip',corrected,'fix')
        assert db.get(Record,'t').payload['dates']['leg']['value']['meaning']=='arrival'
        assert ex.execute('update_trip',corrected,'stale')['reason']=='date_event_changed'
