from io import BytesIO
import pytest
from PIL import Image
from sqlalchemy import select

from test_boundaries import client, env, create_session
from beta.catalog_execution import CatalogExecutor
from beta.db import Record, Job, uid
from beta.communication import invitation_block_reason
from beta.consultation import focus_questions
from beta.customer_events import receive_customer


@pytest.fixture
def setup(env,monkeypatch,tmp_path):
    monkeypatch.setenv('BETA_PRIVATE_IMAGES',str(tmp_path/'guest'))
    c=client(env)
    _,r,s=create_session(c)
    return c,r,s['id'],f"/api/sessions/{s['id']}/desk"


def event(db,s,text):
    return receive_customer(db,s,text,'2026-12-12T07:20:00Z')


def test_concern_and_receipts(env,setup):
    c,r,sid,path=setup
    with env[1]() as db:
        s=db.get(Record,sid)
        m=event(db,s,'我在意額外費用')
        def call(name,**kw):
            return CatalogExecutor(db,s,r['data'],s.revision).execute(name,kw,uid())
        def save(m,**kw):
            return call('update_trip',field='concerns',topic='cost',state='known',value=m.payload['content'],
                        source_id=m.id,quote=m.payload['content'],**kw)
        save(m)
        with pytest.raises(ValueError):
            save(m,feedback='resolved')
        before=list(db.scalars(select(Record.id).where(Record.owner==sid,Record.kind=='message')))
        error=call('present',kind='consultation',answer_to='other',customer_message='好的')
        assert error['reason']=='unavailable_question_topic' and error['open_topics']==['cost']
        assert list(db.scalars(select(Record.id).where(Record.owner==sid,Record.kind=='message')))==before
        result=call('present',kind='consultation',answer_to='cost',customer_message='我會整理餐費明細',remaining='餐费',
                    commitment={'excerpt':'整理餐費明細'})
        assert result['turn_complete']
        db.commit()
        q=c.get(path).json()['questions'][0]
        assert q['status']=='partial' and q['answer_id']==result['message_id']
        save(event(db,s,'費用清楚了'),feedback='resolved')
        db.commit()
        assert c.get(path).json()['questions'][0]['status']=='resolved'
        assert 'cost' not in c.get(path).json()['notes']['concerns']
        assert call('present',kind='consultation',answer_to='cost',customer_message='好的')['open_topics']==[]
        projected=dict(db.get(Record,s.payload['trip_id']).payload)
        focus_questions(projected,s.id)
        assert 'cost' not in projected['concerns'] and 'cost' in db.get(Record,s.payload['trip_id']).payload['concerns']
        save(event(db,s,'還有其他費用嗎'))
        db.commit()
        assert c.get(path).json()['questions'][0]['status']=='open'
        save(event(db,s,'我在意的是住宿'),feedback='corrected')
        db.commit()
        assert c.get(path).json()['questions'][0]['status']=='corrected'
        assert len(c.get(path).json()['changes'])==5
        with pytest.raises(ValueError):
            save(m)
        db.rollback()
    assert c.get(path).json()['tasks'][0]['status']=='needs_review'


def test_unlinked_consultation_needs_no_extra_round_or_fabricated_topic(env,setup):
    c,r,sid,path=setup
    with env[1]() as db:
        s=db.get(Record,sid)
        m=event(db,s,'先不要傳了')
        e=CatalogExecutor(db,s,r['data'],s.revision)
        e.execute('update_communication',dict(field='proactive_permission',value='declined',
                  source_id=m.id,quote=m.payload['content']),uid())
        args=dict(kind='consultation',customer_message='明白，不打擾您了。')
        key=uid()
        reply=e.execute('present',args,key)
        assert reply['turn_complete'] and e.execute('present',args,key)==reply
        assert invitation_block_reason(s.payload,r['data']['config'])=='customer_declined_proactive_contact'
        db.commit()
    state=c.get(path).json()
    assert len(state['activity'])==1 and not state['tasks'] and not state['questions']


def test_consent_independent_and_owner_transfer(env,setup):
    c,r,sid,path=setup
    with env[1]() as db:
        s=db.get(Record,sid)
        m=event(db,s,'我有LINE，先不用加我')
        e=CatalogExecutor(db,s,r['data'],s.revision)
        for field,value in [('channel_preference','alternate_channel'),('external_consent','declined')]:
            e.execute('update_communication',dict(field=field,value=value,source_id=m.id,quote=m.payload['content']),uid())
        assert invitation_block_reason(s.payload,r['data']['config'])=='customer_declined_external_contact'
        with pytest.raises(ValueError):
            e.execute('update_communication',dict(field='external_consent',value='allowed',source_id=m.id,quote=m.payload['content']),uid())
        request=event(db,s,'請幫我轉人工')
        CatalogExecutor(db,s,r['data'],s.revision).execute('handoff',dict(reason='Guest request',
            basis='customer_transfer',source_id=request.id,quote='請幫我轉人工'),uid())
        db.commit()
        before=c.get(path).json()
        assert before['human'] and before['handoff_card']
        assert 'contact_status' not in before['communication']
        assert c.post(path.replace('/desk','/operator'),json=dict(action='takeover',request_id=uid(),revision=s.revision)).is_success
        assert c.get(path).json()['handoff_card']==before['handoff_card']


