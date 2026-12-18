"""Rehearsal-only, permissioned handoff view. No external contact operations."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Literal
import os

from PIL import Image, ImageOps, UnidentifiedImageError
from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from beta.consultation import CLOSED, add_task, rows
from beta.db import Record, Job, put, uid
from beta.locale_resources import Language, available

MAX_IMAGE = 4 * 1024 * 1024


def private_path(file_id):
    if len(file_id)!=32 or any(c not in '0123456789abcdef' for c in file_id):
        raise ValueError('Invalid attachment identifier')
    return Path(os.environ.get('BETA_PRIVATE_IMAGES','data/private-guest-images')).resolve()/file_id


def sanitize_image(content):
    try:
        with Image.open(BytesIO(content), formats=['JPEG','PNG']) as image:
            if image.width*image.height > 12_000_000 or getattr(image,'n_frames',1)!=1:
                raise ValueError('Unsupported image dimensions or animation')
            image=ImageOps.exif_transpose(image).convert('RGB')
            image.thumbnail((2048,2048))
            image.info.clear()
            buf=BytesIO()
            image.save(buf,'JPEG',quality=92)
            return buf.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, SyntaxError) as exc:
        raise HTTPException(422,'请使用清晰的单张 JPG 或 PNG，像素总数不超过 1200 万') from exc


def owned(db,s,id,kind):
    item=db.get(Record,id) if id else None
    if not item or item.owner!=s.id or item.kind!=kind:
        raise ValueError('Record unavailable in this session')
    return item


def desk(db,s):
    trip=db.get(Record,s.payload['trip_id']).payload
    release=db.get(Record,s.payload['release_id'])
    languages={}
    if release and release.payload.get('config',{}).get('locale_resources'):
        cfg=release.payload['config']
        languages['languages']={tag:pack['name'] for tag,pack in cfg['locale_resources'].items()
                                if available(cfg,tag,s.payload['mode'],s.payload.get('market',''))}
    answers=[]
    for question in trip.get('pending_questions',[]):
        if question['session_id']!=s.id:
            continue
        answer=db.get(Record,question['answer_id']) if question['answer_id'] else None
        summary=answer.payload.get('kind',answer.payload.get('action','text')) if answer and answer.owner==s.id else ''
        answers.append({**question,'answer_type':summary})
    notes={key:trip.get(key) for key in ('selected_route','current_priority','party_size','duration','travel_party','decision_participants','origin','destination')
           if trip.get(key,{}).get('state','unknown')!='unknown'}
    for k in ('dates','interests','concerns'):
        if trip.get(k):
            notes[k]=trip[k]
    if 'concerns' in notes:
        closed={q['topic'] for q in answers if q['status'] in CLOSED}
        notes['concerns']={k:v for k,v in notes['concerns'].items() if k not in closed}
    signals={k:{'value':v.get('value'),'source_ids':[e['source_id'] for e in v.get('evidence',[])]}
             for k,v in s.payload.get('communication',{}).items() if v.get('state')=='known'}
    activity=[]
    for r in rows(db,s.id,'contact_invitation','presentation','message'):
        if r.kind=='message' and (r.payload['role']!='assistant' or r.payload.get('action')=='contact_invitation'):
            continue
        activity.append({'id':r.id,'kind':r.payload.get('kind',r.payload.get('action',r.kind)),
                         **{k:r.payload[k] for k in ('product_id','release_id','message_id','complete','next_item_index') if k in r.payload}})
    latest_review=next(iter(rows(db,s.id,'advisor_review')),None)
    return {'review':({k:latest_review.payload[k] for k in ('quality','answered','pace','last_message_id','revision','route_id')} if latest_review else None),
        **languages,'revision':s.revision,'mode':s.payload['mode'],'release_id':s.payload['release_id'],
        'handoff_card':s.payload.get('handoff_card'),'human':bool(s.payload.get('handoff')),
        'questions':answers,'notes':notes,'communication':signals,'verified':s.payload.get('verified_contact',{}),
        'followup':s.payload.get('followup'),'rehearsal_only':True,'activity':activity,
        'tasks':[{'id':r.id,'revision':r.revision,**r.payload} for r in rows(db,s.id,'deliverable')],
        'images':[{'id':r.id,'revision':r.revision,'message_id':r.payload['message_id'],'review':r.payload['review']}
                  for r in rows(db,s.id,'guest_image')],
        'changes':[r.payload for r in rows(db,s.id,'question_event')]}


class Action(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id: str=Field(pattern=r'^[a-zA-Z0-9_-]{8,64}$')
    revision: int=Field(ge=1)
    target: str=''
    version: int=0
    action: Literal['claim','checking','done','cancelled','record','review_image','verify_contact']
    evidence: str=Field('',max_length=240)
    channel: Literal['here','external','undecided']='here'
    result: str=''


def act(db,s,actor,body):
    db.refresh(s,with_for_update=True)
    key=sha256(f'desk:{s.id}:{body.request_id}'.encode()).hexdigest()
    request={'actor':actor.id,**body.model_dump()}
    prior=db.get(Record,key)
    if prior:
        if prior.kind!='desk_event' or prior.payload['request']!=request:
            raise ValueError('Request id conflict')
        return
    if s.revision!=body.revision:
        raise ValueError('会话已更新，请刷新后操作')
    action=body.action
    if action=='record':
        msg=owned(db,s,body.target,'message')
        item=add_task(db,s,msg,{'excerpt':body.evidence,'channel':body.channel},actor=actor.id)
    elif action=='verify_contact':
        item=owned(db,s,body.target,'message')
        previous=s.payload.get('verified_contact',{})
        if (body.result not in ('valid','invalid','added','pending') or item.payload['role']!='user'
                or body.version!=previous.get('version',0) or not body.evidence.strip()):
            raise ValueError('请核对客户来源和核实依据')
        if item.payload.get('guest_image'):
            image=owned(db,s,item.payload['guest_image'],'guest_image')
            if image.payload['review']!='contact' and body.result in ('valid','added'):
                raise ValueError('图片尚未确认为联系资料')
        s.payload={**s.payload,'verified_contact':{'status':body.result,'source_id':item.id,
                   'version':body.version+1,'actor':actor.id,'event_id':key,'rehearsal_only':True}}
    else:
        item=owned(db,s,body.target,'guest_image' if action=='review_image' else 'deliverable')
        if item.revision!=body.version:
            raise ValueError('记录已更新，请刷新后操作')
        if action=='review_image':
            if body.result not in ('contact','unreadable','other','pending'):
                raise ValueError('Unknown attachment assessment')
            item.payload={**item.payload,'review':body.result,'actor':actor.id}
            waiting=set(s.payload.get('unreviewed_images',[]))
            waiting.discard(item.id)
            if body.result in ('pending','contact'):
                waiting.add(item.id)
            s.payload={**s.payload,'unreviewed_images':sorted(waiting)}
            verified=s.payload.get('verified_contact',{})
            if verified.get('source_id')==item.payload['message_id'] and body.result!='contact':
                s.payload={**s.payload,'verified_contact':{**verified,'version':verified['version']+1,'status':'pending'}}
        else:
            old=item.payload
            if old['status'] in ('done','cancelled'):
                raise ValueError('事项已关闭')
            if old['owner_id'] and old['owner_id']!=actor.id and actor.payload['role']!='admin':
                raise ValueError('已由其他顾问认领')
            if action in ('done','cancelled') and not body.evidence.strip():
                raise ValueError('完成或撤销需要演练核实依据')
            item.payload={**old,'status':'claimed' if action=='claim' else action,'owner_id':actor.id,
                          'last_event':key,'confirmed':action=='done'}
        item.revision+=1
    if action=='verify_contact' and item.payload.get('guest_image') and body.result!='pending':
        s.payload={**s.payload,'unreviewed_images':[i for i in s.payload.get('unreviewed_images',[]) if i!=item.payload['guest_image']]}
    if action in ('verify_contact','review_image'):
        from beta.communication import followup_block_reason
        from beta.followup_schedule import cancel
        from beta.human_control import ACTIVE
        policy=db.get(Record,s.payload['release_id']).payload['config']['policy']
        for task in db.scalars(select(Job).where(Job.owner==s.id, Job.kind=='followup',Job.status.in_(ACTIVE))):
            reason=followup_block_reason(s.payload,task.payload['purpose'],policy)
            if reason:
                cancel(db,task,reason)
    put(db,'desk_event',{'request':request,'item_id':item.id,'rehearsal_only':True},owner=s.id,id=key)


class RehearsalReview(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision: int=Field(ge=1)
    last_message_id: str
    route_id: str
    language: Language
    quality: Literal['usable','polish','major','critical']
    answered: Literal['yes','partly','no']
    pace: Literal['helpful','neutral','pressure']
    next_step: str=Field(max_length=350)
    issue: Literal['none','facts','retrieval','memory','method','execution']


def register(app,user,db_session,own_session,require,record,current_contract):
    prefix='/api/sessions/{id}/desk'

    @app.post(prefix+'/review')
    def review(id:str,body:RehearsalReview,actor=Depends(user),db=Depends(db_session)):
        s=own_session(db,id,actor)
        db.refresh(s,with_for_update=True)
        release=record(db,s.payload['release_id'],'release')
        current_contract(release)
        if body.route_id not in {r['id'] for r in release.payload['catalog']['entities'] if r['kind']=='route'}:
            raise HTTPException(422,'请选择本版线路')
        cfg=release.payload['config']
        market=s.payload.get('market','') if cfg.get('locale_resources') else ''
        if not available(cfg,body.language,s.payload['mode'],market,[body.route_id]):
            raise HTTPException(422,'本版本、接待模式、市场与产品未配置此语言')
        if s.revision!=body.revision or db.scalar(select(Job.id).where(Job.owner==s.id,Job.kind.in_(['reception','followup']),
                Job.status.in_(['queued','running'])).limit(1)):
            raise HTTPException(409,'会话已更新或仍在接待')
        history=list(rows(db,s.id,'message','presentation','tool','question_event','contact_invitation','need_change'))
        latest=next((r for r in history if r.kind=='message'),None)
        if (not latest or latest.id!=body.last_message_id or not any(r.kind=='message' and
                r.payload.get('role')=='assistant' and r.payload.get('actor')!='advisor' for r in history)):
            raise HTTPException(409,'请在模型实际答复后刷新并复核')
        review=put(db,'advisor_review',{**body.model_dump(),'release_id':release.id,'mode':s.payload['mode'],
              **({'market':market} if market else {}),
              'digest':release.payload['digest'],'evidence_ids':[r.id for r in history],
              'reviewer_id':actor.id,'role':actor.payload['role'],'rehearsal_only':True},owner=s.id)
        db.commit()
        return {'id':review.id,'recorded':True}

    @app.get(prefix)
    def preview(id:str,actor=Depends(user),db=Depends(db_session)):
        return desk(db,own_session(db,id,actor))

    @app.post(prefix)
    def update(id:str,body:Action,actor=Depends(user),db=Depends(db_session)):
        require(actor,('admin','reviewer'))
        s=own_session(db,id,actor)
        current_contract(record(db,s.payload['release_id'],'release'))
        try:
            act(db,s,actor,body)
        except ValueError as exc:
            raise HTTPException(409,str(exc))
        db.commit()
        return desk(db,s)

    @app.post(prefix+'/images')
    async def receive(id:str,request:Request,request_id:str,actor=Depends(user),db=Depends(db_session)):
        import re
        from beta.business_clock import business_now
        from beta.customer_events import receive_customer
        if not re.fullmatch('[a-zA-Z0-9_-]{8,64}',request_id):
            raise HTTPException(422,'Invalid request id')
        s=own_session(db,id,actor)
        if s.payload.get('evaluation'):
            raise HTTPException(403)
        current_contract(record(db,s.payload['release_id'],'release'))
        data=bytearray()
        async for chunk in request.stream():
            if len(data)+len(chunk)>MAX_IMAGE:
                raise HTTPException(413,'图片上限为 4 MB')
            data.extend(chunk)
        from starlette.concurrency import run_in_threadpool
        safe=await run_in_threadpool(sanitize_image,data)
        digest=sha256(safe).hexdigest()
        db.refresh(s,with_for_update=True)
        key=f'image:{id}:{request_id}'
        previous=db.scalar(select(Job).where(Job.dedup_key==key))
        if previous:
            if previous.payload.get('digest')!=digest:
                raise HTTPException(409,'Request id conflict')
            return {'job_id':previous.id}
        image_id=uid()
        msg=receive_customer(db,s,'[Customer image · content unavailable pending internal review]',business_now().isoformat())
        msg.payload={**msg.payload,'guest_image':image_id}
        s.payload={**s.payload,'unreviewed_images':[*s.payload.get('unreviewed_images',[]),image_id]}
        put(db,'guest_image',{'message_id':msg.id,'review':'pending','sha256':digest},owner=id,id=image_id)
        job=Job(kind='reception',dedup_key=key,owner=id,payload={'revision':s.revision,'message_id':msg.id,'digest':digest})
        if s.payload.get('handoff'):
            job.status='completed'
            job.result={'sent':False,'held_for_advisor':True,'reason':'human_control'}
        db.add(job)
        db.flush()
        file=private_path(image_id)
        file.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with file.open('xb') as output:
            output.write(safe)
        try:
            db.commit()
        except Exception:
            file.unlink(missing_ok=True)
            raise
        return {'job_id':job.id}

    @app.get(prefix+'/images/{image_id}')
    def image(id:str,image_id:str,actor=Depends(user),db=Depends(db_session)):
        require(actor,('admin','reviewer'))
        s=own_session(db,id,actor)
        try:
            item=owned(db,s,image_id,'guest_image')
            data=private_path(item.id).read_bytes()
            if sha256(data).hexdigest()!=item.payload['sha256']:
                raise ValueError('Attachment mismatch')
        except (ValueError,OSError):
            raise HTTPException(404)
        return Response(content=data,media_type='image/jpeg',headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})
