"""Prepare an isolated, model-disabled database for browser acceptance."""
import json,os,secrets,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from beta.db import factory,initialize,Record,put
from beta.auth import password_hash
from beta.bootstrap_catalog import install_candidate
from sqlalchemy import select

root=Path(__file__).resolve().parents[1];target=root/'private/tibet-ui-preview.db'
if not os.environ.get('BETA_CATALOG'):
    raise ValueError('Explicit new BETA_CATALOG required; retired legacy catalogue is not a preview default')
engine,sessions=factory('sqlite:///'+str(target).replace('\\','/'));initialize(engine)
access_path=root/'private/tibet-ui-preview-access.json'
access=json.loads(access_path.read_text()) if access_path.exists() else {'username':'catalog-browser-test','password':secrets.token_urlsafe(24)}
with sessions() as db:
    actor=db.scalar(select(Record).where(Record.kind=='user',Record.owner==access['username']))
    if not actor:actor=put(db,'user',{'password':password_hash(access['password']),'role':'admin'},owner=access['username'])
    result=install_candidate(db,Path(os.environ['BETA_CATALOG']),actor.id)
    db.commit()
access_path.write_text(json.dumps(access),encoding='utf8')
print(json.dumps(result))
