"""Operational console controls. No model calls or publication shortcuts."""
from copy import deepcopy
from typing import Literal
from uuid import uuid4

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from beta.auth import password_hash
from beta.db import Record, public, put, now
from beta.config import digest


class UserInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str = Field(min_length=1, max_length=100)
    role: Literal['admin', 'reviewer', 'editor', 'annotator']
    password: str = Field(min_length=12, max_length=200)
    request_id: str = Field(min_length=8, max_length=100)


class UserEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int
    role: Literal['admin', 'reviewer', 'editor', 'annotator']
    disabled: bool = False
    password: str | None = Field(None, min_length=12, max_length=200)
    request_id: str = Field(min_length=8, max_length=100)


class IssueDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    catalog_id: str
    catalog_revision: int
    manifest_id: str
    index: int = Field(ge=0)
    action: Literal['resolve', 'defer', 'reopen']
    change_id: str | None = None
    note: str = Field(min_length=1, max_length=4000)
    request_id: str = Field(min_length=8, max_length=100)


def install(app, user, db_session, staff, record, cas, receipt, finish):
    def admin(actor):
        if actor.payload['role'] != 'admin':
            raise HTTPException(403, '账号管理需要管理员权限')

    def user_public(r):
        return {'id': r.id, 'username': r.owner, 'revision': r.revision,
                'role': r.payload['role'], 'disabled': r.payload.get('disabled', False)}

    def lock_admin(db, actor):
        # Serialize account changes, including two concurrent last-admin edits.
        rows = list(db.scalars(select(Record).where(Record.kind=='user').order_by(Record.id).with_for_update()))
        active = next((r for r in rows if r.id==actor.id), None)
        if not active or active.payload.get('disabled') or active.payload['role']!='admin':
            raise HTTPException(403)
        return rows

    @app.get('/api/console/users')
    def users(actor=Depends(user), db=Depends(db_session)):
        admin(actor)
        return [user_public(r) for r in db.scalars(select(Record).where(Record.kind=='user').order_by(Record.owner))]

    @app.get('/api/console/object-template')
    def template(catalog_id: str, collection: str, name: str, kind: str='route', product_id: str='', actor=Depends(user), db=Depends(db_session)):
        staff(actor);cat=record(db,catalog_id,'catalog')
        if not name.strip() or len(name)>200:raise HTTPException(422,'请填写名称')
        from beta.catalog import Entity, CatalogPrice, FinancialTerm, ScopedRule
        evidence=[{'source_id':'console:'+actor.id,'source_kind':'operator_review','quote':name.strip()}]
        common={'id':'new-'+uuid4().hex[:24],'evidence':evidence}
        product=next((e for e in cat.payload['entities'] if e['id']==product_id),None)
        try:
            if collection=='entities':value=Entity(**common,kind=kind,names={'zh':name.strip(),'en':''},source_version='business-draft').model_dump(mode='json')
            elif collection=='prices' and product:
                value=CatalogPrice(**common,product_id=product_id,supplier_id=product.get('supplier_id') or '',conditions=[]).model_dump(mode='json')
                if not product.get('supplier_id'):raise ValueError('请先在产品资料填写供应商，再建立对应报价')
            elif collection=='financial_terms' and product:value=FinancialTerm(**common,product_id=product_id,kind='pricing_condition',description=name.strip()).model_dump(mode='json')
            elif collection=='rules':value=ScopedRule(**common,key=name.strip(),value='',kind='fact').model_dump(mode='json')
            elif collection=='introductions' and product and product['kind']=='route':value={**common,'product_id':product_id,'version':name.strip(),'items':[],'service_modes':[],'status':'imported'}
            else:raise ValueError('请选择合法类型及所属产品')
        except ValueError as exc:raise HTTPException(422,str(exc))
        return value

    @app.post('/api/console/users')
    def create_user(body: UserInput, actor=Depends(user), db=Depends(db_session)):
        admin(actor)
        # Passwords never enter durable request receipts or audit payloads.
        request={'op':'create_user', **body.model_dump(exclude={'password'}), 'password_digest':digest(body.password)}
        rid, prior=receipt(db,actor,body.request_id,request)
        if prior is not None:return prior
        rows=lock_admin(db,actor)
        name=body.username.strip()
        if not name or any(r.owner.casefold()==name.casefold() for r in rows):
            raise HTTPException(409,'账号名称为空或已存在')
        r=put(db,'user',{'role':body.role,'password':password_hash(body.password),'disabled':False},owner=name)
        put(db,'audit',{'action':'create_user','target':r.id,'role':body.role},owner=actor.id)
        return finish(db,actor,rid,request,user_public(r))

    @app.put('/api/console/users/{id}')
    def edit_user(id: str, body: UserEdit, actor=Depends(user), db=Depends(db_session)):
        admin(actor)
        request={'op':'edit_user','id':id,**body.model_dump(exclude={'password'}),'password_digest':digest(body.password)}
        rid,prior=receipt(db,actor,body.request_id,request)
        if prior is not None:return prior
        rows=lock_admin(db,actor);r=record(db,id,'user')
        if r.revision!=body.revision:raise HTTPException(409,'账号已修改，请刷新')
        if id==actor.id and (body.disabled or body.role!='admin'):
            raise HTTPException(409,'不能停用或降级当前登录的管理员')
        if (body.disabled or body.role!='admin') and not any(x.id!=id and x.payload['role']=='admin' and not x.payload.get('disabled') for x in rows):
            raise HTTPException(409,'至少保留一个启用的管理员')
        value={**r.payload,'role':body.role,'disabled':body.disabled}
        if body.password:value['password']=password_hash(body.password)
        cas(db,r,value)
        if body.password or body.disabled or body.role!=actor.payload.get('role'):
            for login in db.scalars(select(Record).where(Record.kind=='login',Record.owner==id)):
                db.delete(login)
        put(db,'audit',{'action':'edit_user','target':id,'role':body.role,'disabled':body.disabled,'password_reset':bool(body.password)},owner=actor.id)
        return finish(db,actor,rid,request,user_public(r))

    @app.get('/api/console/change-search')
    def change_search(catalog_id: str, q: str='', status: str='', offset: int=0, limit: int=20, actor=Depends(user), db=Depends(db_session)):
        staff(actor);record(db,catalog_id,'catalog')
        if offset<0 or not 1<=limit<=100 or len(q)>200:raise HTTPException(422)
        # Catalog-scoped history; exact full-text UI matching, not customer semantics.
        rows=list(db.scalars(select(Record).where(Record.kind=='catalog_change',Record.owner==catalog_id).order_by(Record.created_at.desc(),Record.id)))
        def match(r):
            p=r.payload
            return (not status or p['status']==status) and (not q or q.casefold() in str([p.get('after',{}),p.get('note',''),r.id]).casefold())
        rows=[r for r in rows if match(r)]
        return {'total':len(rows),'items':[public(r) for r in rows[offset:offset+limit]]}

    @app.get('/api/console/changes/{id}/lifecycle')
    def lifecycle(id: str, actor=Depends(user), db=Depends(db_session)):
        staff(actor);r=record(db,id,'catalog_change');releases=set(r.payload.get('releases',[]))
        related=[]
        for x in db.scalars(select(Record).where(Record.kind.in_(['evaluation','deployment','session']))):
            if x.payload.get('release_id') in releases:
                related.append({'id':x.id,'kind':x.kind,'at':public(x)['created_at'],
                                'release_id':x.payload.get('release_id'),'status':x.payload.get('status'),
                                'business_review':x.payload.get('business_review')})
        return {'release_ids':list(releases),'related':related,'publication_is_separate':True}

    @app.get('/api/console/issues')
    def issues(catalog_id: str, actor=Depends(user), db=Depends(db_session)):
        staff(actor);cat=record(db,catalog_id,'catalog')
        result=[]
        for r in db.scalars(select(Record).where(Record.kind=='issue_decision',Record.owner==catalog_id).order_by(Record.created_at.desc())):
            p=r.payload;state=p['action']
            if state=='resolve':
                change=db.get(Record,p.get('change_id'))
                current=next((v for v in cat.payload.get(change.payload['collection'],[]) if v['id']==change.payload['item_id']),None) if change else None
                if not current or digest(current)!=change.payload.get('applied_digest'):state='reopened'
            result.append({**public(r),'effective_status':state})
        return result

    @app.post('/api/console/issues')
    def decide_issue(body: IssueDecision, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        if actor.payload['role']=='editor':raise HTTPException(403,'问题决定需要审核员')
        request={'op':'issue',**body.model_dump()};rid,prior=receipt(db,actor,body.request_id,request)
        if prior is not None:return prior
        cat=record(db,body.catalog_id,'catalog');manifest=record(db,body.manifest_id,'import_manifest')
        if cat.revision!=body.catalog_revision:raise HTTPException(409,'目录已修改，请刷新')
        if manifest.payload.get('catalog_id')!=cat.id or body.index>=len(manifest.payload.get('decisions',[])):
            raise HTTPException(422,'问题不属于此目录')
        if not body.note.strip():raise HTTPException(422,'请写明处理依据及暂不启用范围')
        if body.action=='resolve':
            c=record(db,body.change_id,'catalog_change') if body.change_id else None
            ref={'manifest_id':manifest.id,'index':body.index}
            if not c or c.owner!=cat.id or c.payload.get('source_issue')!=ref or c.payload['status']!='approved':
                raise HTTPException(409,'需关联本问题已确认的变更单')
            current=next((v for v in cat.payload[c.payload['collection']] if v['id']==c.payload['item_id']),None)
            if digest(current)!=c.payload['applied_digest']:raise HTTPException(409,'关联内容已变化，需重新审核')
        r=put(db,'issue_decision',{**body.model_dump(exclude={'request_id'}),'actor':actor.id},owner=cat.id)
        return finish(db,actor,rid,request,public(r))

    from beta.console_imports import install as install_imports
    install_imports(app,user,db_session,staff,record,cas,receipt,finish)
