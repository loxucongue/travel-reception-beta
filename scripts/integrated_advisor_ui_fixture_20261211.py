"""Disposable integrated-catalogue UI check: no models, worker or live database."""
import json
import os
from pathlib import Path
from uuid import uuid4
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from beta.api import create_app
from beta.auth import password_hash
from beta.db import Base, factory, put

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'private/advisor-integrated-candidate-20261211'
TARGET = ROOT / 'private' / ('integrated-ui-' + uuid4().hex + '.db')
url = 'sqlite:///' + TARGET.as_posix()
os.environ.update(COOKIE_SECURE='false', PUBLIC_ORIGIN='http://127.0.0.1:8041',
                  PAID_MODELS_ENABLED='false', MODEL_PROFILES='{}',
                  BETA_BLOB_ROOT=str(ROOT / 'data/blobs'))
engine, sessions = factory(url)
Base.metadata.create_all(engine)
with sessions() as db:
    actor = put(db, 'user', {'role': 'admin', 'password': password_hash('local-browser-only')}, owner='integrated-ui')
    catalogue = put(db, 'catalog', json.loads((SOURCE / 'catalog.json').read_text('utf-8')),
                    id='integrated-ui-catalogue', owner=actor.id)
    configuration = json.loads((SOURCE / 'configuration.json').read_text('utf-8'))
    configuration.update(catalog_id=catalogue.id, provider='unconfigured', name='集成后台隔离验收（禁用模型）')
    draft = put(db, 'draft', configuration, id='integrated-ui-draft', owner=actor.id)
    db.commit()
    (SOURCE / 'ui-fixture.json').write_text(json.dumps({
        'database': str(TARGET), 'catalogue_id': catalogue.id, 'draft_id': draft.id,
        'source_digest': json.loads((SOURCE / 'manifest.json').read_text('utf-8'))['digest'],
        'scope': 'Independent copied catalogue/draft; provider unconfigured, no worker or default release. Shared source assets read only. Not response-quality acceptance.',
    }, ensure_ascii=False, indent=2), encoding='utf-8')

app = FastAPI()
core = create_app(url)
core.mount('/', StaticFiles(directory=ROOT / 'frontend/dist', html=True))
app.mount('/__reception_beta', core)
