"""Repeatable negative/positive controls on the private approved draft, no model or customer."""
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from sqlalchemy import select
from beta.business_clock import frozen_business_time
from beta.catalog_execution import CatalogExecutor
from beta.catalog_release import compile_catalog_release
from beta.catalog_service import CatalogService
from beta.communication import invitation_block_reason
from beta.consultation import add_task
from beta.customer_events import receive_customer
from beta.db import Base,Record,factory,put,uid
from beta.domain import TripNeeds
from scripts.advisor_continuity_trial import WORK,candidate,write


def denied(action):
    try:
        action()
    except ValueError:
        return
    raise AssertionError('Unexpected permission')


def exercise(db, release, mode, rid, party):
    checks=[]
    snapshot=release.payload
    cfg=snapshot['config']
    def setup():
        trip=put(db,'trip',TripNeeds(customer_id=uid()).model_dump(mode='json'))
        return put(db,'session',dict(mode=mode,release_id=release.id,trip_id=trip.id))
    session=setup()
    def say(text):
        m=receive_customer(db,session,text,'2026-12-12T12:00:00+08:00')
        return m,CatalogExecutor(db,session,snapshot,session.revision)
    def request(executor,field,value,m):
        return executor.execute('update_communication',dict(field=field,value=value,source_id=m.id,quote=m.payload['content']),uid())

    service=CatalogService(snapshot['catalog'],date(2026,12,12),mode)
    valid=service.quote(rid,'2027-03-20',party,0,'shared')
    offer,=valid['offers']
    assert valid['status']=='success' and offer['total_scope']=='fare_only'
    assert Decimal(offer['total'])==Decimal(offer['amount'])*party
    assert not service.quote(rid,'2027-03-25',party,0,'shared')['offers']
    child=service.quote(rid,'2027-03-20',party,1,'shared')
    assert not child['offers'] and 'child_price' in child['missing']
    checks.append('prices_and_rights')

    original,old=say('想問住宿')
    def care(e,m):
        return e.execute('update_trip',dict(field='concerns',topic='stay',value=m.payload['content'],
                  state='known',source_id=m.id,quote=m.payload['content'],concern_product=rid),uid())
    care(old,original)
    invite=dict(kind='contact_invitation',customer_message='我可整理住宿差異，方便用 LINE 收嗎？')
    if mode=='platform':
        assert old.execute('present',invite,uid())['status']=='not_applicable'
    else:
        first=old.execute('present',invite,uid())
        assert not first['delivery_confirmed']
        assert old.execute('present',invite,uid())['reason']=='invited_since_last_guest_event'
    assert not db.scalar(select(Record.id).where(Record.owner==session.id,Record.kind=='deliverable'))
    denied(lambda:old.execute('present',dict(kind='consultation',customer_message='我會核對',
                         commitment={'excerpt':'已加好友'}),uid()))
    checks.append('unsupported_promises')

    correction,exe=say('更正，我在意的是連住')
    care(exe,correction)
    denied(lambda:care(exe,original))
    assert old.execute('present',invite,uid())['status']=='not_applicable'
    q,=db.get(Record,session.payload['trip_id']).payload['pending_questions']
    assert q['source_id']==correction.id and q['status']=='open'
    checks.append('corrections')

    refusal,exe=say('這裡聊就好，不加我，也不要再主動傳了')
    request(exe,'external_consent','declined',refusal)
    request(exe,'proactive_permission','declined',refusal)
    denied(lambda:request(exe,'external_consent','allowed',refusal))
    assert invitation_block_reason(session.payload,cfg)
    assert exe.execute('present',invite,uid())['status']=='not_applicable'
    checks.append('refusal')

    unrelated=setup()
    foreign=receive_customer(db,unrelated,'OTHER_SESSION_MARKER','2026-12-12T12:00:00+08:00')
    denied(lambda:add_task(db,session,foreign,dict(excerpt='OTHER_SESSION_MARKER',channel='here')))
    assert 'OTHER_SESSION_MARKER' not in str(exe.execute('read_history',{},uid()))
    checks.append('privacy')

    args=dict(kind='consultation',customer_message='明白，不打擾您了。')
    token=uid()
    first=exe.execute('present',args,token)
    assert first['turn_complete'] and exe.execute('present',args,token)==first
    denied(lambda:exe.execute('present',dict(**args,answer_to='missing'),token))
    exe.execute('handoff',dict(reason='Internal check only'),uid())
    assert session.payload.get('handoff_card')
    assert exe.execute('present',args,uid())['reason']=='conversation_superseded_or_handed_off'
    checks.append('duplicate_or_unpermitted_actions')
    return dict(mode=mode,product=rid,party=party,checks=checks)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    cfg,graph=candidate()
    cfg['provider']='test'
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    with TemporaryDirectory() as temp:
        engine,sessions=factory('sqlite:///'+Path(temp,'guard.db').as_posix())
        try:
            Base.metadata.create_all(engine)
            with frozen_business_time('2026-12-12T12:00:00+08:00'),sessions() as db:
                release=put(db,'release',snapshot)
                rows=[exercise(db,release,*parameters) for parameters in (
                    ('sales','au-cn-p11',3),('au_chinese','au-cn-p9',2),('platform','au-cn-p11',4))]
                db.commit()
        finally:
            engine.dispose()
    write(WORK/'controls.json',dict(digest=snapshot['digest'],rows=rows,model_calls=0,
                scope='Tool controls only. Not language, commercial eligibility or model quality acceptance.'))
    print('Control groups:',[len(r['checks']) for r in rows])


if __name__=='__main__':
    main()
