"""Offline action tests on frozen, de-identified development histories.

No completion provider. Retain the original seller messages only as dialogue.
Every new branch after the stated cutoff is a tester's choice, never a Flash
generation. Product facts and calculations must come from the real executor.
"""
import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
import sqlite3
import sys
import tempfile

from sqlalchemy import select

from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.db import Base, Job, Record, factory, put
from beta.replay_timing import timestamp
from scripts.offline_consultation_evidence import offline
from scripts.sales_decision_trial import CONTROL, ROOT, TRIAL, build_advisor_trial, read
from scripts.timed_rehearsal import new_session

BASE=TRIAL/'flash/ten19g'
FROZEN=BASE/'frozen/D'
ZHT=dict(display_language='zh',chinese_script='Hant')


def tool_views(messages):
    results=[json.loads(m['content']) for m in messages if m['role']=='tool']
    refs={}
    for row in results:
        refs.update(row.get('tool_values_by_ref',{}))

    def unpack(item):
        if isinstance(item,list):
            return [unpack(value) for value in item]
        if not isinstance(item,dict):
            return item
        if 'tool_value_ref' in item:
            return unpack(refs[item['tool_value_ref']])
        return {k:unpack(v) for k,v in item.items()}

    return [unpack(r['data'] if 'tool_values_by_ref' in r else r) for r in results]


def seed(db,archive,snap,tape,row):
    """Use pre-action needs and only earlier messages and visible receipts."""
    assert tape['digest']==CONTROL and tape['customer_tape_complete']
    previous=(row['interrupted'] or [tape['dialogue'][tape['dialogue'].index(row)-1]])[-1]
    rid=put(db,'release',snap,owner='evaluation').id
    sid,_,_=new_session(db,tape['case'],rid,'local-action-check')
    session=db.get(Record,sid)
    trip=db.get(Record,session.payload['trip_id'])
    trip.payload={**previous['trip'],'customer_id':trip.payload['customer_id']}
    session.payload={**session.payload,'communication':previous['communication']}
    j=archive.execute('select payload from jobs where id=? and owner=?',
                      (row['job_id'],tape['session_id'])).fetchone()
    payload=json.loads(j[0])
    session.revision=payload['revision']
    target=payload['message_id']
    rows=archive.execute("select id,kind,payload,created_at from records where owner=? and kind in "
                         "('message','presentation','contact_invitation') order by created_at,rowid",
                         (tape['session_id'],))
    prefix=[]
    for key,kind,raw,created_at in rows:
        item=json.loads(raw)
        # Reconstruct a SAME-CATALOGUE prefix for the new trial. No historical
        # quote calculation, pending task or permission to deliver is imported.
        if item.get('release_id'):
            item={**item,'release_id':rid}
        db.add(Record(id=key,kind=kind,payload=item,owner=sid,created_at=datetime.fromisoformat(created_at)))
        if kind=='message':
            prefix.append(key)
        if key==target:
            assert kind=='message' and item['role']=='user'
            break
    else:
        raise ValueError('No matching source message')
    job=Job(kind='reception',status='running',owner=sid,dedup_key='probe',
            payload={'revision':session.revision,'message_id':target})
    db.add(job)
    db.flush()
    return sid,job.id,prefix