def test_receipt_review_and_conflicts(env,setup):
    c,r,sid,path=setup
    with env[1]() as db:
        s=db.get(Record,sid)
        m=event(db,s,'請整理兩人費用')
        db.commit()
    data=dict(revision=s.revision,target=m.id,action='record',request_id=uid(),evidence='整理兩人費用')
    for _ in range(2):
        result=c.post(path,json=data)
        assert result.is_success and len(result.json()['tasks'])==1
    task=result.json()['tasks'][0]
    assert c.post(path,json={**data,'evidence':'別的內容'}).status_code==409
    def change(action,version=1,evidence=''):
        return c.post(path,json=dict(action=action,request_id=uid(),target=task['id'],revision=s.revision,version=version,evidence=evidence))
    from beta.consultation import work_context
    def progress():
        with env[1]() as db:
            return work_context(db,db.get(Record,sid))
    assert progress()['unfinished_help'][0]['status']=='pending'
    assert change('claim').is_success
    assert progress()['unfinished_help'][0]['status']=='claimed'
    assert change('checking').status_code==409
    assert change('done',2).status_code==409
    assert change('checking',2).is_success
    assert progress()['unfinished_help'][0]['status']=='checking'
    assert change('done',3,'已在演练核实').json()['tasks'][0]['confirmed']
    assert not progress()['unfinished_help']
    assert progress()['closed_help']==[dict(source_id=m.id,status='done')]
    assert change('claim',3).status_code==409
    assert client(env,'annotator').post(path,json=data).status_code==403
    assert client(env,'annotator').get(path).status_code==403
    _,_,other=create_session(c)
    assert c.post('/api/sessions/'+other['id']+'/desk',json={**data,'revision':1}).status_code==409


def test_attachment_permissions_and_retries(env,setup):
    c,r,sid,path=setup
    url=path+'/images?request_id='+uid()
    assert c.post(url,content=b'not a real picture').status_code==422
    assert c.post(url,content=b'x'*(4*1024**2+1)).status_code==413
    buf=BytesIO()
    Image.new('RGB',(15,20),'blue').save(buf,'PNG')
    first=c.post(url,content=buf.getvalue())
    assert first.is_success and first.json()==c.post(url,content=buf.getvalue()).json()
    item=c.get(path).json()['images'][0]
    preview=path+'/images/'+item['id']
    assert c.get(preview).headers['cache-control']=='private, no-store'
    assert client(env,'annotator').get(preview).status_code==403
    _,_,other=create_session(c)
    assert c.get(preview.replace(sid,other['id'])).status_code==404
    with env[1]() as db:
        s=db.get(Record,sid)
        assert invitation_block_reason(s.payload,r['data']['config'])=='attachment_pending_review'
        m=db.get(Record,item['message_id'])
        with pytest.raises(ValueError):
            CatalogExecutor(db,s,r['data'],s.revision).execute('update_communication',
                dict(field='contact_status',value='provided',source_id=m.id,quote=m.payload['content']),uid())
    def mark(action,target,result,version):
        return c.post(path,json=dict(request_id=uid(),action=action,target=target,result=result,revision=s.revision,version=version,evidence='人工演练核实'))
    assert mark('verify_contact',item['message_id'],'valid',0).status_code==409
    assert mark('review_image',item['id'],'contact',1).json()['verified']=={}
    assert mark('verify_contact',item['message_id'],'valid',0).json()['verified']['status']=='valid'
    assert mark('review_image',item['id'],'unreadable',2).json()['verified']['status']=='pending'
    assert 'sha256' not in c.get(path).text
    assert c.get('/api/records/guest_image').status_code==404


