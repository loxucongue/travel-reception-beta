import asyncio
import copy
import json

import pytest
from fastapi.testclient import TestClient

from beta.api import create_app
from beta.auth import password_hash
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.domain import TripNeeds
from beta.db import Base, Job, Record, factory, put
from beta.catalog_runtime import reception
from beta.catalog_execution import CatalogExecutor


@pytest.fixture
def env(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "test.db")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("PUBLIC_ORIGIN", "http://testserver")
    monkeypatch.delenv("PAID_MODELS_ENABLED", raising=False)
    engine, sessions = factory(url)
    Base.metadata.create_all(engine)
    with sessions() as db:
        for role in ("admin", "reviewer", "annotator"):
            put(db, "user", {"role": role, "password": password_hash("long-test-password")}, owner=role)
        db.commit()
    return url, sessions


def client(env, role="admin"):
    c = TestClient(create_app(env[0]), headers={"origin": "http://testserver"})
    assert c.post("/api/login", json={"username": role, "password": "long-test-password"}).status_code == 200
    return c


def create_session(c):
    draft = c.post("/api/drafts").json()
    r = c.post(f"/api/drafts/{draft['id']}/compile").json()
    s = c.post("/api/sessions", json={"release_id": r["id"], "mode": "sales"}).json()
    return draft, r, s


def test_all_business_endpoints_require_login(env):
    c = TestClient(create_app(env[0]))
    for route in ("/api/me", "/api/records/knowledge", "/api/sessions/no/events", "/api/jobs/no"):
        assert c.get(route).status_code == 401


def test_csrf_and_role_boundaries(env):
    c = client(env, "annotator")
    assert c.post("/api/drafts").status_code == 403
    assert c.post("/api/logout", headers={"origin": "https://evil.invalid"}).status_code == 403
    assert c.get("/api/records/user").status_code == 404


def test_compile_snapshot_and_publish_gate(env):
    c = client(env)
    d, r, s = create_session(c)
    changed = copy.deepcopy(d["data"])
    changed["identity"] = "different identity"
    assert c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": changed}).status_code == 200
    assert c.put(f"/api/drafts/{d['id']}", json={"revision": d["revision"], "data": changed}).status_code == 409
    assert c.get("/api/records/release").json()[0]["data"]["config"]["identity"] != changed["identity"]
    assert c.post(f"/api/releases/{r['id']}/publish").status_code == 409


def test_duplicate_message_and_new_turn_cancellation(env):
    c = client(env)
    _, _, s = create_session(c)
    url = f"/api/sessions/{s['id']}/messages"
    a = c.post(url, json={"content": "我们两位", "request_id": "request_one"}).json()
    b = c.post(url, json={"content": "我们两位", "request_id": "request_one"}).json()
    assert a == b
    c.post(url, json={"content": "改为三位", "request_id": "request_two"})
    assert c.get(f"/api/jobs/{a['job_id']}").json()["status"] == "cancelled"
    assert len(c.get(f"/api/sessions/{s['id']}/events").json()) == 2


def test_cross_user_session_hidden(env):
    admin = client(env)
    _, _, s = create_session(admin)
    other = client(env, "annotator")
    assert other.get(f"/api/sessions/{s['id']}/events").status_code == 403


def test_catalog_approval_source_and_snapshot_copy():
    cfg=default_configuration('catalog')
    entity={'id':'r','kind':'route','names':{'en':'Tibet'},'source_version':'v1',
            'status':'imported','evidence':[{'source_id':'s','source_kind':'business_document'}]}
    with pytest.raises(ValueError,match='Unreviewed'):
        compile_catalog_release(cfg,{'entities':[entity]})
    entity['status']='approved'
    snapshot=compile_catalog_release(cfg,{'entities':[entity]})
    entity['evidence'][0]['source_id']='changed'
    assert snapshot['catalog']['entities'][0]['evidence'][0]['source_id']=='s'
    entity['evidence']=[]
    with pytest.raises(ValueError):
        compile_catalog_release(cfg,{'entities':[entity]})