def choose(cid,turn,step,original,views,fn,system,audit):
    """Explicit branch choices. No semantic classifier or production routing here."""
    def old(i):
        tool=original[i]
        return tool['name'],tool['arguments']

    if cid==1979:
        if step==0:
            return [old(0),old(1)]
        if step==1:
            return [old(2)]
        if step==2:
            data=views[-1]
            flow=data['current_consultation']['fare_delivery']
            assert len(flow['current_guest_events'])==3 and 'presentation_arguments' not in data
            audit['messages_at_price']=len(flow['current_guest_events'])
            audit['price_routes']=list(flow)[1:]
            return [('present',{**old(3)[1],'quote_source_id':data['quote_record_id']})]
        if step==3:
            assert views[-1]['reason']=='choose_fare_completion' and not views[-1]['displayed']
            audit['historical_terminal']=views[-1]['reason']
            ref=views[-2]['current_consultation']['fare_delivery']['fare_and_separate_answer']
            return [('consult_guest',dict(customer_message='從成都到林芝能不能搭高鐵直達，我這裡還沒有核實當天的車次，先別照直達來訂票喔。兩位跟三位的團費我放在一起，您也方便比較。',
               verification=None,quote_source_id=ref['quote_source_id'],ids=ref['ids'],**ZHT))]
    if cid==1674:
        if step==0:
            return [old(0)]
        if step in (1,2):
            option=views[-1]['current_consultation']['date_count_option']
            parts=option['parts']
            assert parts['inclusive_from_split']==8 and parts['excluded_before_split']==2
            audit['partition']={k:v for k,v in parts.items() if k not in ('guest_event_ids','context_year_sources','scope')}
            if step==1:
                return [('calculate_dates',option['calculate_dates'])]
            assert option['optional_question']['asked_for']==['return_endpoint']
            return [('present',{**option['presentation'],'asked_for':['return_endpoint'],**ZHT})]
    if cid==1468:
        if step==0:
            return [old(0)]
        if step==1:
            audit['group_terms_visible']='au-cn-w8-clean-group_terms' in system
            assert audit['group_terms_visible']
            return [old(1)]
        if step==2:
            assert views[-1]['reason']=='choose_social_closing' and not views[-1]['displayed']
            audit['historical_terminal']=views[-1]['reason']
            return [('wait',{**old(1)[1],'acknowledgement':{'choice':'take_time','locale':'zh_hant'}})]
    if cid==870 and turn==3:
        if step==0:
            return [old(0)]
        if step==1:
            audit['method_supplied']='只说明谁同行' in system
            assert audit['method_supplied']
            return [('quick_reply',{'choice':'older_or_younger','locale':'zh_hant'})]
    if cid==870 and turn==5:
        quick=fn['quick_reply']['parameters']['properties']
        audit['invitation_available']='invitation' in quick
        assert not audit['invitation_available']
        if step==0:
            return [('show_detail',dict(product_id=old(0)[1]['ids'][0],section=old(0)[1]['detail_key'],**ZHT))]
        if step==1:
            assert views[-1]['reason']=='choose_detail_completion' and not views[-1]['displayed']
            audit['historical_terminal']=views[-1]['reason']
            return [('quick_reply',{'choice':'share_for_discussion','locale':'zh_hant'})]
    raise ValueError((cid,step,[(v.get('status'),v.get('reason')) for v in views]))


