"""Atomic, source-checked Beta review import; keeps old releases and all accounts.

Run only after a verified backup, from a pinned checkout. This imports data and
delegated review evidence; it does not certify production policies or model quality.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
from sqlalchemy import select

from beta.catalog import Catalog
from beta.catalog_release import compile_catalog_release
from beta.config import digest
from beta.db import Record, factory, now, put


def install(path):
    data=json.loads(Path(path).read_text('utf8'))
    assert data['source_label']=='business-html-20261206'
    assert data['review_authority']=='user-delegated-beta-review-20261208'
    graph=Catalog.model_validate(data['catalog']).model_dump(mode='json')
    assert not any(x['status'] in ('imported','conflict') for group in ('entities','materials') for x in graph[group])
    blobroot=Path(os.environ['BETA_BLOB_ROOT']).resolve()
    for m in graph['materials']:
        assert hashlib.sha256((blobroot/m['sha256']).read_bytes()).hexdigest()==m['sha256']
    _,sessions=factory()
    key='delegated-review-'+digest(data)[:32]
    with sessions() as db:
        if old:=db.get(Record,key):return old.payload
        base=db.get(Record,data['base_catalog_id'])
        assert base and base.kind=='catalog' and digest(base.payload)==data['base_catalog_digest'], 'Review base changed'
        protected={r.id:digest(r.payload) for r in db.scalars(select(Record).where(Record.kind.in_(['user','budget','cost','budget_allocation'])))}
        catalog=put(db,'catalog',graph,owner=base.owner)
        cfg={**data['configuration'],'catalog_id':catalog.id}
        draft=put(db,'draft',cfg,owner=base.owner)
        snapshot=compile_catalog_release(cfg,graph,trial=True)
        release=put(db,'release',snapshot,owner=base.owner)
        manifest=put(db,'import_manifest',{'version':'delegated-review-20261208','catalog_id':catalog.id,
            'trial_release_id':release.id,'sources':data['sources'],'coverage':data['coverage'],
            'decisions':data['issues'],'business_approved':False,'review_authority':data['review_authority'],
            'source_catalog_id':base.id,'review_ledger_sha256':data['review_ledger_sha256']},owner=base.owner)
        for section in data['sections']:put(db,'business_source',section,owner=manifest.id)
        actor='Codex · 用户委托审核 · 仅Beta演练'
        at=now().isoformat()
        changes={}
        for collection in ('entities','materials','prices','financial_terms','introductions'):
            previous={x['id']:x for x in base.payload[collection]}
            for item in graph[collection]:
                before=previous[item['id']]
                detail=[d['reason'] for d in data['decisions'] if d['id']==item['id']]
                note='；'.join(detail) or '沿用已有来源审核，本轮核对引用与适用范围；仅供Beta演练。'
                fields=[k for k in item if before.get(k)!=item[k]]
                change=put(db,'catalog_change',{'collection':collection,'item_id':item['id'],
                    'before':before,'after':item,'operation':'update','base_digest':digest(before),
                    'applied_digest':digest(item),'fields':fields,'status':'approved',
                    'review_scope':'object','full_confirmation':True,'author':actor,'reviewer':actor,
                    'note':note,'source_issue':None,'base_catalog_revision':base.revision,
                    'applied_catalog_revision':catalog.revision,'events':[{'action':'approve','actor':actor,'at':at,'note':note}],
                    'scope':'User-delegated source review for Beta; not production approval or model acceptance'},owner=catalog.id)
                changes[(collection,item['id'])]=change
        for index,issue in enumerate(data['issues']):
            collection,item_id=issue['object']
            old_change=changes[(collection,item_id)]
            payload={**old_change.payload,'source_issue':{'manifest_id':manifest.id,'index':index},
                     'note':issue['resolution']}
            change=put(db,'catalog_change',payload,owner=catalog.id)
            put(db,'issue_decision',{'catalog_id':catalog.id,'manifest_id':manifest.id,'index':index,
                'action':'resolve','change_id':change.id,'note':issue['resolution'],'actor':actor},owner=catalog.id)
        put(db,'audit',{'action':'delegated_business_review','authority':data['review_authority'],
            'old_catalog_id':base.id,'catalog_id':catalog.id,'trial_release_id':release.id,
            'source_revision':base.revision,'review_ledger_sha256':data['review_ledger_sha256']},owner=actor)
        result={'catalog_id':catalog.id,'draft_id':draft.id,'release_id':release.id,'manifest_id':manifest.id,
            'release_digest':snapshot['digest'],'reviewed_objects':len(changes),'resolved_issues':len(data['issues']),
            'trial_only':True,'production_approved':False,'previous_catalog_retained':base.id}
        put(db,'import_receipt',result,owner=base.owner,id=key)
        assert protected=={r.id:digest(r.payload) for r in db.scalars(select(Record).where(Record.kind.in_(['user','budget','cost','budget_allocation'])))}
        db.commit();return result


if __name__=='__main__':print(json.dumps(install(sys.argv[1]),ensure_ascii=False))
