import pytest

from scripts.observe_scheduler import observation_store


@pytest.mark.parametrize('url',[
    'postgresql+psycopg://user:secret@47.82.3.154/beta_observation',
    'postgresql+psycopg://user:secret@localhost/reception_beta',
    'postgresql+psycopg://user:secret@localhost/beta_observation?options=-csearch_path=public',
    'postgresql://user:secret@localhost/beta_observation',
])
def test_rejects_nonisolated_target_before_connecting(tmp_path,monkeypatch,url):
    def no_connect(*args):raise AssertionError('Must reject before opening a connection')
    monkeypatch.setattr('scripts.observe_scheduler.factory',no_connect)
    with pytest.raises(ValueError,match='local postgresql'):
        observation_store(tmp_path,url)


def test_each_postgres_observation_gets_private_schema(tmp_path,monkeypatch):
    from sqlalchemy.engine import make_url
    seen=[];schemas=[]
    class Connection:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def execute(self,statement):schemas.append(statement.element)
    class Engine:
        def begin(self):return Connection()
    def connect(url):seen.append(make_url(url));return Engine(),object()
    monkeypatch.setattr('scripts.observe_scheduler.factory',connect)
    url='postgresql+psycopg://test:isolated-password@127.0.0.1:15439/beta_observation'
    a=observation_store(tmp_path,url)[2]
    b=observation_store(tmp_path,url)[2]
    assert a['schema']!=b['schema']
    assert schemas==[a['schema'],b['schema']]
    assert seen[1].query['options']=='-csearch_path='+a['schema']
    assert all(u.password=='isolated-password' for u in seen)
    assert 'isolated-password' not in str(a)