async def run_branch(snap,archive,cid,turn,home,*,earlier_answer=None):
    tape=read(FROZEN/f'{cid}-B-1.json')
    row=next(t for t in tape['dialogue'] if t.get('source_turn')==turn)
    directory=FROZEN/'requests'/f'{cid}-B-1'
    first=next(data['body']['messages'] for p in sorted(directory.glob('*.json'))
               if (data:=read(p))['job']==row['job_id'])
    original=[(m['role'],m['content']) for m in first if m['role'] in ('user','assistant')]
    audit={'turn':turn,'steps':[],'evidence':'recorded prefix + scripted tool decisions'}
    branch='control' if earlier_answer else 'recorded'
    engine,ss=factory('sqlite:///'+(Path(home)/f'{cid}-{turn}-{branch}.db').as_posix())
    try:
        Base.metadata.create_all(engine)
        with ss.begin() as db:
            sid,jid,prefix=seed(db,archive,snap,tape,row)
            if earlier_answer:
                # Explicit counterfactual, never included in historical counts.
                # Replace just the earlier outgoing invitation in THIS temporary copy.
                assert (cid,turn)==(870,5)
                invitation,=list(db.scalars(select(Record).where(
                    Record.kind=='contact_invitation',Record.owner==sid)))
                previous=db.get(Record,invitation.payload['message_id'])
                assert previous.id in prefix and previous.payload['action']=='contact_invitation'
                pos=prefix.index(previous.id)
                assert original[pos]==('assistant',previous.payload['content'])
                original[pos]=('assistant',earlier_answer)
                previous.payload=dict(role='assistant',content=earlier_answer,action='consultation',
                    asked_for=['composition'],release_id=previous.payload['release_id'])
                db.delete(invitation)
                audit['evidence']='counterfactual T3 reply and receipt only, same guest messages'

        class Actions:
            def __init__(self,_):
                self.i=0

            async def stream(self,system,messages,tools,*args,**kwargs):
                if self.i==0:
                    assert [(m['role'],m['content']) for m in messages]==original
                    audit['prior_and_current_messages']=len(original)
                fn={item['function']['name']:item['function'] for item in tools}
                if earlier_answer:
                    assert self.i==0
                    props=fn['quick_reply']['parameters']['properties']
                    assert 'line' in props['invitation']['enum']
                    batch=[('quick_reply',dict(choice='share_for_discussion',locale='zh_hant',invitation='line'))]
                else:
                    batch=choose(cid,turn,self.i,row['tool_evidence'],tool_views(messages),fn,system,audit)
                audit['steps'].append([k for k,_ in batch])
                self.i+=1
                for j,(name,data) in enumerate(batch):
                    assert name in fn
                    yield dict(type='tool',name=name,id=f'{self.i}-{j}',arguments=json.dumps(data,ensure_ascii=False))

        with frozen_business_time(timestamp(row['business_time'])):
            await reception(ss,jid,Actions)
        with ss() as db:
            job=db.get(Job,jid)
            assert job.status=='completed' and job.result['sent'] is False
            audit['action']=job.result['action']
            records=list(db.scalars(select(Record).where(Record.owner==sid)))
            answer,=[v.payload for v in records if v.kind=='message' and v.id not in prefix]
            audit['example']=answer['content']
            assert not db.scalar(select(Record.id).where(Record.kind=='cost'))
            invitations=[v for v in records if v.kind=='contact_invitation' and v.payload['job_id']==jid]
            assert len(invitations)==int(bool(earlier_answer))
            if earlier_answer:
                receipt,=invitations
                assert receipt.payload['request']['option']=='line'
                assert db.get(Record,receipt.payload['message_id']).payload==answer
                audit['invitation_receipts']=len(invitations)
            if cid==1979:
                receipt=answer['source_receipt']
                price=db.get(Record,receipt['presentation_id'])
                assert price.payload['quote_source_id']==receipt['quote_source_id']
                assert price.payload['product_id']=='au-cn-l8' and price.payload['delivery_confirmed'] is False
                data=price.payload['quotation']['party_comparison']
                assert [(x['adults'],x['amount']) for x in data['rows']]==[(2,'8280'),(3,'8280')]
                assert not data['availability_confirmed'] and data['notice_calculation']['minimum_notice_days']==45
                audit['fare']={'product':data['product_id'],'currency':data['currency'],
                    'rows':[[x['adults'],x['amount']] for x in data['rows']],
                    'days':data['eligible_departure_dates'],'notice':data['notice_calculation']['minimum_notice_days']}
            if cid==1468:
                assert answer['social_choice']=='take_time'
                assert db.get(Record,db.get(Record,sid).payload['trip_id']).payload['party_size']['value']==3
            if cid==1674:
                assert answer['source_receipt']['calendar_partition']['inclusive_from_split']==8
                assert answer['source_receipt']['calendar_question']=='return_endpoint'
            if cid==870 and turn==5:
                # A service offer must have an executable path. Inspect the
                # released two-image summary independently, not as a delivery.
                from beta.advisor_service import groups
                from beta.catalog_service import CatalogService
                pid=row['tool_evidence'][-1]['arguments']['ids'][0]
                available=groups(CatalogService(snap['catalog'],mode=tape['case']['mode']).introduce([pid],'zh'))
                audit['shareable_images']=len(available['share_overview']['material_ids'])
                assert audit['shareable_images']==2
            return audit
    finally:
        engine.dispose()


async def run():
    snap=build_advisor_trial()
    original=read(TRIAL/CONTROL[:12]/'candidate.json')
    assert snap['catalog']==original['catalog'] and original['digest']==CONTROL
    summary={'candidate':snap['digest'],'source':CONTROL,'branches':{},
             'scope':'Same catalogue, prior display and message records mapped to isolated trial, no old executable prices.'}
    path=ROOT/'private/ten19/four-actions.json'
    archive=sqlite3.connect((BASE/'replays.db').as_uri()+'?mode=ro',uri=True)
    try:
        with tempfile.TemporaryDirectory() as home:
            for cid,turn in ((1468,4),(1674,6),(1979,3),(870,3),(870,5)):
                label=f'{cid}T{turn}'
                branch=await run_branch(snap,archive,cid,turn,home)
                summary['branches'][label]=branch
                print(label,branch['action'],flush=True)
            summary['counterfactual']=await run_branch(snap,archive,870,5,home,
                earlier_answer=summary['branches']['870T3']['example'])
    finally:
        archive.close()
    path.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
    print('Checked',snap['digest'])


if __name__=='__main__':
    os.environ.update(PAID_MODELS_ENABLED='false',MODEL_PROFILES='{}')
    # Windows constructs an internal loopback socket pair for the event loop.
    with asyncio.Runner() as runner:
        runner.get_loop()
        sys.addaudithook(offline)
        runner.run(run())
