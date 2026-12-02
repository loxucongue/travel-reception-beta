from beta.db import Job,put
from beta.domain import TripNeeds
from beta.evaluation_checkpoint import collect_turn
from beta.evaluation_evidence import assessment_view
from test_boundaries import env


def test_turn_evidence_is_linear_and_previous_sources_remain_available(env):
    with env[1]() as db:
        trip=put(db,'trip',TripNeeds(customer_id='guest').model_dump(mode='json'))
        session=put(db,'session',{'trip_id':trip.id},id='session')
        for name in ('first','second'):
            db.add(Job(id=name,owner=session.id,kind='reception',status='completed',dedup_key=name,payload={}))
            put(db,'tool',{'name':'read_catalog','arguments':{'ids':[name]},
                          'result':{'status':'success','facts':[name]}},id=name+':0:0',owner=session.id)
        put(db,'tool',{'name':'read_catalog','arguments':{},'result':{'status':'success','facts':['another guest']}},
            owner='other',id='first:1:0')
        db.commit()
        first=collect_turn(db,'first',session.id,'first question')
        second=collect_turn(db,'second',session.id,'next question')
        assert len(first['tool_evidence'])==len(second['tool_evidence'])==1
        assert first['tool_evidence'][0]['result']['facts']==['first']
        assert second['tool_evidence'][0]['result']['facts']==['second']
        view=assessment_view([first,second])
        assert len(view['tool_records'])==2
        assert view['dialogue'][0]['available_tool_refs']==['tool-1']
        assert view['dialogue'][1]['available_tool_refs']==['tool-1','tool-2']
