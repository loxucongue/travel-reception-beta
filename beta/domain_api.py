"""Typed, role-scoped editing surfaces shared by every configuration page."""
from fastapi import Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from typing import Literal
from copy import deepcopy
from decimal import Decimal
from sqlalchemy import select
from beta.db import Record,put,public
from beta.domain import DOCUMENT_TYPES as LEGACY_DOCUMENT_TYPES
from beta.catalog import Catalog, CatalogMaterial, PriceAdjustment, PriceCalculation, PriceEligibility
DOCUMENT_TYPES = {**LEGACY_DOCUMENT_TYPES, "catalog": Catalog}


class EditDocument(BaseModel):
    model_config=ConfigDict(extra='forbid')
    data: dict
    revision: int|None=None


class CatalogReview(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision: int
    entity_id: str
    fact_id: str | None = None
    decision: Literal['approved','conflict','retired']
    note: str = Field(min_length=1,max_length=2000)


class CatalogAssetReview(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision: int
    decision: Literal['approved','conflict','retired']
    note: str = Field(min_length=1,max_length=2000)


class MaterialMetadata(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision: int
    location: str = Field(max_length=500)
    season: str = Field(max_length=500)
    usage_permission: bool | None
    note: str = Field(min_length=1,max_length=2000)


class PriceTerms(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision: int
    base_amount: Decimal = Field(ge=0,allow_inf_nan=False)
    adjustments: list[PriceAdjustment] = Field(default_factory=list,max_length=30)
    weekdays: list[int] = Field(default_factory=list)
    minimum_notice_days: int = Field(ge=0)
    excluded_dates: list[str] = Field(default_factory=list)
    note: str = Field(min_length=1,max_length=2000)


def preserve_review_status(previous, updated):
    """Only the review endpoint grants approval, including nested price conditions."""
    if isinstance(updated, dict):
        previous=previous if isinstance(previous,dict) else {}
        if 'status' in updated:
            content=lambda obj:{k:v for k,v in obj.items() if k!='status'}
            updated['status']=previous.get('status','imported') if content(previous)==content(updated) else 'imported'
        for key,item in updated.items():
            preserve_review_status(previous.get(key),item)
    elif isinstance(updated,list):
        previous=previous if isinstance(previous,list) else []
        old={x['id']:x for x in previous if isinstance(x,dict) and 'id' in x}
        for index,item in enumerate(updated):
            prior=old.get(item['id']) if isinstance(item,dict) and 'id' in item else (previous[index] if index<len(previous) else None)
            preserve_review_status(prior,item)


def install(app,user,db_session):
    private={'customer','trip'}

    def check_kind(kind):
        if kind not in DOCUMENT_TYPES:raise HTTPException(404)

    def permission(actor,kind,r=None):
        check_kind(kind)
        if kind not in private and actor.payload['role'] not in ('admin','reviewer'):
            raise HTTPException(403,'Catalogue edits require reviewer')
        if r and kind in private and actor.payload['role']=='annotator' and r.owner!=actor.id:
            raise HTTPException(404)

    def validated(db,actor,kind,data):
        try:value=DOCUMENT_TYPES[kind].model_validate(data).model_dump(mode='json')
        except ValueError as exc:raise HTTPException(422,str(exc))
        if kind=='trip':
            customer=db.get(Record,value['customer_id'])
            if not customer or customer.kind!='customer':raise HTTPException(422,'Missing customer')
            permission(actor,'customer',customer)
            for sid in value['conversation_ids']:
                s=db.get(Record,sid)
                if not s or s.kind!='session' or (actor.payload['role']=='annotator' and s.owner!=actor.id):
                    raise HTTPException(422,'Invalid conversation reference')
            def check_claims(node):
                if isinstance(node,dict):
                    if 'state' in node and 'evidence' in node:
                        for evidence in node['evidence']:
                            if evidence['source_kind']=='operator_review':
                                if evidence['source_id']!=actor.id:raise HTTPException(422,'Operator evidence must identify current reviewer')
                            elif evidence['source_kind'] in ('customer_event','advisor_event'):
                                event=db.get(Record,evidence['source_id'])
                                if not event or event.kind!='message' or event.owner not in value['conversation_ids']:
                                    raise HTTPException(422,'Claim source is outside the trip conversations')
                                expected='user' if evidence['source_kind']=='customer_event' else 'advisor'
                                if event.payload.get('role')!=expected or not evidence['quote'] or evidence['quote'] not in event.payload.get('content',''):
                                    raise HTTPException(422,'Claim must cite actual source text and role')
                            else:raise HTTPException(422,'Product documents cannot establish customer needs')
                    for child in node.values():check_claims(child)
                elif isinstance(node,list):
                    for child in node:check_claims(child)
            check_claims(value)
        if kind=='route':value['status']='imported'
        if kind in ('offer','scenario'):value['status']='imported'
        return value

    @app.get('/api/domain/schemas')
    def schemas(actor=Depends(user)):
        return {kind:model.model_json_schema() for kind,model in DOCUMENT_TYPES.items()}

    def material_response(payload, *, catalog=False, preview=False):
        import os,hashlib
        from pathlib import Path
        from fastapi.responses import FileResponse
        data=(CatalogMaterial if catalog else DOCUMENT_TYPES['material']).model_validate(payload)
        if catalog:
            if not preview and (data.status != 'approved' or data.location.state!='known'
                    or data.usage_permission.state!='known' or data.usage_permission.value is not True):
                raise HTTPException(409,'Material not approved for customer use')
        elif not data.available or not data.sha256:raise HTTPException(409,'Material not verified')
        root=Path(os.environ.get('BETA_BLOB_ROOT','data/blobs')).resolve()
        # Ignore user-editable filesystem paths; the object key is always its hash.
        path=(root/data.sha256).resolve()
        if not path.is_relative_to(root) or not path.is_file():raise HTTPException(404,'Material file missing')
        if (not catalog and path.stat().st_size!=data.bytes) or hashlib.sha256(path.read_bytes()).hexdigest()!=data.sha256:
            raise HTTPException(409,'Material integrity mismatch')
        allowed={'image/png','image/jpeg','image/webp','image/gif','application/pdf','video/mp4'}
        mime=data.mime_type if data.mime_type in allowed else 'application/octet-stream'
        return FileResponse(path,media_type=mime,headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'},
            filename=None if mime in allowed else data.sha256)

    @app.get('/api/materials/{id}/content')
    def material_content(id:str,actor=Depends(user),db=Depends(db_session)):
        item=db.get(Record,id)
        if not item or item.kind!='material':raise HTTPException(404)
        return material_response(item.payload)

    @app.get('/api/domain/catalog/{id}/materials/{item_id}/preview')
    def preview_material(id:str,item_id:str,actor=Depends(user),db=Depends(db_session)):
        permission(actor,'catalog')
        record=db.get(Record,id)
        if not record or record.kind!='catalog':raise HTTPException(404)
        target=next((item for item in record.payload['materials'] if item['id']==item_id),None)
        if target is None:raise HTTPException(404)
        return material_response(target,catalog=True,preview=True)

    @app.put('/api/domain/catalog/{id}/prices/{item_id}/terms')
    def price_terms(id:str,item_id:str,body:PriceTerms,actor=Depends(user),db=Depends(db_session)):
        permission(actor,'catalog')
        if not body.note.strip():raise HTTPException(422,'Evidence of price terms required')
        record=db.scalar(select(Record).where(Record.kind=='catalog',Record.id==id).with_for_update())
        if not record:raise HTTPException(404)
        if record.revision!=body.revision:raise HTTPException(409,'Catalogue changed; reload first')
        value=deepcopy(record.payload)
        target=next((item for item in value['prices'] if item['id']==item_id),None)
        if target is None:raise HTTPException(404)
        from beta.domain import Evidence
        evidence=Evidence(source_id=actor.id,source_kind='operator_review',quote=body.note.strip())
        try:
            calculation=PriceCalculation(base_amount=body.base_amount,adjustments=body.adjustments,evidence=[evidence])
            eligibility=PriceEligibility(weekdays=body.weekdays,minimum_notice_days=body.minimum_notice_days,
                                         excluded_dates=body.excluded_dates,evidence=[evidence])
            target.update(calculation=calculation.model_dump(mode='json'),eligibility=eligibility.model_dump(mode='json'),
                          amount=str(calculation.final_amount),status='imported')
            value=Catalog.model_validate(value).model_dump(mode='json')
        except ValueError as exc:raise HTTPException(422,str(exc))
        put(db,'document_history',{'document_id':record.id,'revision':record.revision,'data':record.payload},owner=record.owner)
        record.payload=value;record.revision+=1
        put(db,'audit',{'action':'price_terms','target':id,'item_id':item_id,'note':body.note.strip(),'revision':record.revision},owner=actor.id)
        db.commit();return public(record)

    @app.put('/api/domain/catalog/{id}/materials/{item_id}/metadata')
    def material_metadata(id:str,item_id:str,body:MaterialMetadata,actor=Depends(user),db=Depends(db_session)):
        permission(actor,'catalog')
        if not body.note.strip():raise HTTPException(422,'Evidence of verification required')
        record=db.scalar(select(Record).where(Record.kind=='catalog',Record.id==id).with_for_update())
        if not record:raise HTTPException(404)
        if record.revision!=body.revision:raise HTTPException(409,'Catalogue changed; reload first')
        value=deepcopy(record.payload)
        target=next((item for item in value['materials'] if item['id']==item_id),None)
        if target is None:raise HTTPException(404)
        from beta.domain import Claim, Evidence
        evidence=Evidence(source_id=actor.id,source_kind='operator_review',quote=body.note.strip())
        for key,content in [('location',body.location.strip()),('season',body.season.strip()),('usage_permission',body.usage_permission)]:
            known=content is not None and content!=''
            target[key]=Claim(value=content if known else None,state='known' if known else 'unknown',
                              evidence=[evidence] if known else []).model_dump(mode='json')
        target['status']='imported'
        value=Catalog.model_validate(value).model_dump(mode='json')
        put(db,'document_history',{'document_id':record.id,'revision':record.revision,'data':record.payload},owner=record.owner)
        record.payload=value;record.revision+=1
        put(db,'audit',{'action':'material_metadata','target':id,'item_id':item_id,'note':body.note.strip(),'revision':record.revision},owner=actor.id)
        db.commit();return public(record)

    @app.get('/api/releases/{release_id}/materials/{id}/content')
    def frozen_material_content(release_id:str,id:str,actor=Depends(user),db=Depends(db_session)):
        release=db.get(Record,release_id)
        if not release or release.kind!='release':raise HTTPException(404)
        material=next((m for m in release.payload['catalog']['materials'] if m['id']==id),None)
        if not material:raise HTTPException(404)
        return material_response(material,catalog=True)

    @app.get('/api/domain/{kind}')
    def listing(kind:str,offset:int=0,limit:int=100,actor=Depends(user),db=Depends(db_session)):
        check_kind(kind)
        if offset<0 or not 1<=limit<=200:raise HTTPException(422,'Invalid pagination')
        q=select(Record).where(Record.kind==kind)
        if kind in private and actor.payload['role']=='annotator':q=q.where(Record.owner==actor.id)
        return [public(r) for r in db.scalars(q.order_by(Record.created_at,Record.id).offset(offset).limit(limit))]

    @app.post('/api/domain/{kind}')
    def create(kind:str,body:EditDocument,actor=Depends(user),db=Depends(db_session)):
        permission(actor,kind)
        value=validated(db,actor,kind,body.data)
        if kind=='catalog':preserve_review_status(None,value)
        if value.get('id') and db.scalar(select(Record.id).where(Record.kind==kind,Record.payload['id'].as_string()==value['id']).limit(1)):
            raise HTTPException(409,'Canonical ID already exists; edit its version instead')
        r=put(db,kind,value,owner=actor.id)
        put(db,'audit',{'action':'domain_create','kind':kind,'target':r.id},owner=actor.id)
        db.commit();return public(r)

    @app.put('/api/domain/{kind}/{id}')
    def update(kind:str,id:str,body:EditDocument,actor=Depends(user),db=Depends(db_session)):
        permission(actor,kind)
        r=db.scalar(select(Record).where(Record.id==id,Record.kind==kind).with_for_update())
        if not r:raise HTTPException(404)
        permission(actor,kind,r)
        if body.revision!=r.revision:raise HTTPException(409,'Document changed; reload first')
        value=validated(db,actor,kind,body.data)
        if kind == 'catalog':
            preserve_review_status(r.payload,value)
        if r.payload.get('id') and value.get('id')!=r.payload['id']:
            raise HTTPException(409,'Canonical identity is immutable')
        put(db,'document_history',{'document_id':r.id,'revision':r.revision,'data':r.payload},owner=r.owner)
        r.payload=value;r.revision+=1
        put(db,'audit',{'action':'domain_update','kind':kind,'target':r.id,'revision':r.revision},owner=actor.id)
        db.commit();return public(r)

    @app.post('/api/domain/catalog/{id}/review')
    def review_catalog(id:str,body:CatalogReview,actor=Depends(user),db=Depends(db_session)):
        permission(actor,'catalog')
        record=db.scalar(select(Record).where(Record.kind=='catalog',Record.id==id).with_for_update())
        if not record:raise HTTPException(404)
        if record.revision!=body.revision:raise HTTPException(409,'Catalogue changed; reload before review')
        value=deepcopy(record.payload)
        entity=next((e for e in value['entities'] if e['id']==body.entity_id),None)
        if not entity:raise HTTPException(404,'Entity not found')
        target=entity if body.fact_id is None else next((f for f in entity['facts'] if f['id']==body.fact_id),None)
        if target is None:raise HTTPException(404,'Fact not found in this entity')
        if body.decision=='approved':
            if target['status'] in ('conflict','retired'):
                raise HTTPException(409,'Edit and resolve the disputed content before approval')
            if body.fact_id is None and any(f['status'] not in ('approved','retired') for f in entity['facts']):
                raise HTTPException(409,'Review each active fact before approving the entity')
        before=target['status']
        target['status']=body.decision
        if body.fact_id is not None:
            entity['status']='imported'
        value=Catalog.model_validate(value).model_dump(mode='json')
        put(db,'document_history',{'document_id':record.id,'revision':record.revision,'data':record.payload},owner=record.owner)
        record.payload=value;record.revision+=1
        put(db,'audit',{'action':'catalog_review','target':record.id,'entity_id':body.entity_id,
            'fact_id':body.fact_id,'before':before,'decision':body.decision,'note':body.note,
            'revision':record.revision},owner=actor.id)
        db.commit();return public(record)

    @app.post('/api/domain/catalog/{id}/{collection}/{item_id}/review')
    def review_asset(id:str,collection:str,item_id:str,body:CatalogAssetReview,actor=Depends(user),db=Depends(db_session)):
        permission(actor,'catalog')
        if collection not in ('prices','materials','rules','financial_terms'):raise HTTPException(404)
        if not body.note.strip():raise HTTPException(422,'Review basis required')
        record=db.scalar(select(Record).where(Record.kind=='catalog',Record.id==id).with_for_update())
        if not record:raise HTTPException(404)
        if record.revision!=body.revision:raise HTTPException(409,'Catalogue changed; reload before review')
        value=deepcopy(record.payload)
        target=next((item for item in value.get(collection,[]) if item['id']==item_id),None)
        if target is None:raise HTTPException(404)
        if body.decision=='approved':
            nested=([target]+target.get('conditions',[])+[target[k] for k in ('eligibility','calculation') if target.get(k)]) if collection=='prices' else [target]
            if any(item['status'] in ('conflict','retired') for item in nested):
                raise HTTPException(409,'Resolve disputed content before approval')
            if collection=='materials':
                if target['location']['state']!='known':raise HTTPException(409,'Verify material location first')
                usage=target.get('usage_permission',{})
                if usage.get('state')!='known' or usage.get('value') is not True:
                    raise HTTPException(409,'Confirm permission for customer-facing use first')
                # Validate bytes before approving; draft preview uses the same integrity check.
                material_response({**target,'status':'approved'},catalog=True)
            for item in nested:item['status']='approved'
        before=deepcopy(next(item for item in record.payload[collection] if item['id']==item_id))
        target['status']=body.decision
        value=Catalog.model_validate(value).model_dump(mode='json')
        put(db,'document_history',{'document_id':record.id,'revision':record.revision,'data':record.payload},owner=record.owner)
        record.payload=value;record.revision+=1
        put(db,'audit',{'action':'catalog_asset_review','target':id,'collection':collection,'item_id':item_id,
            'before':before,'decision':body.decision,'note':body.note.strip(),'revision':record.revision},owner=actor.id)
        db.commit();return public(record)

    @app.post('/api/domain/route/{id}/review')
    def review(id:str,body:EditDocument,actor=Depends(user),db=Depends(db_session)):
        permission(actor,'route')
        r=db.scalar(select(Record).where(Record.kind=='route',Record.id==id).with_for_update())
        if not r:raise HTTPException(404)
        if body.revision!=r.revision:raise HTTPException(409,'Route changed')
        if r.payload.get('unresolved'):raise HTTPException(409,'Resolve route issues before review')
        if any(f.get('status')=='conflict' for f in r.payload.get('facts',[])):
            raise HTTPException(409,'Resolve conflicting product facts before review')
        if any(f.get('separation_status','raw')!='reviewed' for f in r.payload.get('facts',[]) if f.get('status')!='retired'):
            raise HTTPException(409,'Review extracted product evidence before approving the route')
        put(db,'document_history',{'document_id':r.id,'revision':r.revision,'data':r.payload},owner=r.owner)
        value={**r.payload,'status':'reviewed'}
        DOCUMENT_TYPES['route'].model_validate(value)
        r.payload=value;r.revision+=1
        put(db,'audit',{'action':'route_reviewed','target':r.id,'revision':r.revision},owner=actor.id)
        db.commit();return public(r)

    @app.post('/api/domain/{kind}/{id}/approve')
    def approve(kind:str,id:str,body:EditDocument,actor=Depends(user),db=Depends(db_session)):
        if kind not in ('offer','scenario'):raise HTTPException(404)
        permission(actor,kind)
        r=db.scalar(select(Record).where(Record.kind==kind,Record.id==id).with_for_update())
        if not r:raise HTTPException(404)
        if body.revision!=r.revision:raise HTTPException(409,'Document changed; reload first')
        if r.payload.get('status') in ('conflict','retired'):
            raise HTTPException(409,'Resolve conflicts in a new draft before approval')
        try:value=DOCUMENT_TYPES[kind].model_validate({**r.payload,'status':'approved'}).model_dump(mode='json')
        except ValueError as exc:raise HTTPException(422,str(exc))
        route_ids=[value['route_id']] if kind=='offer' else value.get('route_ids',[])
        for route_id in route_ids:
            if not db.scalar(select(Record.id).where(Record.kind=='route',Record.payload['id'].as_string()==route_id).limit(1)):
                raise HTTPException(422,'Referenced route does not exist')
        put(db,'document_history',{'document_id':r.id,'revision':r.revision,'data':r.payload},owner=r.owner)
        r.payload=value;r.revision+=1
        put(db,'audit',{'action':kind+'_approved','target':r.id,'revision':r.revision},owner=actor.id)
        db.commit();return public(r)
