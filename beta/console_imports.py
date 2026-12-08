"""Bounded source intake, durable extraction, explicit mapping to a new catalog.

Documents are data: no embedded scripts, URLs, or instructions are executed.
"""
import base64
from copy import deepcopy
import hashlib
from html.parser import HTMLParser
import io
import os
from pathlib import Path, PurePosixPath
import stat
from typing import Literal
import zipfile
from uuid import uuid4

from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select
from beta.db import Record, Job, put, public
from beta.catalog import Catalog, CatalogMaterial, Entity, CatalogFact
from beta.catalog_release import default_configuration

MAX_UPLOAD=100*1024*1024
MAX_EXPANDED=250*1024*1024


def blobs():
    p=Path(os.environ.get('BETA_BLOB_ROOT','data/blobs')).resolve();p.mkdir(parents=True,exist_ok=True)
    return p


def save_blob(raw):
    sha=hashlib.sha256(raw).hexdigest();p=blobs()/sha
    if not p.exists():
        temp=p.with_name(sha+'.'+uuid4().hex+'.tmp');temp.write_bytes(raw);os.replace(temp,p)
    return sha


class TextHTML(HTMLParser):
    def __init__(self):
        super().__init__();self.hidden=0;self.lines=[];self.images=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style','noscript'):self.hidden+=1
        if not self.hidden:
            if tag in ('h1','h2','h3','h4','p','div','tr','li','br'):self.lines.append('\n')
            if tag in ('td','th'):self.lines.append(' | ')
            if tag=='img':self.images.append(dict(attrs).get('src',''))
    def handle_endtag(self,tag):
        if tag in ('script','style','noscript'):self.hidden=max(0,self.hidden-1)
        if not self.hidden and tag in ('p','div','tr','li','h1','h2','h3','h4'):self.lines.append('\n')
    def handle_data(self,data):
        if not self.hidden:self.lines.append(data)


def decode(raw):
    for encoding in ('utf-8-sig','gb18030'):
        try:return raw.decode(encoding)
        except UnicodeError:pass
    raise ValueError('文本编码无法识别，请另存为 UTF-8')


def extract(raw,name):
    """Return every file's outcome. Structural extraction only, no guessed facts."""
    entries=[];total=0
    if name.lower().endswith('.zip'):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            infos=z.infolist()
            if len(infos)>1500 or sum(i.file_size for i in infos)>MAX_EXPANDED:raise ValueError('压缩包展开超过250MB或1500项')
            seen=set()
            for i in infos:
                if i.is_dir():continue
                n=i.filename.replace('\\','/');path=PurePosixPath(n)
                if path.is_absolute() or '..' in path.parts or ':' in n or stat.S_ISLNK(i.external_attr>>16):raise ValueError('压缩包包含不安全路径')
                if n in seen:raise ValueError('压缩包包含重复路径')
                seen.add(n)
                if i.file_size>MAX_UPLOAD:raise ValueError('单个文件超过100MB')
                entries.append((n,z.read(i)))
    else:entries=[(name,raw)]
    paths={n for n,_ in entries};results=[]
    for name,content in entries:
        total+=len(content)
        if total>MAX_EXPANDED:raise ValueError('展开内容超过上限')
        sha=save_blob(content);suffix=Path(name).suffix.lower()
        result={'name':name,'sha256':sha,'bytes':len(content),'sections':[],'warnings':[],'status':'unsupported'}
        try:
            text=''
            if suffix in ('.html','.htm'):
                parser=TextHTML();parser.feed(decode(content));text=''.join(parser.lines)
                missing=[v for v in parser.images if v and (v.startswith(('http:','https:','data:')) or str(PurePosixPath(name).parent/PurePosixPath(v)) not in paths)]
                result['warnings']=[f'有{len(missing)}处图片引用未作为本地附件导入；不会自动访问外链'] if missing else []
            elif suffix in ('.txt','.md','.csv'):
                text=decode(content)
            elif suffix in ('.png','.jpg','.jpeg','.webp','.gif'):
                from PIL import Image
                with Image.open(io.BytesIO(content)) as im:
                    if im.width*im.height>40_000_000:raise ValueError('图片尺寸过大')
                    im.verify()
                with Image.open(io.BytesIO(content)) as im:result.update(mime_type=Image.MIME[im.format],width=im.width,height=im.height)
                result['status']='image'
            elif suffix=='.docx':
                import xml.etree.ElementTree as ET
                with zipfile.ZipFile(io.BytesIO(content)) as z:
                    info=z.getinfo('word/document.xml')
                    if info.file_size>20*1024*1024:raise ValueError('Word正文过大')
                    doc=ET.fromstring(z.read(info));ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
                    text='\n'.join(''.join(p.itertext()) for p in doc.findall('.//w:p',ns))
                    result['warnings']=['Word内嵌图片请另行上传或随ZIP提供；此文件只提取正文']
            else:result['warnings']=['此格式已保留原件，尚不能提取；请使用HTML、UTF-8文本、Word或图片']
            if text:
                lines=[s.strip() for s in text.splitlines() if s.strip()]
                chunks=[];chunk=''
                for line in lines:
                    while len(line)>6000:
                        if chunk:chunks.append(chunk);chunk=''
                        chunks.append(line[:6000]);line=line[6000:]
                    if len(chunk)+len(line)>6000:chunks.append(chunk);chunk=''
                    chunk+=('\n' if chunk else '')+line
                if chunk:chunks.append(chunk)
                result['sections']=[{'index':i,'text':s,'title':s.splitlines()[0][:100]} for i,s in enumerate(chunks)]
                result['status']='extracted'
            elif suffix in ('.html','.htm','.txt','.md','.csv','.docx'):result.update(status='empty',warnings=['未提取到正文'])
        except Exception as exc:
            result.update(status='failed',error=str(exc)[:300])
        results.append(result)
    return results