def test_tools_source_idempotency_and_service_mode_scope(env):
    with env[1]() as db:
        cfg=default_configuration('catalog')
        trip=put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'))
        session=put(db,'session',{'mode':'platform','trip_id':trip.id})
        message=put(db,'message',{'role':'user','content':'We are two people'},owner=session.id)
        t=CatalogExecutor(db,session,compile_catalog_release(cfg,{}),session.revision)
        args={'field':'party_size','value':2,'state':'known','source_id':message.id,'quote':'two people'}
        first=t.execute('update_trip',args,'call1')
        assert first['status']=='success'
        assert t.execute('update_trip',args,'call1')==first
        with pytest.raises(ValueError,match='Idempotency'):
            t.execute('update_trip',{**args,'value':6},'call1')
        with pytest.raises(ValueError,match='excerpt'):
            t.execute('update_trip',{**args,'quote':'six people'},'call2')
        assert t.execute('schedule_followup',{'purpose':'contact_invitation','due_at':'2030-01-01T00:00:00+08:00'},'call3')['reason']=='service_mode_disallows_proactive_contact'
        cfg['tools'].remove('update_trip')
        disabled=CatalogExecutor(db,session,compile_catalog_release(cfg,{}),session.revision)
        assert disabled.execute('update_trip',args,'call4')['reason']=='capability_disabled'


def test_real_provider_disabled_before_request(env):
    from beta.providers import Provider, ModelUnavailable
    with pytest.raises(ModelUnavailable):
        Provider("any")


class FakeProvider:
    def __init__(self, profile):
        self.n = 0

    async def stream(self, system, messages, tools, max_tokens, timeout):
        self.n += 1
        if self.n == 1:
            yield {"type": "tool", "id": "date1", "name": "calculate_dates", "arguments": json.dumps({"start": "2026-11-18", "end": "2026-12-24"})}
        else:
            assert json.loads(messages[-1]["content"])["days"] == 36
            yield {"type": "text", "text": "这是36天后的日期。"}


def test_full_runtime_tools_and_committed_response(env):
    c = client(env)
    _, _, s = create_session(c)
    j = c.post(f"/api/sessions/{s['id']}/messages", json={"content": "12月24日还来得及吗", "request_id": "test_request"}).json()["job_id"]
    with env[1]() as db:
        db.get(Job, j).status = "running"
        db.commit()
    asyncio.run(reception(env[1], j, FakeProvider))
    result = c.get(f"/api/jobs/{j}").json()
    assert result["status"] == "completed"
    assert result["result"]["rounds"] == 2
    events = c.get(f"/api/sessions/{s['id']}/events").json()
    assistant = next(e for e in events if e["kind"] == "message" and e["data"]["role"] == "assistant")
    annotation = c.post("/api/annotations", json={"session_id": s["id"], "message_id": assistant["id"], "rating": "problem", "reason": "应该说明实际可用团期", "expected": "先查团期", "scope": []})
    assert annotation.status_code == 200
    assert annotation.json()["data"]["snapshot"]["release"]["data"]["digest"]


def test_unknown_tool_does_not_execute(env):
    with env[1]() as db:
        session=put(db,'session',{'mode':'sales'})
        t=CatalogExecutor(db,session,compile_catalog_release(default_configuration('catalog'),{}),session.revision)
        assert t.execute('send_message_to_customer',{},'x')['reason']=='capability_disabled'
        assert db.get(Record,'x') is None


def test_disabled_capability_removes_dependent_skill():
    cfg=default_configuration('catalog')
    cfg['tools'].remove('revise_plan')
    snapshot=compile_catalog_release(cfg,{})
    assert 'planning' not in snapshot['config']['skills']
    assert 'planning' in cfg['skills']


def test_removed_knowledge_endpoints_are_not_available(env):
    c=client(env)
    assert c.post('/api/knowledge',json={}).status_code==404
    assert c.post('/api/knowledge/old/approve').status_code==404
    assert c.get('/api/records/knowledge').status_code==404


def test_unknown_product_rule_cannot_enter_release():
    cfg=default_configuration('catalog')
    rule={'id':'r','key':'consultation','kind':'method','value':'example',
        'scope':{'product_ids':['absent']},'evidence':[{'source_id':'s','source_kind':'business_document'}]}
    with pytest.raises(ValueError,match='unknown product'):
        compile_catalog_release(cfg,{'rules':[rule]})


def test_invalid_policy_timezone_cannot_compile():
    cfg=default_configuration('catalog')
    cfg['policy']['timezone']='Not/A-Timezone'
    with pytest.raises(ValueError,match='Unknown policy timezone'):
        compile_catalog_release(cfg,{})
    cfg['policy']['timezone']='Asia/Shanghai'
    assert compile_catalog_release(cfg,{})['config']['policy']['timezone']=='Asia/Shanghai'
