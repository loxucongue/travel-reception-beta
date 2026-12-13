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

def test_scheduled_band_projection_uses_evidenced_count_only():
    from copy import deepcopy
    from beta.presentation_context import focus_party_options
    source = {'source_kind':'customer_event','source_id':'abc','quote':'four'}
    options = [{'min_guests':2,'max_guests':3},{'min_guests':4,'max_guests':5},
               {'min_guests':9,'max_guests':14}]
    product = dict(id='one', facts=[dict(key='service', value={'options':options, 'applies_by':'party_size'})])
    claim = dict(value=4, state='known',evidence=[source])
    for update, expected in [
        ({}, [options[1]]), ({'value':14}, [options[2]]), ({'value':15}, []),
        ({'state':'inferred'}, []), ({'value':{'min':3,'max':5}}, []),
        ({'evidence':[]}, []), ({'value':None}, []), ({'value': True}, [])]:
        view=deepcopy(product)
        focus_party_options(view,{**claim,**update})
        value=view['facts'][0]['value']
        assert value['options']==expected
        assert value['projection']['reload']['arguments']=={'ids':['one'],'dimensions':['service']}
    duplicate=deepcopy(product)
    duplicate['facts'][0]['value']['options'].append(options[1])
    focus_party_options(duplicate,claim)
    assert not duplicate['facts'][0]['value']['options']


def test_followup_only_does_not_change_raw_evidence_or_restricted_catalog():
    from copy import deepcopy
    snap=snapshot()
    band={'min_guests':9,'max_guests':14,'vehicle':'sample'}
    data={'trip':{},'conversation_focus':{'progress':{'trigger':'scheduled_review'}},
          'retrieved_evidence':{'release_digest':snap['digest'],'sources':[
              {'tool':'read_catalog','result':{'items':[{'id':'one','facts':[
                  {'key':'service','value':{'applies_by':'party_size','options':[band]}}]}]}}]}}
    before=deepcopy(data)
    assert 'sample' not in str(prepare_advisor_context(snap,'sales',data))
    assert data==before
    data['conversation_focus']['progress']['trigger']='customer'
    assert 'sample' in str(prepare_advisor_context(snap,'sales',data))

def test_prior_search_conditions_cannot_reintroduce_other_bands():
    snap = snapshot()
    fact = {'value':{'applies_by':'party_size','options':[
        {'min_guests':2,'max_guests':3,'vehicle':'smaller'},
        {'min_guests':4,'max_guests':5,'vehicle':'larger'}]}}
    hit = {'entity':{'id':'one'},'planning_conditions':{'service':[fact]}}
    state = {'trip':{},'conversation_focus':{'progress':{'trigger':'scheduled_review'}},
             'retrieved_evidence':{'release_digest':snap['digest'],'sources':[
                 {'tool':'search_catalog','result':{'matches':[hit]}}]}}
    assert 'larger' not in str(prepare_advisor_context(snap,'sales',state))
    state['trip']['party_size'] = dict(value=4, state='known', evidence=[
        {'source_id':'3','source_kind':'customer_event','quote':'four of us'}])
    focused = prepare_advisor_context(snap,'sales',state)
    assert 'larger' in str(focused) and 'smaller' not in str(focused)
    assert len(fact['value']['options'])==2
    card = {'id':'one','details':{'service':{'items':[fact]}}}
    state['retrieved_evidence']['sources'] = [{'tool':'present','result':{'cards':[card]}}]
    focused = prepare_advisor_context(snap,'sales',state)
    assert 'larger' in str(focused) and 'smaller' not in str(focused)
    assert len(fact['value']['options'])==2
