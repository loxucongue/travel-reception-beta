"""Prepare an isolated, model-disabled database for browser acceptance."""
import json,os,secrets,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from beta.db import factory,initialize,Record,put
from beta.auth import password_hash
from beta.catalog_store import import_catalog
from beta.config import seed_config
from sqlalchemy import select

root=Path(__file__).resolve().parents[1];target=root/'private/catalog-ui.db'
engine,sessions=factory('sqlite:///'+str(target).replace('\\','/'));initialize(engine)
access_path=root/'private/catalog-ui-access.json'
access=json.loads(access_path.read_text()) if access_path.exists() else {'username':'catalog-browser-test','password':secrets.token_urlsafe(24)}
with sessions() as db:
    actor=db.scalar(select(Record).where(Record.kind=='user',Record.owner==access['username']))
    if not actor:actor=put(db,'user',{'password':password_hash(access['password']),'role':'admin'},owner=access['username'])
    catalogue=json.loads((root/'seed/catalog-separated.json').read_text(encoding='utf8'))
    materials=json.loads((root/'seed/materials.json').read_text(encoding='utf8'))
    result=import_catalog(db,catalogue,materials,actor.id)
    draft=db.get(Record,'browser-catalog-draft')
    if not draft:
        config=seed_config();config.update(name='全线路浏览器验收 · 模型关闭',destinations=sorted({d for r in catalogue['routes'] for d in r['destinations']}),route_ids=result['route_records'])
        config['tools']=[t for t in config['tools'] if t!='remember_need']
        put(db,'draft',config,id='browser-catalog-draft',owner=actor.id)
    db.commit()
access_path.write_text(json.dumps(access),encoding='utf8')
print(json.dumps({k:v for k,v in result.items() if k!='route_records'}))