def process_file(sessions,job_id):
    with sessions() as db:
        job=db.get(Job,job_id);r=db.get(Record,job.owner);payload=deepcopy(r.payload)
        file_id=r.id
    raw=(blobs()/payload['sha256']).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=payload['sha256']:raise ValueError('原件哈希不一致')
    outcome=extract(raw,payload['name'])
    with sessions() as db:
        r=db.scalar(select(Record).where(Record.id==file_id).with_for_update())
        job=db.scalar(select(Job).where(Job.id==job_id).with_for_update())
        if r.payload['job_id']!=job_id or job.status!='running':return
        r.payload={**payload,'results':outcome,'status':'ready'};r.revision+=1
        job.status='completed';job.result={'files':len(outcome),'failed':sum(x['status'] in ('failed','unsupported','empty') for x in outcome)}
        db.commit()


class Batch(BaseModel):
    model_config=ConfigDict(extra='forbid')
    catalog_id: str
    name: str = Field(min_length=1,max_length=200)
    request_id: str = Field(min_length=8,max_length=100)


class Mapping(BaseModel):
    model_config=ConfigDict(extra='forbid')
    file_id: str
    entry: int = Field(ge=0)
    section: int | None = Field(None,ge=0)
    disposition: Literal['fact','knowledge','method','material','ignore']
    entity_id: str | None = None
    name: str = Field('',max_length=200)
    replace_fact_id: str | None = None


