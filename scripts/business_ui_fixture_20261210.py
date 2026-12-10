"""Isolated browser acceptance using current source data; all paid calls disabled."""
import json
import os
from pathlib import Path
from uuid import uuid4
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from beta.api import create_app
from beta.auth import password_hash
from beta.db import Base,factory,put

ROOT=Path(__file__).resolve().parents[1]
folder=ROOT/'private/business-quality-20261210'
url='sqlite:///'+(folder/('ui-'+uuid4().hex+'.db')).as_posix()
os.environ['COOKIE_SECURE']='false';os.environ['PUBLIC_ORIGIN']='http://127.0.0.1:8029'
os.environ['PAID_MODELS_ENABLED']='false';os.environ['MODEL_PROFILES']='{}'
engine,sessions=factory(url);Base.metadata.create_all(engine)
with sessions() as db:
    actor=put(db,'user',{'role':'admin','password':password_hash('local-browser-only')},owner='business-browser')
    catalog=put(db,'catalog',json.loads((folder/'publishable-v4/catalog.json').read_text('utf8')),owner=actor.id)
    config=json.loads((folder/'publishable-v4/configuration.json').read_text('utf8'))
    config['catalog_id']=catalog.id;config['provider']='unconfigured'
    draft=put(db,'draft',config,owner=actor.id);db.commit()
    (folder/'ui-fixture.json').write_text(json.dumps({'url':url,'catalog':catalog.id,'draft':draft.id}),encoding='utf8')
app=FastAPI();core=create_app(url)
core.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True))
app.mount('/__reception_beta',core)
