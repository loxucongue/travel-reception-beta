from datetime import datetime, timezone
import pytest
from beta.db import Base, factory, put
from scripts.replay_integrity import historical_prefix, seed_history, assert_history_order, assert_wire_prefix


def event(id, time, text, direction='incoming', attribution='customer', private=False):
    return dict(source_event=id,timestamp=time,text=text,direction=direction,attribution=attribution,private=private)


def test_source_order_and_activity_filter_are_not_semantic_text_filters():
    first=event(2,'2026-11-01T01:00:00Z','添加 ai 是什么意思？')
    second=event(3,'2026-11-01T09:00:01+08:00','客服说明','outgoing','manual')
    activity=event(4,'2026-11-01T01:00:02Z','添加 ai','activity','system')
    private=event(5,'2026-11-01T01:00:03Z','secret','outgoing','manual',True)
    current=event(6,'2026-11-01T01:00:04Z','latest')
    rows, skipped=historical_prefix({'timeline':[second,current,activity,first,private]},current['timestamp'],current['text'])
    assert [r['source_event'] for r in rows]==[2,3]
    assert rows[0]['content']=='添加 ai 是什么意思？'
    assert rows[1]['actor']=='advisor'
    assert [e['reason'] for e in skipped]==['non_dialogue_event','private']


def test_grouped_current_customer_messages_are_not_duplicated_in_prefix():
    old=event(1,'2026-11-01T01:00:00Z','Which month?','outgoing','ai')
    part1=event(2,'2026-11-01T01:00:01Z','June')
    part2=event(3,'2026-11-01T01:00:02Z','Two people')
    case={'timeline':[old,part1,part2]}
    rows,_=historical_prefix(case,part2['timestamp'],'June\nTwo people')
    assert [r['source_event'] for r in rows]==[1]
    with pytest.raises(ValueError,match='differs'):
        historical_prefix(case,part2['timestamp'],'July\nTwo people')


def test_equal_audit_times_keep_source_order_and_gate_rejects_wrong_order(tmp_path):
    engine, sessions=factory('sqlite:///'+str(tmp_path/'test.db'));Base.metadata.create_all(engine)
    with sessions() as db:
        rows=seed_history(db,'s',[{'role':'user','content':str(i)} for i in range(5)])
        for row in rows:row.created_at=datetime(2026,11,1,tzinfo=timezone.utc)
        db.flush()
        assert_history_order(db,'s',[r.id for r in rows])
        with pytest.raises(ValueError):assert_history_order(db,'s',[r.id for r in reversed(rows)])


def test_wire_gate_checks_order_words_and_roles_before_provider_send():
    expected=[{'role':'user','content':'old'},{'role':'assistant','content':'answer'},{'role':'user','content':'new'}]
    body={'messages':[{'role':'system','content':'policy'},*expected]}
    assert_wire_prefix(body,expected)
    with pytest.raises(ValueError):assert_wire_prefix(body,list(reversed(expected)))


def test_bad_actual_wire_stops_before_reservation_or_http(monkeypatch):
    import asyncio
    import json
    from beta.providers import Provider
    monkeypatch.setenv('PAID_MODELS_ENABLED','true')
    monkeypatch.setenv('REPLAY_FAKE_KEY','test-only')
    monkeypatch.setenv('MODEL_PROFILES',json.dumps({'test':{'model':'deepseek-flash',
        'protocol':'openai','key_env':'REPLAY_FAKE_KEY','base_url':'https://example.invalid'}}))
    def forbidden(*args,**kwargs):raise AssertionError('Must not reserve or connect')
    monkeypatch.setattr('beta.budget.reserve',forbidden)
    monkeypatch.setattr('beta.providers.httpx.AsyncClient',forbidden)
    provider=Provider('test',request_observer=lambda body:assert_wire_prefix(body,[{'role':'user','content':'latest'}]))
    async def run():
        async for _ in provider.stream('policy',[{'role':'user','content':'wrong'}],[],20,2):pass
    with pytest.raises(ValueError,match='Actual model dialogue'):
        asyncio.run(run())
