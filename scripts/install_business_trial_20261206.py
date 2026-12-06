"""Install new candidate, source receipts and explicit development trial locally.

No production deployment record, no business-review approval, no ledger changes.
"""
import json,sqlite3,sys,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from beta.db import factory,initialize,Record,put
from beta.config import digest
from beta.bootstrap_catalog import install_candidate
from beta.catalog_release import compile_catalog_release
from scripts.import_business_html_20261206 import OUT,save
from sqlalchemy import select

def install(path):
    path=Path(path).resolve()
    allowed=[(ROOT/'data/beta.db').resolve(),(ROOT/'private/tibet-ui-preview.db').resolve()]
    if path not in allowed:raise ValueError('Only isolated local Beta targets allowed')
    backup=OUT/'backups'/path.name;backup.parent.mkdir(exist_ok=True)
    if not backup.exists():
        with sqlite3.connect(path) as src,sqlite3.connect(backup) as dst:src.backup(dst)
        with sqlite3.connect(backup) as db:assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
    engine,sessions=factory('sqlite:///'+path.as_posix());initialize(engine)
    graph=json.loads((OUT/'catalog.json').read_text(encoding='utf8'))
    cfg=json.loads((OUT/'configuration.json').read_text(encoding='utf8'))
    with sessions() as db:
        owners=list(db.scalars(select(Record).where(Record.kind=='user')))
        actor=next((u for u in owners if u.payload.get('role')=='admin'),None)
        if actor is None:raise ValueError('Existing administrator required; do not replace credentials')
        before={r.id:digest(r.payload) for r in db.scalars(select(Record).where(Record.kind.in_(['user','cost','budget','budget_allocation'])))}
        result=install_candidate(db,OUT/'catalog.json',actor.id)
        cfg['catalog_id']=result['catalog_id']
        draft=db.get(Record,result['draft_id']);draft.payload=cfg
        # The raw imported catalogue stays unapproved. This frozen trial uses
        # explicit development review projections; it cannot pass publish API.
        snapshot=compile_catalog_release(cfg,graph,trial=True)
        rid='business-trial-'+snapshot['digest'][:32]
        if not db.get(Record,rid):put(db,'release',snapshot,owner=actor.id,id=rid)
        receipt_id='business-import-'+snapshot['digest'][:32]
        if not db.get(Record,receipt_id):
            put(db,'import_manifest',{'version':'business-html-20261206','business_approved':False,
                'sources':json.loads((OUT/'extracted.json').read_text(encoding='utf8'))['sources'],
                'coverage':json.loads((OUT/'coverage.json').read_text(encoding='utf8')),
                'decisions':json.loads((OUT/'review-decisions.json').read_text(encoding='utf8')),
                'catalog_id':result['catalog_id'],'trial_release_id':rid},owner=actor.id,id=receipt_id)
            for section in json.loads((OUT/'extracted.json').read_text(encoding='utf8'))['sections']:
                put(db,'business_source',section,owner=receipt_id)
        after={r.id:digest(r.payload) for r in db.scalars(select(Record).where(Record.kind.in_(['user','cost','budget','budget_allocation'])))}
        assert before==after
        db.commit()
        return {**result,'trial_release_id':rid,'database':str(path),'backup':str(backup),
                'ledger_and_accounts_unchanged':True,'published':False}

if __name__=='__main__':
    result=[install(ROOT/'data/beta.db'),install(ROOT/'private/tibet-ui-preview.db')]
    save(OUT/'installation.json',result);print(json.dumps(result))