def test_followup_invitation_and_rehearsal_review(env,setup):
    c,r,sid,path=setup
    from beta.db import put
    from beta.consultation import prior_display
    from beta.communication import present_invitation
    from test_introduction import catalog
    from beta.catalog_release import compile_catalog_release
    with env[1]() as db:
        s=db.get(Record,sid)
        cfg=r['data']['config']
        cfg['provider']='test'
        release=put(db,'release',compile_catalog_release(cfg,catalog(),trial=True))
        s.payload={**s.payload,'release_id':release.id}
        db.flush()
        event(db,s,'我想比較一下')
        card={'id':'r','details':{'included':{}},'material_ids':[]}
        shown=put(db,'presentation',{'release_id':release.id,'cards':[card]},owner=sid)
        assert prior_display(db,s,{'cards':[{**card,'reason':'說法不同'}]})
        assert not prior_display(db,s,{'cards':[{**card,'material_ids':['new']}]})
        put(db,'presentation',{'release_id':release.id,'kind':'introduction','product_id':'r',
                               'complete':False,'items':[{'material_id':'map'}]},owner=sid)
        def permitted_card(product,media,details=None):
            return not prior_display(db,s,{'cards':[{'id':product,'material_ids':media,'details':details or {}}]})
        assert not permitted_card('r',['map'])
        assert permitted_card('r',['map'],{'included':{}})
        assert permitted_card('r',['map','new-photo'])
        assert permitted_card('other',['map'])
        first=present_invitation(db,s,release.payload,'可以留您方便的聯繫方式嗎？',None)
        assert present_invitation(db,s,release.payload,'重复提交',None)['reason']=='invited_since_last_guest_event'
        job=Job(kind='followup',status='running',owner=sid,dedup_key=uid(),payload={'revision':s.revision})
        db.add(job);db.flush()
        assert present_invitation(db,s,release.payload,'再問一次',job.id)['reason']=='invited_since_last_guest_event'
        job.status='completed'
        db.commit()
    body=dict(revision=s.revision,last_message_id=first['message_id'],route_id='r',language='zh',
              quality='polish',answered='partly',pace='neutral',next_step='先回答',issue='method')
    assert c.post(path+'/review',json=body).is_success
    assert c.post(path+'/review',json={**body,'last_message_id':'no'}).status_code==409
    url='/api/console/catalogs/'+cfg['catalog_id']+'/readiness/'+release.id
    probe={'language':'zh','mode':'sales','as_of':'2026-12-12'}
    response=c.post(url,json=probe)
    assert response.is_success
    assert [row['reviews'][0]['grade'] for row in response.json()['rows'] if row.get('reviews')]==['polish']
    assert not any(row.get('reviews') for row in c.post(url,json={**probe,'language':'en'}).json()['rows'])
    with env[1]() as db:
        event(db,db.get(Record,sid),'我需要改一下日期')
        db.commit()
        assert db.scalar(select(Record.id).where(Record.owner==sid,Record.kind=='advisor_review'))
    assert not any(row.get('reviews') for row in c.post(url,json=probe).json()['rows'])


def test_charge_options_and_field_specific_error():
    from beta.catalog_actions import Present
    from beta.catalog_release import compile_catalog_release,default_configuration
    from beta.catalog_service import CatalogService
    from beta.config import digest
    from beta.presentation_context import model_tool_result
    from beta.tool_failures import tool_failure
    from test_introduction import catalog
    cfg=default_configuration('c')
    data=catalog()
    product=data['entities'][0]
    product['facts'].append({**product['facts'][0],'id':'fee','key':'excluded','value':'小費'})
    release=compile_catalog_release(cfg,data,trial=True)
    fact=next(f for f in CatalogService(release['catalog'],mode='sales').entities['r']['facts'] if f['key']=='excluded')
    release['config']['direct_text_approvals']=[dict(product_id='r',fact_id='fee',language='zh',mode='sales',public_digest=digest(fact))]
    body={'status':'success','items':[{'kind':'route','id':'r','financial_terms':[]}]}
    def options(mode='sales',enabled=True):
        return model_tool_result('read_catalog',{},body,snapshot=release,mode=mode,presentation_enabled=enabled)['items'][0]['charge_coverage']
    hint,=options()['documented_options']
    assert hint['when_relevant']=='小費' and hint['arguments']['reply_fields']==['excluded','tip']
    assert 'documented_options' not in options('platform')
    assert 'unconfirmed_tip_reply' not in options(enabled=False)
    Present.model_validate(hint['arguments'])
    from beta.advisor_context import advisor_context
    context=advisor_context(release,'sales',dict(trip={'selected_route':dict(state='known',value='r')}))
    assert context['products'][0]['charge_coverage']['documented_options']==[hint]
    body['items'][0]['itinerary']={'days':[{'day':1,'overnight':{'state':'known'}},{'day':2}]}
    shown=model_tool_result('read_catalog',{},body,snapshot=release,mode='sales')['items'][0]
    assert shown['itinerary_scope']['overnights']['reference_days']==[1]
    with pytest.raises(ValueError) as caught:
        Present.model_validate({**hint['arguments'],'customer_message':'Unverified free text'})
    assert tool_failure(caught.value)['fields'][0]['path']==['customer_message']
    assert not body['items'][0].get('charge_coverage')


def test_focus_retains_corrections_and_limits_other_sessions():
    qs=[dict(topic=str(i),status='open',session_id='a',source_id=str(i),feedback='',feedback_id='') for i in range(8)]
    qs[-1]['status']='corrected'
    qs[0]['session_id']='b'
    trip={'pending_questions':qs}
    focus_questions(trip,'a')
    assert len(trip['pending_questions'])==3
    assert len(trip['other_topics'])==4 and trip['other_topics'][-1]['status']=='corrected'
