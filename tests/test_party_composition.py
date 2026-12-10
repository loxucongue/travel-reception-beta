from copy import deepcopy
import pytest
from pydantic import ValidationError
from beta.db import Record, put
from beta.catalog_actions import UpdateTrip
from beta.catalog_execution import CatalogExecutor
from test_catalog_execution import context, execute
from test_reference_prices import graph


@pytest.fixture
def family(context):
    context[1]['catalog']=graph().model_dump(mode='json')
    context[1]['config']['tools'].append('quote')
    with context[0]() as db:
        put(db,'message',{'role':'user','content':'Two adults and one child.'},owner='session',id='family')
        db.commit()
    return context


def record(ctx, patch, source='family', quote='Two adults and one child.', state='known', call='party'):
    return execute(ctx,'update_trip',{'field':'composition','party_composition':patch,
        'state':state,'source_id':source,'quote':quote},call)


def price(ctx,call='price',**more):
    return execute(ctx,'quote',{'product_id':'r','group_type':'shared',**more},call)


def test_current_quote_uses_recorded_children_even_when_call_omits_them(family):
    record(family,{'adults':2,'children':1})
    result=price(family)
    assert result['effective_query']['party_size']==3
    assert result['effective_query']['children']==1
    assert result['status']=='insufficient_data' and 'child_price' in result['missing']
    assert not result['offers'] and not result['references']
    with family[0]() as db:
        saved=db.get(Record,'price').payload
        assert 'children' not in saved['arguments']
        assert saved['result']['party_context']['evidence']['children'][0]['source_id']=='family'


def test_known_range_is_query_scope_not_a_selected_size_and_reference_stays_available(family):
    with family[0]() as db:
        put(db,'message',{'role':'user','content':'Seven or eight people.'},owner='session',id='bounds-source')
        db.commit()
    execute(family,'update_trip',{'field':'party_size','value':{'min':7,'max':8},
        'state':'known','source_id':'bounds-source','quote':'Seven or eight people.'},'range')
    result=price(family)
    assert result['quote_kind']=='unpriced'
    assert result['effective_query']['party_size'] is None
    assert result['party_context']['party_bounds']=={'min':7,'max':8}
    assert result['party_context']['evidence']['party_bounds'][0]['source_id']=='bounds-source'
    reference=price(family,'reference',query_scope='reference',party_size=2,children=0)
    assert reference['references'] and not reference['party_context'].get('party_bounds')
    execute(family,'update_trip',{'field':'party_size','value':{'min':7,'max':8},
        'state':'inferred','source_id':'bounds-source','quote':'Seven or eight people.'},'inferred-range')
    assert price(family,'unknown')['conditional_references']


@pytest.mark.parametrize('arguments',[{'children':0},{'party_size':2},{'party_size':3,'children':0}])
def test_current_quote_cannot_silently_replace_recorded_counts(family,arguments):
    record(family,{'adults':2,'children':1})
    result=price(family,**arguments)
    assert result['status']=='invalid_arguments'
    assert result['reason']=='quote_counts_not_bound_to_customer'
    assert 'offers' not in result
    assert price(family,'repaired')['effective_query']['children']==1


def test_explicit_reference_is_available_but_does_not_change_customer(family):
    record(family,{'adults':2,'children':1})
    result=price(family,query_scope='reference',party_size=3,children=0)
    assert result['status']=='success' and result['references']
    assert result['party_context']['customer_pricing'] is False
    assert result['party_context']['comparison_to_current_trip']=={
        'state':'unknown','lower_bound':None,'upper_bound':None}
    shown=execute(family,'present',{'kind':'quote','ids':['r'],'quote_source_id':'price'},'shown')
    assert shown['quotation']['party_context']['query_scope']=='reference'
    assert shown['quotation']['party_context']['comparison_to_current_trip']['upper_bound'] is None
    with family[0]() as db:
        assert db.get(Record,'trip').payload['composition']['value']['children']==1


def test_new_age_preserves_counts_and_their_sources(family):
    record(family,{'adults':2,'children':1})
    with family[0]() as db:
        put(db,'message',{'role':'user','content':'The child is three; no extra bed.'},owner='session',id='age')
        db.commit()
    result=record(family,{'child_ages':[3],'room_request':'No extra bed'},'age','The child is three; no extra bed.',call='age-update')
    assert result['claim']['value']=={'adults':2,'children':1,'child_ages':[3.0],'room_request':'No extra bed'}
    assert [e['source_id'] for e in result['claim']['evidence']]==['family','age']
    assert price(family)['effective_query']['children']==1


def test_conflicting_total_requires_sourced_reconciliation(family):
    record(family,{'adults':2,'children':1})
    execute(family,'update_trip',{'field':'party_size','value':4,'state':'known','source_id':'family','quote':'Two adults and one child.'},'wrong-interpretation')
    # Provenance checks cannot understand the quote; arithmetic detects the mismatch.
    assert price(family)['reason']=='recorded_party_counts_conflict'
    execute(family,'update_trip',{'field':'party_size','value':3,'state':'known','source_id':'family','quote':'Two adults and one child.'},'correct-total')
    assert price(family,'after-correction')['effective_query']['party_size']==3


def test_inferred_counts_are_not_promoted_and_unknowns_need_no_questionnaire(family):
    record(family,{'adults':2,'children':1},state='inferred')
    result=price(family)
    assert result['effective_query']['children'] is None and result['effective_query']['party_size'] is None
    assert result['party_context']['unknown_counts']==['party_size','children']
    assert price(family,'unsupported-count',party_size=3)['status']=='invalid_arguments'


def test_quote_ignores_speculative_prepared_result_after_party_update(family):
    record(family,{'adults':2,'children':1})
    with family[0]() as db:
        session=db.get(Record,'session')
        result=CatalogExecutor(db,session,family[1],session.revision).execute('quote',
            {'product_id':'r','group_type':'shared'},'prepared',prepared_read={'status':'success','total':123})
        assert result['status']=='insufficient_data' and 'total' not in result


def test_effective_query_with_date_window_persists_as_json(family):
    record(family,{'adults':2,'children':1})
    window={'start':'2027-03-01','end':'2027-03-31'}
    result=price(family,departure_window=window)
    assert result['effective_query']['departure_window']==window
    with family[0]() as db:
        assert db.get(Record,'price').payload['result']['effective_query']['departure_window']==window


def test_composition_has_one_typed_input_and_invalid_patch_does_not_mutate(family):
    with pytest.raises(ValidationError):
        UpdateTrip.model_validate({'field':'composition','value':'2 adults and 1 child','state':'known','source_id':'family','quote':'Two adults and one child.'})
    record(family,{'adults':2,'children':1})
    with family[0]() as db:before=deepcopy(db.get(Record,'trip').payload)
    with pytest.raises(ValidationError):record(family,{'child_ages':[3,4]},call='bad-age')
    with family[0]() as db:assert db.get(Record,'trip').payload==before
