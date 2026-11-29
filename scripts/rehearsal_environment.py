"""Isolated model setup; never creates, resets or extends the cumulative budget."""
import json
import os
from pathlib import Path
from beta.db import factory

ROOT=Path(__file__).resolve().parents[1]
CREDENTIAL_SOURCE=Path('E:/ai_code/travel_ai_Chatwoot/backend/.env')

def environment():
    # Validate the existing ledger before reading credentials or enabling calls.
    import sqlite3
    path = ROOT/'private/real-acceptance.db'
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True) as db:
        row = db.execute("select payload from records where id='model-budget' and kind='budget'").fetchone()
    if row is None:
        raise ValueError('Missing cumulative budget ledger; environment setup cannot authorize spending')
    budget = json.loads(row[0])
    if not budget.get('approved') or not budget.get('authorizations'):
        raise ValueError('An existing approved cumulative authorization is required')
    if budget['reserved_cny'] >= budget['limit_cny']:
        raise ValueError('Existing cumulative budget is exhausted')
    data={}
    for line in CREDENTIAL_SOURCE.read_text(encoding='utf-8-sig').splitlines():
        if '=' in line and not line.startswith('#'):
            k,v=line.split('=',1);data[k]=v.strip().strip('"').strip("'")
    os.environ['BETA_TEST_MODEL_KEY']=data['DEEPSEEK_API_KEY']
    os.environ['DATABASE_URL']='sqlite:///'+str(ROOT/'private/real-acceptance.db').replace('\\','/')
    os.environ['PAID_MODELS_ENABLED']='true'
    profiles={}
    for name,model,inp,out,cache in [('flash','deepseek-flash',2,8,.04),('pro','deepseek-v4-pro',9,27,.3)]:
        profiles[name]={'model':model,'protocol':'openai','base_url':data['DEEPSEEK_BASE_URL'],
            'key_env':'BETA_TEST_MODEL_KEY','max_request_cny':1,'thinking':'disabled',
            'prices_cny_million':{'input':inp,'output':out,'cached':cache},
            'price_source':'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/ (2026-11-25 peak upper bound)'}
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    _, sessions = factory()
    return sessions
