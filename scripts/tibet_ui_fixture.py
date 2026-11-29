"""Create a model-disabled local UI fixture, isolated from all acceptance ledgers."""
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from beta.db import factory, Base, Record, put
from beta.auth import password_hash
from beta.catalog_release import default_configuration

root=Path(__file__).resolve().parents[1]
engine,sessions=factory('sqlite:///'+str(root/'private/tibet-ui.db').replace('\\','/'))
Base.metadata.create_all(engine)
with sessions() as db:
    if not db.get(Record,'ui-admin'):
        put(db,'user',{'role':'admin','password':password_hash('isolated-ui-test-only')},owner='ui-test',id='ui-admin')
    if not db.get(Record,'ui-tibet-catalog'):
        put(db,'catalog',json.loads((root/'seed/tibet-v2/catalog.json').read_text(encoding='utf8')),id='ui-tibet-catalog',owner='ui-admin')
        put(db,'draft',default_configuration('ui-tibet-catalog'),id='ui-tibet-draft',owner='ui-admin')
    db.commit()
print('Local UI fixture ready; model unconfigured, no channel credentials')
