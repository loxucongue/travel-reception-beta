"""Business console: durable reviewed changes over the existing catalogue.

No customer interpretation, model calls or deployment occurs in these handlers.
"""
from copy import deepcopy
import hashlib
import os
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from beta.catalog import Catalog
from beta.readiness import Probe, inspect_catalog
from beta.catalog_release import compile_catalog_release
from beta.config import digest
from beta.db import Record, now, public, put


class SourceIssue(BaseModel):
    model_config = ConfigDict(extra='forbid')
    manifest_id: str
    index: int = Field(ge=0)


class ChangeInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    catalog_id: str
    catalog_revision: int
    collection: Literal['entities', 'materials', 'prices', 'financial_terms', 'introductions', 'rules']
    item_id: str
    after: dict
    operation: Literal['update', 'create'] = 'update'
    review_scope: Literal['changed', 'object'] = 'changed'
    source_issue: SourceIssue | None = None
    note: str = Field(min_length=1, max_length=4000)
    request_id: str = Field(min_length=8, max_length=100)


class ChangeAction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int
    action: Literal['submit', 'reject', 'approve', 'cancel', 'revise', 'rebase']
    note: str = Field(min_length=1, max_length=4000)
    request_id: str = Field(min_length=8, max_length=100)
    after: dict | None = None


class CompileChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int
    draft_id: str
    trial: bool = True
    request_id: str = Field(min_length=8, max_length=100)


class SavedView(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=80)
    page: Literal['产品目录', '共享知识', '素材中心', '变更记录']
    catalog_id: str
    query: str = Field('', max_length=200)
    filter: str = Field('', max_length=150)
    sort: Literal['name', 'name-desc', 'pending'] = 'name'
    request_id: str = Field(min_length=8, max_length=100)


def _object(data, collection, item_id):
    item = next((v for v in data.get(collection, []) if v['id'] == item_id), None)
    if item is None:
        raise HTTPException(404, '资料对象不存在')
    return item


def _candidate(catalog, collection, item_id, proposed, review=None, create=False):
    value = deepcopy(catalog)
    if create and any(v['id']==item_id for v in value.get(collection, [])):
        raise HTTPException(409, '此对象已存在，请刷新')
    old = {} if create else _object(value, collection, item_id)
    if proposed.get('id') != item_id:
        raise HTTPException(422, '不能更改对象编号')
    if not create and collection == 'entities' and proposed.get('kind') != old['kind']:
        raise HTTPException(422, '不能更改资料类型')
    if not create and collection == 'materials' and any(proposed.get(k) != old.get(k) for k in ('sha256', 'blob_path', 'mime_type')):
        raise HTTPException(422, '素材原件及校验信息不可在编辑中替换')
    new = deepcopy(proposed)
    if collection == 'prices' and new.get('calculation') != old.get('calculation') and new.get('calculation'):
        try:
            calc = new['calculation']
            new['amount'] = str(Decimal(str(calc['base_amount'])) + sum(
                (Decimal(str(v['amount'])) for v in calc.get('adjustments', [])), Decimal(0)))
        except (InvalidOperation, KeyError, TypeError, ValueError):
            raise HTTPException(422, '价格计算项必须使用有效金额')
    # A business edit keeps its original evidence and adds the operator's basis.
    # Only typed document/claim nodes are visited, never arbitrary fact values.
    pairs = [(old, new)]
    for key in ('duration_days', 'start_place', 'end_place', 'overnight', 'transport', 'location', 'season', 'usage_permission',
                'eligibility', 'calculation', 'reference_terms'):
        if isinstance(new.get(key), dict):
            pairs.append((old.get(key) or {}, new[key]))
    for key in ('facts', 'conditions', 'prerequisites'):
        old_items = {v['id']: v for v in old.get(key, []) if isinstance(v, dict) and 'id' in v}
        pairs += [(old_items.get(v.get('id'), {}), v) for v in new.get(key, []) if isinstance(v, dict)]
    for before, after in pairs:
        evidence = deepcopy(before.get('evidence', []))
        for e in after.get('evidence', []):
            if e not in evidence:
                evidence.append(e)
        if review and before != after and review not in evidence:
            evidence.append(review)
        if evidence:
            after['evidence'] = evidence
    for before, after in reversed(pairs):
        if 'status' in after:
            content = lambda v: {k: x for k, x in v.items() if k != 'status'}
            after['status'] = before.get('status', 'imported') if content(before) == content(after) else 'imported'
    value[collection] = value[collection]+[new] if create else [new if i['id'] == item_id else i for i in value[collection]]
    if collection == 'prices':
        for entity in value['entities']:
            if entity['id'] == new['product_id']:
                entity['offer_ids'] = list(dict.fromkeys(entity.get('offer_ids', []) + [item_id]))
    if collection == 'materials':
        for entity in value['entities']:
            refs = entity.get('material_ids', [])
            if entity['id'] in new.get('entity_ids', []):
                entity['material_ids'] = list(dict.fromkeys(refs + [item_id]))
            elif entity['id'] in old.get('entity_ids', []):
                entity['material_ids'] = [v for v in refs if v != item_id]
    try:
        return Catalog.model_validate(value).model_dump(mode='json')
    except ValueError as exc:
        raise HTTPException(422, str(exc))


