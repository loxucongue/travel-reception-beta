import pytest
from pydantic import ValidationError

from beta.advisor_context import prepare_advisor_context
from beta.catalog_actions import Present
from beta.catalog_execution import CatalogExecutor
from beta.context import introduction_context
from beta.db import Base, Record, factory, put
from test_advisor_continuity_projection import snapshot


@pytest.fixture
def executor(tmp_path):
    engine, sessions = factory('sqlite:///' + str(tmp_path / 'discussion.db'))
    Base.metadata.create_all(engine)
    with sessions() as db:
        s = put(db, 'session', {'release_id':'r', 'mode':'sales'}, id='s')
        db.commit()
        yield CatalogExecutor(db, s, snapshot(), s.revision)
    engine.dispose()


def discuss(ex, ids, key='a'):
    result = ex.execute('present', dict(kind='consultation', ids=ids, customer_message='An option.'), key)
    ex.db.commit()
    return result


def prepare(ex, version='r'):
    return prepare_advisor_context(ex.snapshot, 'sales', {
        'active_release_id':version, 'conversation_focus':{'progress':{}}, 'trip':{},
        **introduction_context(ex.db, 's')})


def test_reloads_product_variant_without_marking_a_selection(executor):
    ex = executor
    result = discuss(ex, ['one', 'one'])
    assert result['status']=='success' and discuss(ex, ['one', 'one']) == result
    view = prepare(ex)
    ref = view['conversation_focus']['previous_route_discussion']
    assert ref['message_id'] == result['message_id'] and ref['ids'] == ['one']
    assert 'two minimum' in str(view['current_product_evidence'])
    assert 'four minimum' not in str(view) and not view['trip']
    assert 'last_text_discussion' not in view
    assert not introduction_context(ex.db,'another').get('last_text_discussion')
    assert 'previous_route_discussion' not in prepare(ex,'v2')['conversation_focus']
    ex.snapshot['config']['tools'].remove('read_catalog')
    assert 'two minimum' not in str(prepare(ex))


def test_newer_display_and_multi_product_text(executor):
    ex = executor
    discuss(ex, ['one', 'other'])
    assert prepare(ex)['conversation_focus']['previous_route_discussion']['ids']==['one','other']
    put(ex.db,'presentation',{'kind':'recommendation','cards':[{'id':'other'}],
        'release_id':'r'},owner='s')
    ex.db.commit()
    assert 'previous_route_discussion' not in prepare(ex)['conversation_focus']
    discuss(ex, ['one'], 'b')
    assert prepare(ex)['conversation_focus']['previous_route_discussion']['ids']==['one']
    assert 'four minimum' not in str(prepare(ex))


def test_invalid_product_and_disabled_access_do_not_create_a_reply(executor):
    ex = executor
    assert discuss(ex,['missing'])['status']=='not_applicable'
    ex.snapshot['config']['tools'].remove('read_catalog')
    assert discuss(ex,['one'],'b')['status']=='not_applicable'
    assert not ex.db.query(Record).filter_by(kind='message').count()
    assert discuss(ex,[],'c')['status']=='success'
    with pytest.raises(ValidationError):
        Present(kind='contact_invitation',ids=['one'],customer_message='Can I send it?')
