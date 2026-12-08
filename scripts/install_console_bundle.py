"""Install the supplied Dec-6 business data as a trial, never old 1.0 seeds."""
import hashlib
import json
import os
from pathlib import Path
import sys
from sqlalchemy import select

from beta.db import Record, factory, initialize, put
from beta.catalog import Catalog
from beta.catalog_release import compile_catalog_release, ReceptionConfiguration
from beta.config import digest


def install(bundle_path):
    path=Path(bundle_path);raw=path.read_bytes();data=json.loads(raw)
    assert data['source_label']=='business-html-20261206'
    graph=Catalog.model_validate(data['catalog']).model_dump(mode='json')
    root=Path(os.environ['BETA_BLOB_ROOT']).resolve()
    for m in graph['materials']:
        p=root/m['sha256']
        assert p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==m['sha256'],m['id']
    engine,S=factory();initialize(engine)
    key=digest(data);receipt_id='console-bundle-'+key[:32]
    with S() as db:
        if old:=db.get(Record,receipt_id):return old.payload
        owner=next((r for r in db.scalars(select(Record).where(Record.kind=='user')) if r.payload['role']=='admin' and not r.payload.get('disabled')),None)
        assert owner is not None
        protected={r.id:digest(r.payload) for r in db.scalars(select(Record).where(Record.kind.in_(['user','cost','budget','budget_allocation'])))}
        cat=put(db,'catalog',graph,owner=owner.id)
        config={**data['configuration'],'catalog_id':cat.id}
        ReceptionConfiguration.model_validate(config)
        draft=put(db,'draft',config,owner=owner.id)
        snapshot=compile_catalog_release(config,graph,trial=True)
        assert snapshot['model_spec']['model']=='deepseek-flash'
        release=put(db,'release',snapshot,owner=owner.id)
        manifest=put(db,'import_manifest',{'version':'business-html-20261206','catalog_id':cat.id,'trial_release_id':release.id,
            'sources':data['sources'],'coverage':data['coverage'],'decisions':data['decisions'],'business_approved':False,
            'bundle_sha256':hashlib.sha256(raw).hexdigest()},owner=owner.id)
        for section in data['sections']:put(db,'business_source',section,owner=manifest.id)
        result={'catalog_id':cat.id,'draft_id':draft.id,'release_id':release.id,'manifest_id':manifest.id,
                'routes':sum(e['kind']=='route' for e in graph['entities']),'entities':len(graph['entities']),
                'materials':len(graph['materials']),'trial_only':True,'business_approved':False}
        put(db,'import_receipt',result,owner=owner.id,id=receipt_id)
        assert protected=={r.id:digest(r.payload) for r in db.scalars(select(Record).where(Record.kind.in_(['user','cost','budget','budget_allocation'])))}
        db.commit();return result


if __name__=='__main__':print(json.dumps(install(sys.argv[1])))