def _impact(data, collection, item_id):
    """Exact references only. Does not guess semantic dependencies."""
    touched = {item_id}
    target = _object(data, collection, item_id)
    touched.update(target.get('entity_ids', []))
    if target.get('product_id'):
        touched.add(target['product_id'])
    for _ in range(len(data.get('entities', [])) + 1):
        before = len(touched)
        for e in data.get('entities', []):
            refs = set(e.get('module_ids', []) + e.get('experience_ids', []) + e.get('material_ids', []) + e.get('offer_ids', []))
            if refs & touched:
                touched.add(e['id'])
        if len(touched) == before:
            break
    return [{'id': e['id'], 'name': e['names'].get('zh') or e['names'].get('en') or e['id'], 'kind': e['kind']}
            for e in data.get('entities', []) if e['id'] in touched]


def changed_fields(before, after):
    return [k for k in dict.fromkeys([*before, *after]) if k not in {'status', 'evidence'} and before.get(k) != after.get(k)]


def install(app, user, db_session):
    def staff(actor):
        if actor.payload.get('role') not in {'admin', 'reviewer', 'editor'}:
            raise HTTPException(403, '资料维护与审核需要审核员或管理员权限')

    def record(db, id, kind):
        r = db.get(Record, id)
        if not r or r.kind != kind:
            raise HTTPException(404, '记录不存在')
        return r

    def cas(db, r, payload):
        count = db.execute(update(Record).where(Record.id == r.id, Record.revision == r.revision)
                           .values(payload=payload, revision=r.revision + 1),
                           execution_options={'synchronize_session': False}).rowcount
        if count != 1:
            db.rollback()
            raise HTTPException(409, '记录已被其他人修改，请重新读取并对照差异')
        db.expire(r)
        db.refresh(r)

    def receipt(db, actor, key, payload):
        rid = 'ui-' + hashlib.sha256((actor.id + ':' + key).encode()).hexdigest()[:55]
        r = db.get(Record, rid)
        fingerprint = digest(payload)
        if r:
            if r.payload['fingerprint'] != fingerprint:
                raise HTTPException(409, '相同请求编号不能用于不同操作')
            return rid, r.payload['response']
        return rid, None

    def finish(db, actor, rid, request, response):
        try:
            put(db, 'ui_request', {'fingerprint': digest(request), 'response': response}, owner=actor.id, id=rid)
            db.commit()
        except IntegrityError:
            db.rollback()
            r = db.get(Record, rid)
            if not r or r.payload['fingerprint'] != digest(request):
                raise HTTPException(409, '并发请求发生冲突，请重新读取')
            return r.payload['response']
        return response

    @app.get('/api/console/views')
    def views(actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        return [public(v) for v in db.scalars(select(Record).where(Record.kind == 'console_view', Record.owner == actor.id)
                                             .order_by(Record.created_at.desc()))]

    @app.post('/api/console/views')
    def save_view(body: SavedView, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        if not body.name.strip():
            raise HTTPException(422, '请填写视图名称')
        request = {'op': 'view', **body.model_dump()}
        rid, prior = receipt(db, actor, body.request_id, request)
        if prior is not None:
            return prior
        record(db, body.catalog_id, 'catalog')
        r = put(db, 'console_view', {**body.model_dump(exclude={'request_id'}), 'name': body.name.strip()}, owner=actor.id)
        return finish(db, actor, rid, request, public(r))

    @app.delete('/api/console/views/{id}')
    def delete_view(id: str, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        r = record(db, id, 'console_view')
        if r.owner != actor.id:
            raise HTTPException(404, '视图不存在')
        db.delete(r)
        db.commit()
        return {'deleted': True}

    @app.get('/api/console/catalogs')
    def catalogs(actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        drafts = list(db.scalars(select(Record).where(Record.kind == 'draft').order_by(Record.created_at.desc())))
        return [{'id': r.id, 'revision': r.revision, 'created_at': public(r)['created_at'],
                 'name': next((d.payload.get('name') for d in drafts if d.payload.get('catalog_id') == r.id), '资料目录'),
                 'entities': len(r.payload.get('entities', [])),
                 'routes': sum(e.get('kind') == 'route' for e in r.payload.get('entities', [])),
                 'materials': len(r.payload.get('materials', []))}
                for r in db.scalars(select(Record).where(Record.kind == 'catalog').order_by(Record.created_at.desc()))]

    @app.get('/api/console/catalogs/{id}')
    def catalog(id: str, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        r = record(db, id, 'catalog')
        changes = list(db.scalars(select(Record).where(Record.kind == 'catalog_change', Record.owner == id).order_by(Record.created_at.desc())))
        confirmations = {}
        for c in changes:
            p = c.payload
            if p.get('status') != 'approved':
                continue
            key = p['collection'] + ':' + p['item_id']
            current = next((x for x in r.payload.get(p['collection'], []) if x['id'] == p['item_id']), None)
            if key not in confirmations and current and digest(current) == p.get('applied_digest'):
                confirmations[key] = {'actor': p['reviewer'], 'change_id': c.id, 'at': p['events'][-1]['at'],
                                      'scope': 'object' if p.get('full_confirmation') else p.get('review_scope', 'changed'),
                                      'fields': p.get('fields', [])}
        drafts = [public(d) for d in db.scalars(select(Record).where(Record.kind == 'draft')) if d.payload.get('catalog_id') == id]
        manifests = [public(x) for x in db.scalars(select(Record).where(Record.kind == 'import_manifest')) if x.payload.get('catalog_id') == id]
        issues = []
        for manifest in manifests:
            for index, decision in enumerate(manifest['data'].get('decisions', [])):
                ref = {'manifest_id': manifest['id'], 'index': index}
                linked = [c for c in changes if c.payload.get('source_issue') == ref]
                issues.append({**ref, **decision, 'changes': [{'id': c.id, 'status': c.payload['status'],
                                'item_id': c.payload['item_id']} for c in linked]})
        return {**public(r), 'confirmations': confirmations, 'drafts': drafts, 'manifests': manifests, 'issues': issues}

    @app.get('/api/console/catalogs/{id}/versions')
    def versions(id: str, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        record(db,id,'catalog')
        result=[]
        for r in db.scalars(select(Record).where(Record.kind.in_(['draft','release'])).order_by(Record.created_at.desc())):
            cfg=r.payload if r.kind=='draft' else r.payload.get('config',{})
            if cfg.get('catalog_id')==id:
                version={'id':r.id,'kind':r.kind,'name':cfg.get('name'),'modes':{
                    key:mode.get('name',key) for key,mode in cfg['modes'].items()}}
                if cfg.get('locale_resources'):
                    version['languages']={k:p['name'] for k,p in cfg['locale_resources'].items()}
                    version['markets']={k:{tag:m['name'] for tag,m in v.get('markets',{}).items()}
                                        for k,v in cfg['modes'].items()}
                result.append(version)
        return result

    @app.post('/api/console/catalogs/{id}/readiness/{version}')
    def readiness(id: str, version: str, body: Probe, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        catalog=record(db,id,'catalog')
        v=db.get(Record,version)
        if not v or v.kind not in ('draft','release'):
            raise HTTPException(404)
        cfg=v.payload if v.kind=='draft' else v.payload['config']
        if cfg.get('catalog_id')!=id or body.mode not in cfg['modes']:
            raise HTTPException(422,'当前版本与目录或模式不符')
        try:
            snapshot=compile_catalog_release(cfg,catalog.payload,trial=True) if v.kind=='draft' else v.payload
            inspection=inspect_catalog(snapshot,body,os.environ.get('BETA_BLOB_ROOT','data/blobs'))
            if v.kind=='release':
                indexed={r['id']:r for r in inspection['rows']}
                seen=set()
                # Old assessments remain in the audit trail, not on the live
                # session after a correction, new reply or change of ownership.
                from sqlalchemy.orm import aliased
                session_row, message = aliased(Record), aliased(Record)
                latest = (select(message.id).where(message.owner==session_row.id, message.kind=='message')
                          .order_by(message.created_at.desc(),message.id.desc()).limit(1)
                          .correlate(session_row).scalar_subquery())
                entries = (select(Record).join(session_row,session_row.id==Record.owner)
                           .where(Record.kind=='advisor_review',session_row.kind=='session',
                                  Record.payload['release_id'].as_string()==version,
                                  Record.payload['revision'].as_integer()==session_row.revision,
                                  Record.payload['last_message_id'].as_string()==latest)
                           .order_by(Record.created_at.desc(),Record.id.desc()))
                for entry in db.scalars(entries):
                    value=entry.payload
                    if (value['digest']!=snapshot['digest'] or value['mode']!=body.mode or value['language']!=body.language
                            or value.get('market','')!=body.market
                            or value['route_id'] not in indexed or (entry.owner,value['route_id']) in seen):
                        continue
                    row=indexed[value['route_id']]
                    sessions=row.setdefault('reviews',[])
                    sessions.append({'session_id':entry.owner,'grade':value['quality'],'role':value['role']})
                    seen.add((entry.owner,value['route_id']))
                    # Individual manual reviews never approve a configuration.
                    row['effect']='reviewed_samples'
            return inspection
        except ValueError as exc:
            raise HTTPException(422,'目录校验未通过，请检查模式、产品范围及引用') from exc

    @app.get('/api/console/sources/{manifest_id}')
    def sources(manifest_id: str, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        record(db, manifest_id, 'import_manifest')
        return [public(r) for r in db.scalars(select(Record).where(Record.kind == 'business_source', Record.owner == manifest_id))]

    @app.get('/api/console/changes')
    def changes(catalog_id: str, offset: int = 0, limit: int = 50, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        record(db, catalog_id, 'catalog')
        if offset < 0 or not 1 <= limit <= 200:
            raise HTTPException(422, '分页范围无效')
        return [public(r) for r in db.scalars(select(Record).where(Record.kind == 'catalog_change', Record.owner == catalog_id)
                                            .order_by(Record.created_at.desc()).offset(offset).limit(limit))]

    @app.get('/api/console/changes/{id}')
    def change(id: str, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        r = record(db, id, 'catalog_change')
        cat = record(db, r.owner, 'catalog')
        current = next((v for v in cat.payload[r.payload['collection']] if v['id']==r.payload['item_id']), {})
        after_graph = deepcopy(cat.payload)
        after_graph[r.payload['collection']] = [r.payload['after'] if v['id'] == r.payload['item_id'] else v
                                                 for v in after_graph[r.payload['collection']]]
        if not current: after_graph[r.payload['collection']].append(r.payload['after'])
        impact = {v['id']: v for v in ((_impact(cat.payload, r.payload['collection'], r.payload['item_id']) if current else [])
                  + _impact(after_graph, r.payload['collection'], r.payload['item_id']))}
        expected = r.payload.get('applied_digest') if r.payload['status'] == 'approved' else r.payload['base_digest']
        return {**public(r), 'current': current, 'conflict': digest(current) != expected,
                'impact': list(impact.values())}

    @app.post('/api/console/changes')
    def create(body: ChangeInput, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        if not body.note.strip():
            raise HTTPException(422, '请填写修改或复核依据')
        request = {'op': 'create', **body.model_dump()}
        rid, prior = receipt(db, actor, body.request_id, request)
        if prior is not None:
            return prior
        cat = record(db, body.catalog_id, 'catalog')
        if body.source_issue:
            manifest = record(db, body.source_issue.manifest_id, 'import_manifest')
            if manifest.payload.get('catalog_id') != cat.id or body.source_issue.index >= len(manifest.payload.get('decisions', [])):
                raise HTTPException(422, '导入问题不属于当前目录')
        if cat.revision != body.catalog_revision:
            raise HTTPException(409, '目录已有新修订，请刷新后再提交')
        before = {} if body.operation == 'create' else _object(cat.payload, body.collection, body.item_id)
        graph = _candidate(cat.payload, body.collection, body.item_id, body.after,
                           {'source_id': 'console:' + actor.id, 'source_kind': 'operator_review', 'quote': body.note.strip()}, create=body.operation=='create')
        after = _object(graph, body.collection, body.item_id)
        if body.review_scope == 'changed' and not changed_fields(before, after):
            raise HTTPException(422, '没有内容修改；如需首次确认原资料，请选择完整资料复核')
        p = {'operation': body.operation, 'collection': body.collection, 'item_id': body.item_id, 'before': deepcopy(before), 'after': after,
             'base_digest': digest(before), 'base_catalog_revision': cat.revision, 'note': body.note.strip(),
             'author': actor.id, 'status': 'draft', 'review_scope': body.review_scope, 'fields': changed_fields(before, after),
             'source_issue': body.source_issue.model_dump() if body.source_issue else None,
             'events': [{'action': 'created', 'actor': actor.id, 'at': now().isoformat(), 'note': body.note.strip()}]}
        r = put(db, 'catalog_change', p, owner=cat.id)
        return finish(db, actor, rid, request, public(r))

    @app.post('/api/console/changes/{id}/actions')
    def action(id: str, body: ChangeAction, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        if not body.note.strip():
            raise HTTPException(422, '请填写处理依据')
        request = {'op': 'action', 'id': id, **body.model_dump()}
        rid, prior = receipt(db, actor, body.request_id, request)
        if prior is not None:
            return prior
        r = record(db, id, 'catalog_change')
        if r.revision != body.revision:
            raise HTTPException(409, '变更单已更新，请重新读取')
        p = deepcopy(r.payload)
        if actor.payload['role']=='editor' and (body.action in {'approve','reject'} or p['author']!=actor.id):
            raise HTTPException(403, '编辑员只能提交或修改自己的草稿，审核需要审核员')
        allowed = {'submit': {'draft', 'rejected'}, 'revise': {'draft', 'rejected'},
                   'rebase': {'draft', 'rejected', 'submitted'}, 'cancel': {'draft', 'rejected', 'submitted'},
                   'reject': {'submitted'}, 'approve': {'submitted'}}
        if p['status'] not in allowed[body.action]:
            raise HTTPException(409, '当前状态不能执行此操作')
        cat = record(db, r.owner, 'catalog')
        current = next((v for v in cat.payload[p['collection']] if v['id']==p['item_id']), {})
        if body.action in {'revise', 'rebase'}:
            if body.after is None:
                raise HTTPException(422, '请提交完整的候选内容')
            if body.action == 'revise' and digest(current) != p['base_digest']:
                raise HTTPException(409, '源资料已变更，请对照当前内容后重新建立基线')
            graph = _candidate(cat.payload, p['collection'], p['item_id'], body.after,
                               {'source_id': 'console:' + actor.id, 'source_kind': 'operator_review', 'quote': body.note.strip()}, create=p.get('operation')=='create')
            p['previous'] = p.get('previous', []) + [{'before': p['before'], 'after': p['after'], 'base_digest': p['base_digest']}]
            p.update(after=_object(graph, p['collection'], p['item_id']), status='draft')
            if body.action == 'rebase':
                p.update(before=deepcopy(current), base_digest=digest(current), base_catalog_revision=cat.revision)
            p['fields'] = changed_fields(p['before'], p['after'])
        elif body.action == 'approve':
            if digest(current) != p['base_digest']:
                raise HTTPException(409, '源资料已变化，不能批准过期候选。请查看差异并重新提交')
            value = _candidate(cat.payload, p['collection'], p['item_id'], p['after'], create=p.get('operation')=='create')
            target = _object(value, p['collection'], p['item_id'])
            def approve_status(node):
                # Only schema-owned review fields; arbitrary fact values may also
                # contain a business field named "status" and must remain intact.
                if node.get('status') == 'conflict':
                    raise HTTPException(409, '尚有冲突内容，请修改解决后再审核')
                if 'status' in node and node['status'] != 'retired':
                    node['status'] = 'approved'
            review_nodes = [(current, target)]
            if p['collection'] == 'entities':
                prior_facts = {v['id']: v for v in current.get('facts', [])}
                review_nodes += [(prior_facts.get(v['id'], {}), v) for v in target.get('facts', [])]
            elif p['collection'] == 'prices':
                for key in ('conditions', 'prerequisites'):
                    prior_items = {v['id']: v for v in current.get(key, [])}
                    review_nodes += [(prior_items.get(v['id'], {}), v) for v in target.get(key, [])]
                review_nodes += [(current.get(k) or {}, target[k]) for k in ('eligibility', 'calculation', 'reference_terms') if target.get(k)]
            elif p['collection'] == 'financial_terms' and target.get('calculation'):
                review_nodes.append((current.get('calculation') or {}, target['calculation']))
            if p['collection'] == 'materials':
                claim = target.get('usage_permission', {})
                if claim.get('state') != 'known' or type(claim.get('value')) is not bool:
                    raise HTTPException(409, '请先确认图片是否允许对客展示；不可用时可明确标记为不可展示')
                blob = Path(os.environ.get('BETA_BLOB_ROOT', 'data/blobs')).resolve() / target['sha256']
                if not blob.is_file() or hashlib.sha256(blob.read_bytes()).hexdigest() != target['sha256']:
                    raise HTTPException(409, '素材文件缺失或校验不符，不能批准')
            for before_node, node in review_nodes:
                if p.get('review_scope') == 'object' or changed_fields(before_node, node):
                    # A summary edit must not grant approval to all imported facts.
                    if node is target and p.get('review_scope') != 'object' and current.get('status') != 'approved':
                        continue
                    approve_status(node)
            value = Catalog.model_validate(value).model_dump(mode='json')
            put(db, 'document_history', {'document_id': cat.id, 'revision': cat.revision, 'data': cat.payload}, owner=cat.owner)
            cas(db, cat, value)
            inherited_confirmation = any(
                c.payload.get('status') == 'approved' and c.payload.get('full_confirmation')
                and c.payload.get('collection') == p['collection'] and c.payload.get('item_id') == p['item_id']
                and c.payload.get('applied_digest') == p['base_digest']
                for c in db.scalars(select(Record).where(Record.kind == 'catalog_change', Record.owner == cat.id)))
            p.update(status='approved', reviewer=actor.id, applied_catalog_revision=cat.revision,
                     applied_digest=digest(_object(value, p['collection'], p['item_id'])),
                     full_confirmation=p.get('review_scope') == 'object' or inherited_confirmation)
            put(db, 'audit', {'action': 'console_business_review', 'target': cat.id, 'change_id': r.id,
                            'revision': cat.revision, 'note': body.note.strip()}, owner=actor.id)
        else:
            p['status'] = {'submit': 'submitted', 'reject': 'rejected', 'cancel': 'cancelled'}[body.action]
        p['events'].append({'action': body.action, 'actor': actor.id, 'at': now().isoformat(), 'note': body.note.strip()})
        cas(db, r, p)
        return finish(db, actor, rid, request, public(r))

    @app.post('/api/console/changes/{id}/compile')
    def compile_change(id: str, body: CompileChange, actor=Depends(user), db=Depends(db_session)):
        staff(actor)
        request = {'op': 'compile', 'id': id, **body.model_dump()}
        rid, prior = receipt(db, actor, body.request_id, request)
        if prior is not None:
            return prior
        r = record(db, id, 'catalog_change')
        if r.revision != body.revision or r.payload['status'] != 'approved':
            raise HTTPException(409, '必须使用已审核的当前变更版本')
        draft = record(db, body.draft_id, 'draft')
        if draft.payload['catalog_id'] != r.owner:
            raise HTTPException(422, '配置草稿不属于本资料目录')
        cat = record(db, r.owner, 'catalog')
        if digest(_object(cat.payload, r.payload['collection'], r.payload['item_id'])) != r.payload['applied_digest']:
            raise HTTPException(409, '已审核内容后来发生变化，请重新审核')
        try:
            if actor.payload['role']=='editor': raise HTTPException(403, '编译需要审核员')
            snapshot = compile_catalog_release(draft.payload, cat.payload, trial=body.trial)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        release = put(db, 'release', snapshot, owner=actor.id)
        p = deepcopy(r.payload)
        p['releases'] = p.get('releases', []) + [release.id]
        p['events'].append({'action': 'compiled', 'actor': actor.id, 'at': now().isoformat(), 'note': release.id})
        cas(db, r, p)
        return finish(db, actor, rid, request, {'change': public(r), 'release': public(release)})

    from beta.console_extensions import install as install_extensions
    install_extensions(app, user, db_session, staff, record, cas, receipt, finish)
