import asyncio,json
from pathlib import Path
from sqlalchemy import select
from beta.catalog_store import import_catalog,document_id
from beta.db import Record,Job,put
from beta.catalog_runtime import reception
from test_boundaries import env,client,create_session


def test_import_does_not_overwrite_operator_edit_and_can_refresh_untouched_source(env):
    catalog=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))
    catalog={'routes':catalog['routes'][:1],'offers':[]}
    with env[1]() as db:
        first=import_catalog(db,catalog,[],'migration');db.commit()
        assert first['created']==1+len(catalog['routes'][0]['scenarios'])
        assert import_catalog(db,catalog,[],'migration')['unchanged']==first['created']
        catalog['routes'][0]['name']='Updated source name'
        assert import_catalog(db,catalog,[],'migration')['updated']==1
        r=db.get(Record,document_id('route',catalog['routes'][0]['id']))
        r.payload={**r.payload,'name':'Business edited name'};r.revision+=1;db.commit()
        report=import_catalog(db,catalog,[],'migration')
        assert report['operator_conflicts'] and r.payload['name']=='Business edited name'


def test_replaced_document_endpoints_are_absent(env):
    c=client(env)
    assert set(c.get('/api/domain/schemas').json()) == {'catalog','customer','trip'}
    for kind in ('route','offer','scenario','material'):
        assert c.get('/api/domain/'+kind).status_code==404
        assert c.post('/api/domain/'+kind,json={'data':{}}).status_code==404
        assert c.put('/api/domain/'+kind+'/old',json={'revision':1,'data':{}}).status_code==404
        assert c.post('/api/domain/'+kind+'/old/approve',json={'revision':1,'data':{}}).status_code==404
    assert c.post('/api/domain/route/old/review',json={'revision':1,'data':{}}).status_code==404
    assert c.get('/api/materials/old/content').status_code==404


def test_reasoning_continuation_is_ephemeral_not_persisted(env):
    c=client(env);_,release,s=create_session(c)
    response=c.post('/api/sessions/'+s['id']+'/messages',json={'content':'Two dates please','request_id':'reasoning-protocol'}).json()
    with env[1]() as db:
        j=db.get(Job,response['job_id']);j.status='running';db.commit()
    class Fake:
        calls=0
        def __init__(self,profile):pass
        async def stream(self,system,messages,tools,max_tokens,timeout):
            self.calls+=1
            if self.calls==1:
                yield {'type':'text','text':'Here is the initial explanation.'}
                yield {'type':'continuation','data':{'reasoning_content':'PRIVATE_CONTINUATION_MARKER'}}
                yield {'type':'tool','id':'dates','name':'calculate_dates','arguments':json.dumps({'start':'2027-01-01','end':'2027-01-03'})}
            else:
                assert any(m.get('reasoning_content')=='PRIVATE_CONTINUATION_MARKER' for m in messages)
                yield {'type':'text','text':'Two days apart.'}
    asyncio.run(reception(env[1],response['job_id'],Fake))
    with env[1]() as db:
        assert db.get(Job,response['job_id']).status=='completed'
        answer=db.get(Record,db.get(Job,response['job_id']).result['message_id']).payload['content']
        assert answer=='Two days apart.'
        progress=db.scalar(select(Record).where(Record.owner==s['id'],Record.kind=='progress'))
        assert progress.payload['content']=='Here is the initial explanation.'
        assert all('PRIVATE_CONTINUATION_MARKER' not in json.dumps(r.payload) for r in db.scalars(select(Record)))
        assert all('PRIVATE_CONTINUATION_MARKER' not in json.dumps(j.result) for j in db.scalars(select(Job)))


def test_annotation_freezes_trip_without_customer_contacts(env):
    c=client(env);_,release,s=create_session(c)
    with env[1]() as db:
        session=db.get(Record,s['id']);trip=db.get(Record,session.payload['trip_id'])
        customer=db.get(Record,trip.payload['customer_id'])
        customer.payload={**customer.payload,'contacts':[{'phone':'private-contact-marker'}]}
        reply=put(db,'message',{'role':'assistant','content':'A sourced answer'},owner=session.id)
        db.commit();mid=reply.id;tid=trip.id
    result=c.post('/api/annotations',json={'session_id':s['id'],'message_id':mid,'rating':'problem',
        'reason':'Missing priorities','expected':'Use current need','scope':[],'route_ids':[]})
    assert result.status_code==200
    snapshot=result.json()['data']['snapshot']
    assert snapshot['trip_at_annotation']['id']==tid
    assert 'private-contact-marker' not in json.dumps(snapshot)


def test_service_mode_does_not_assign_customer_language(env):
    c=client(env);_,release,s=create_session(c)
    assert all('language' not in mode for mode in release['data']['config']['modes'].values())
    with env[1]() as db:
        session=db.get(Record,s['id'])
        trip=db.get(Record,session.payload['trip_id'])
        customer=db.get(Record,trip.payload['customer_id'])
        assert customer.payload['language']==''
