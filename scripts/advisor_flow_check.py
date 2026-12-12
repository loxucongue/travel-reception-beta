"""Offline production-loop rehearsals. Provider decisions are scripted, never scored."""
import asyncio
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from beta.advisor_desk import desk
from beta.business_clock import frozen_business_time
from beta.catalog_actions import read_call
from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import reception
from beta.customer_events import receive_customer
from beta.db import Base,Job,Record,factory,put,uid
from beta.domain import TripNeeds
from beta.presentation_context import model_tool_result
from beta.readiness import Probe, inspect_catalog
from scripts.advisor_continuity_trial import candidate, WORK,write
from scripts.advisor_event_replay import replay,read


async def workflow(sessions,snapshot,rid):
    with sessions() as db:
        release=put(db,'release',snapshot)
        trip=put(db,'trip',TripNeeds(customer_id=uid()).model_dump(mode='json'))
        s=put(db,'session',{'release_id':release.id,'mode':'sales','trip_id':trip.id,'evaluation':'scripted'})
        db.commit()
        sid=s.id

    async def turn(text,steps):
        with sessions() as db:
            s=db.get(Record,sid)
            event=receive_customer(db,s,text,'2026-12-12T12:00:00+08:00')
            job=Job(kind='reception',status='running',dedup_key=uid(),owner=sid,payload={'revision':s.revision,'message_id':event.id})
            db.add(job)
            db.commit()
        class Fixture:
            def __init__(self,profile):
                self.used=False
            async def stream(self,system,*args):
                if self.used:
                    raise AssertionError('Unexpected model iteration in scripted execution')
                self.used=True
                for name,params in steps:
                    if name.startswith('update_'):
                        params.update(source_id=event.id,quote=text)
                    yield {'type':'tool','name':name,'id':uid(),'arguments':json.dumps(params)}
        await reception(sessions,job.id,Fixture)
        with sessions() as db:
            job=db.get(Job,job.id)
            assert job.status=='completed'
            return db.get(Record,job.result['message_id']).payload['content'],desk(db,db.get(Record,sid))

    prompt={'ids':[rid],'detail_level':'complete'}
    read_result=read_call(snapshot,'read_catalog',prompt,mode='sales')
    projected=model_tool_result('read_catalog',prompt,read_result,mode='sales',snapshot=snapshot)
    options=projected['items'][0]['charge_coverage']['documented_options']
    combined=next(o for o in options if 'excluded' in o['arguments']['reply_fields'])
    text,state=await turn('想看完整行程，也擔心小費',[
        ('update_trip',dict(field='selected_route',value=rid,state='known')),
        ('update_trip',dict(field='concerns',topic='extras',value='小費',state='known',concern_product=rid)),
        ('present',dict(kind='introduction',ids=[rid])),
        ('present',dict(**combined['arguments'],answer_to='extras',remaining='收取方式待核實'))])
    assert combined['when_relevant'] in text and state['questions'][0]['status']=='partial'
    assert sum(a['kind']=='introduction' and a['complete'] for a in state['activity'])==1
    _,state=await turn('更正，我其實是在擔心住宿安排。',[
        ('update_trip',dict(field='concerns',topic='extras',value='更正',state='known',feedback='corrected')),
        ('update_trip',dict(field='concerns',topic='lodging',value='住宿安排',state='known')),
        ('present',dict(kind='contact_invitation',answer_to='lodging',remaining='逐晚待核',
                        customer_message='我可以把住宿重點整理給您，方便用 LINE 收嗎？在這裡也可以。'))])
    assert not state['tasks'] and state['questions'][1]['status']=='corrected'
    statement='我用 LINE，同意您加我，這是演練代號 [TEST_ID]'
    _,state=await turn(statement,[
        ('update_communication',dict(field='channel_preference',value='alternate_channel')),
        ('update_communication',dict(field='external_consent',value='allowed')),
        ('update_communication',dict(field='contact_status',value='provided')),
        ('handoff',dict(reason='承接住宿整理',customer_message='收到，我會核對每晚住宿。',commitment={'excerpt':'核對每晚住宿','channel':'here'}))])
    assert state['human'] and state['handoff_card'] and len(state['tasks'])==1
    assert state['tasks'][0]['status']=='pending' and not state['verified']
    assert len(state['communication'])==3 and not state['followup']
    return dict(route=rid,committed_text=text,receipt_count=len(state['activity']),pending=1,confirmed_external=0)


async def main():
    cfg,graph=candidate()
    cfg['provider']='test'
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    probes={}
    for mode in cfg['modes']:
        for lang in ('zh','en'):
            check=inspect_catalog(snapshot,Probe(mode=mode,language=lang,as_of=date(2026,12,12),
                                departure=date(2027,3,25)), 'data/blobs')
            assert len(check['rows'])==20
            probes[mode+'-'+lang]=[{k:r.get(k) for k in ('id','intro','shown_images','missing','coverage','quote_status','offer_count')} for r in check['rows']]
    report={'scope':'synthetic provider, no model verdicts','digest':snapshot['digest'],'probes':probes,'flows':[],'events':{}}
    with TemporaryDirectory() as temp:
        engine,sessions=factory('sqlite:///'+Path(temp,'events.db').as_posix())
        try:
            Base.metadata.create_all(engine)
            with frozen_business_time('2026-12-12T12:00:00+08:00'):
                for product in ['au-cn-p11','au-cn-p9']:
                    report['flows'].append(await workflow(sessions,snapshot,product))
            for name in ('870-B-1.json','1535-B-1.json'):
                report['events'][name]=await replay(read(name),sessions,snapshot)
        finally:
            engine.dispose()
    WORK.mkdir(exist_ok=True)
    write(WORK/'offline-flows.json',report)
    print(report['flows'],len(probes))


if __name__=='__main__':
    asyncio.run(main())
