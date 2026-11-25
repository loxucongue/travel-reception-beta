from concurrent.futures import ThreadPoolExecutor
import pytest
from beta.db import factory,initialize,put,Record
from beta.budget import reserve,settle

def test_concurrent_reservations_cannot_exceed_cap(tmp_path,monkeypatch):
    monkeypatch.setenv('DATABASE_URL','sqlite:///'+str(tmp_path/'b.db'))
    e,s=factory();initialize(e)
    with s() as db:
        put(db,'budget',{'approved':True,'limit_cny':1,'reserved_cny':0},id='model-budget');db.commit()
    def call(_):
        try:return reserve({'model':'test','max_request_cny':.6})
        except ValueError:return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        ids=list(pool.map(call,range(2)))
    assert sum(bool(i) for i in ids)==1
    ident=next(i for i in ids if i)
    p={'prices_cny_million':{'input':2,'cached':.04,'output':8}}
    usage=[{'prompt_tokens':1000,'prompt_cache_hit_tokens':500,'completion_tokens':100}]
    settle(ident,usage,p);settle(ident,usage,p)
    with s() as db:
        assert db.get(Record,'model-budget').payload['reserved_cny']==pytest.approx(.00182)
        assert db.get(Record,ident).payload['charged_cny']==pytest.approx(.00182)
