"""Install a candidate catalogue and draft without publishing or overwriting edits."""
import hashlib
import json
from pathlib import Path
from beta.catalog import Catalog
from beta.catalog_release import default_configuration
from beta.config import digest
from beta.db import Record, put


def install_candidate(db, path, owner='bootstrap'):
    path=Path(path)
    raw=path.read_bytes()
    graph=Catalog.model_validate(json.loads(raw.decode('utf-8-sig'))).model_dump(mode='json')
    # Seed files are migration candidates, never an alternative approval path.
    def reset(node):
        if isinstance(node,dict):
            if node.get('status')=='approved':node['status']='imported'
            for value in node.values():reset(value)
        elif isinstance(node,list):
            for value in node:reset(value)
    reset(graph)
    key=digest(graph)
    catalog_id='catalog-'+key[:40]
    draft_id='draft-'+key[:40]
    receipt_id='seed-'+key[:40]
    receipt=db.get(Record,receipt_id)
    if receipt:
        if receipt.kind!='import_receipt' or not db.get(Record,catalog_id) or not db.get(Record,draft_id):
            raise ValueError('Incomplete seed receipt; inspect records before retrying')
        return {'status':'already_installed','catalog_id':catalog_id,'draft_id':draft_id,'business_approved':False}
    if db.get(Record,catalog_id) or db.get(Record,draft_id):
        raise ValueError('Seed identity collision; no existing document was overwritten')
    put(db,'catalog',graph,owner=owner,id=catalog_id)
    put(db,'draft',default_configuration(catalog_id),owner=owner,id=draft_id)
    put(db,'import_receipt',{'source_name':path.name,'source_sha256':hashlib.sha256(raw).hexdigest(),
        'catalog_digest':key,'catalog_id':catalog_id,'draft_id':draft_id,'business_approved':False},owner=owner,id=receipt_id)
    result={'status':'created','catalog_id':catalog_id,'draft_id':draft_id,'business_approved':False}
    put(db,'audit',{'action':'candidate_bootstrap',**result},owner=owner)
    return result