class Build(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision: int
    catalog_revision: int
    mappings: list[Mapping] = Field(min_length=1,max_length=3000)
    note: str = Field(min_length=1,max_length=4000)
    request_id: str = Field(min_length=8,max_length=100)


class MappingDraft(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision: int
    mappings: list[Mapping] = Field(default_factory=list,max_length=3000)
    note: str = Field('',max_length=4000)
    request_id: str = Field(min_length=8,max_length=100)


def install(app,user,db_session,staff,record,cas,receipt,finish):
    @app.get('/api/console/imports')
    def listing(catalog_id: str,actor=Depends(user),db=Depends(db_session)):
        staff(actor);record(db,catalog_id,'catalog')
        return [public(r) for r in db.scalars(select(Record).where(Record.kind=='source_batch',Record.owner==catalog_id).order_by(Record.created_at.desc()))]

    @app.post('/api/console/imports')
    def start(body: Batch,actor=Depends(user),db=Depends(db_session)):
        staff(actor);record(db,body.catalog_id,'catalog');request={'op':'import',**body.model_dump()}
        rid,prior=receipt(db,actor,body.request_id,request)
        if prior is not None:return prior
        r=put(db,'source_batch',{'name':body.name,'status':'uploading','author':actor.id},owner=body.catalog_id)
        return finish(db,actor,rid,request,public(r))

    @app.get('/api/console/imports/{id}')
    def detail(id: str,actor=Depends(user),db=Depends(db_session)):
        staff(actor);r=record(db,id,'source_batch');files=[]
        for f in db.scalars(select(Record).where(Record.kind=='source_file',Record.owner==id)):
            j=db.get(Job,f.payload['job_id']);files.append({**public(f),'job_status':j.status,'error':j.error})
        return {**public(r),'files':files}

    @app.put('/api/console/imports/{id}/mapping')
    def save_mapping(id: str,body: MappingDraft,actor=Depends(user),db=Depends(db_session)):
        staff(actor);request={'op':'mapping_draft','id':id,**body.model_dump()};rid,prior=receipt(db,actor,body.request_id,request)
        if prior is not None:return prior
        r=record(db,id,'source_batch')
        if r.revision!=body.revision or r.payload['status']!='uploading':raise HTTPException(409,'批次已变化，请刷新')
        cas(db,r,{**r.payload,'draft_mappings':[m.model_dump() for m in body.mappings],'draft_note':body.note})
        return finish(db,actor,rid,request,public(r))

    @app.post('/api/console/imports/{id}/files')
    async def upload(id: str,request: Request,filename: str,actor=Depends(user),db=Depends(db_session)):
        staff(actor);batch=record(db,id,'source_batch')
        if batch.payload['status']!='uploading':raise HTTPException(409,'导入批次已生成候选，请新建批次')
        if not filename or len(filename)>200 or '/' in filename or '\\' in filename or ':' in filename:raise HTTPException(422,'文件名无效')
        raw=bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw)>MAX_UPLOAD:raise HTTPException(413,'每个文件最多100MB')
        if not raw:raise HTTPException(422,'空文件')
        sha=save_blob(raw);file_id=hashlib.sha256((id+':'+filename+':'+sha).encode()).hexdigest()
        existing=db.get(Record,file_id)
        if existing:return public(existing)
        # Batch CAS serializes duplicate uploads and rejects concurrent finalization.
        cas(db,batch,{**batch.payload,'last_upload':sha})
        job=Job(kind='source_import',owner=file_id,dedup_key='source:'+file_id,payload={});db.add(job);db.flush()
        r=put(db,'source_file',{'name':filename,'sha256':sha,'bytes':len(raw),'status':'queued','job_id':job.id},owner=id,id=file_id)
        db.commit();return public(r)

    @app.post('/api/console/imports/{id}/retry/{file_id}')
    def retry(id: str,file_id: str,actor=Depends(user),db=Depends(db_session)):
        staff(actor);batch=record(db,id,'source_batch');r=record(db,file_id,'source_file')
        db.refresh(r,with_for_update=True)
        if r.owner!=id or batch.payload['status']!='uploading':raise HTTPException(409)
        job=db.get(Job,r.payload['job_id'])
        if job.status not in ('failed','interrupted'):raise HTTPException(409,'任务仍在处理中或已完成')
        new_job=Job(kind='source_import',owner=file_id,dedup_key='source:'+file_id+':'+uuid4().hex,payload={})
        db.add(new_job);db.flush()
        r.payload={**r.payload,'job_id':new_job.id,'status':'queued'};r.revision+=1
        db.commit();return {'queued':True}

    @app.get('/api/console/source-files/{id}/download')
    def download(id: str,actor=Depends(user),db=Depends(db_session)):
        staff(actor);r=record(db,id,'source_file');p=blobs()/r.payload['sha256']
        if not p.is_file():raise HTTPException(404)
        return FileResponse(p,media_type='application/octet-stream',filename=r.payload['name'],headers={'X-Content-Type-Options':'nosniff'})

    @app.post('/api/console/imports/{id}/build')
    def build(id: str,body: Build,actor=Depends(user),db=Depends(db_session)):
        staff(actor);request={'op':'build_import','id':id,**body.model_dump()};rid,prior=receipt(db,actor,body.request_id,request)
        if prior is not None:return prior
        batch=record(db,id,'source_batch');cat=record(db,batch.owner,'catalog')
        if batch.revision!=body.revision or cat.revision!=body.catalog_revision or batch.payload['status']!='uploading':raise HTTPException(409,'批次或目录已更新，请重新核对')
        files=list(db.scalars(select(Record).where(Record.kind=='source_file',Record.owner==id)))
        if not files or any(db.get(Job,f.payload['job_id']).status!='completed' for f in files):raise HTTPException(409,'请等待所有文件完成处理，失败的请重试')
        by_id={f.id:f for f in files};expected=set()
        for f in files:
            for i,entry in enumerate(f.payload['results']):
                if entry['sections']:expected.update((f.id,i,s['index']) for s in entry['sections'])
                else:expected.add((f.id,i,None))
        keys=[(m.file_id,m.entry,m.section) for m in body.mappings]
        if len(keys)!=len(set(keys)) or set(keys)!=expected:raise HTTPException(422,'每份文件及正文片段都需选择用途或明确保留不启用，不能遗漏')
        graph=deepcopy(cat.payload);decisions=[];sources=[];mapped=0
        for m in body.mappings:
            f=by_id[m.file_id];entry=f.payload['results'][m.entry];source_id='upload:'+f.id
            pointer=entry['name']+(f'#section-{m.section}' if m.section is not None else '')
            section=entry['sections'][m.section] if m.section is not None else None
            text=section['text'] if section else ''
            evidence=[{'source_id':source_id,'source_kind':'business_document','sha256':entry['sha256'],'pointer':pointer,'quote':text[:1000]}]
            sources.append({'source_id':source_id,'title':entry['name'],'text':text,'pointer':pointer,'sha256':entry['sha256'],'disposition':m.disposition,'warnings':entry['warnings']})
            if m.disposition=='ignore':continue
            if entry['status'] not in ('extracted','image'):raise HTTPException(422,'未解析文件只能保留不启用，请转换格式重新上传')
            entity=next((e for e in graph['entities'] if e['id']==m.entity_id),None)
            key=hashlib.sha256((f.id+':'+pointer).encode()).hexdigest()[:24]
            if m.disposition=='material':
                if entry['status']!='image':raise HTTPException(422,'只有图片文件可以作为素材')
                existing=next((v for v in graph['materials'] if v['sha256']==entry['sha256']),None)
                if existing:
                    material=existing
                    if entity:material['entity_ids']=list(dict.fromkeys(material['entity_ids']+[entity['id']]))
                else:
                    material=CatalogMaterial(id='media-'+key,sha256=entry['sha256'],blob_path='data/blobs/'+entry['sha256'],mime_type=entry['mime_type'],caption=m.name or entry['name'],entity_ids=[entity['id']] if entity else [],evidence=evidence).model_dump(mode='json');graph['materials'].append(material)
                if entity:entity['material_ids']=list(dict.fromkeys(entity['material_ids']+[material['id']]))
            elif m.disposition=='method':
                if not text:raise HTTPException(422,'接待方法需要正文')
                # Kept outside runtime rules; reviewed via the existing skill editor.
                decisions.append({'issue':m.name or '新接待方法待核对','resolution':'原文已保留；请在接待配置中更新技能并评测，不注入产品事实','source_id':source_id,'pointer':pointer})
            else:
                if not text:raise HTTPException(422,'资料内容不能为空')
                if m.disposition=='fact' and not entity:raise HTTPException(422,'产品事实必须选择所属产品或模块')
                fact=CatalogFact(id=m.replace_fact_id or 'fact-'+key,key=m.name or (section['title'] if section else entry['name']),value=text,evidence=evidence).model_dump(mode='json')
                if m.disposition=='knowledge':
                    entity=Entity(id='knowledge-'+key,kind='knowledge',names={'zh':m.name or section['title']},facts=[fact],evidence=evidence,source_version=id).model_dump(mode='json');graph['entities'].append(entity)
                else:
                    if m.replace_fact_id:
                        old=next((v for v in entity['facts'] if v['id']==m.replace_fact_id),None)
                        if not old:raise HTTPException(422,'要替换的事实不属于选择对象')
                        entity['facts']=[fact if v['id']==m.replace_fact_id else v for v in entity['facts']]
                        decisions.append({'issue':'替换事实：'+fact['key'],'resolution':'新旧内容需业务审核；原目录仍保留','entity_id':entity['id'],'before':old,'after':fact})
                    else:entity['facts'].append(fact)
                    entity['status']='imported'
            mapped+=1
        try:graph=Catalog.model_validate(graph).model_dump(mode='json')
        except ValueError as exc:raise HTTPException(422,str(exc))
        newcat=put(db,'catalog',graph,owner=actor.id)
        olddraft=next((d for d in db.scalars(select(Record).where(Record.kind=='draft').order_by(Record.created_at.desc())) if d.payload.get('catalog_id')==cat.id),None)
        config=deepcopy(olddraft.payload) if olddraft else default_configuration(newcat.id)
        config.update(catalog_id=newcat.id,name=batch.payload['name']+' · 待审核')
        draft=put(db,'draft',config,owner=actor.id)
        manifest=put(db,'import_manifest',{'catalog_id':newcat.id,'parent_catalog_id':cat.id,'source_batch_id':id,'decisions':decisions,'files':[{'name':f.payload['name'],'sha256':f.payload['sha256']} for f in files],'note':body.note,'business_approved':False},owner=actor.id)
        for source in sources:put(db,'business_source',source,owner=manifest.id)
        cas(db,batch,{**batch.payload,'status':'candidate','candidate_catalog_id':newcat.id,'draft_id':draft.id,'mapped':mapped,'ignored':sum(m.disposition=='ignore' for m in body.mappings),'mappings':[m.model_dump() for m in body.mappings]})
        return finish(db,actor,rid,request,{'catalog_id':newcat.id,'draft_id':draft.id,'manifest_id':manifest.id,'mapped':mapped,'issues':len(decisions)})
