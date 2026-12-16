from copy import deepcopy

import pytest

from beta.advisor_context import advisor_context, prepare_advisor_context
from beta.catalog import Catalog
from beta.catalog_actions import read_call
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.consultation_candidate import consultation_candidate
from beta.presentation_context import model_tool_result


def projection(monkeypatch, facts, **extra):
    product = dict(id='p', facts=facts, financial_terms=[{'id':'fee','conditions':['single use']}],
                   start_place='A', end_place='B', **extra)
    monkeypatch.setattr('beta.advisor_context.read_call',
                        lambda *a, **kw: {'status':'success','items':[product]})
    return product


def test_rehearsal_receipt_scoped_to_active_release(monkeypatch):
    projection(monkeypatch, [])
    receipt = {'release_id':'v','product_id':'p','kind':'quote'}
    ctx = {'active_release_id':'v','last_single_product_display':receipt}
    assert advisor_context({'digest':'d'}, 'sales', ctx)['products'][0]['relationships']==['previously_shown_only']
    assert not advisor_context({'digest':'d'},'sales',{**ctx,'active_release_id':'old'})['products']
    assert 'trip' not in ctx
    ctx['trip']={'selected_route':{'state':'known','value':'other'}}
    assert advisor_context({'digest':'d'},'sales',ctx)['products'][0]['relationships']==['recorded_selection']


def test_large_product_keeps_scope_conditions_conflicts_and_reload(monkeypatch):
    scope={'key':'scope','id':'s','value':'condition'}
    row={'id':'a','key':'included','value':'yes','qualifying_facts':[deepcopy(scope)]}
    facts=[scope,row,{**row,'id':'b','value':'no'},
           {'key':'culture','id':'c','value':'extra'*5000}]
    product=projection(monkeypatch, facts)
    before=deepcopy(product)
    ctx={'method_entity_ids':['p']}
    result=advisor_context({'digest':'d'},'sales',ctx)['products'][0]
    assert product==before and 'financial_terms' not in result
    assert 'financial_terms' in result['not_loaded']
    assert result['charge_lookup']==dict(ids=['p'],dimensions=['financial_terms'])
    assert [f['value'] for f in result['facts']]==['condition','yes','no']
    assert result['facts'][1]['qualifying_fact_ids']==['s']
    assert 'culture' in result['not_loaded'] and result['end_place']=='B'
    assert result['reload']['arguments']['detail_level']=='complete'
    row['qualifying_facts'][0]['value']='different'
    result=advisor_context({'digest':'d'},'sales',ctx)['products'][0]
    assert result['facts'][1]['qualifying_facts'][0]['value']=='different'


def test_display_identity_uses_latest_owned_display_only(tmp_path):
    from beta.context import latest_display
    from beta.db import Base, factory, put
    engine,sessions=factory('sqlite:///'+str(tmp_path/'display.db'))
    Base.metadata.create_all(engine)
    with sessions() as db:
        for i,(kind,fields,expected) in enumerate([
                ('introduction',{'next_item_index':0},None),
                ('introduction',{'next_item_index':1},'p'),
                ('quote',{'quotation':{'amount':'stale'}},'p'),
                ('recommendation',{'cards':[{'id':'r'}]},'r'),
                ('comparison',{'cards':[{'id':'r'},{'id':'q'}]},None)]):
            put(db,'presentation',{'kind':kind,'product_id':'p','release_id':'v',**fields},owner='s',id=str(i))
            db.commit()
            result=latest_display(db,'s')
            assert result.get('product_id')==expected and 'stale' not in str(result)
            assert not latest_display(db,'other')


def test_timing_focus_keeps_meaning_without_converting_events():
    claim={'state':'known','value':{'meaning':'departure','relation':'window','place':'origin'}}
    context={'trip':{'dates':{'out':claim,'old':{**claim,'state':'superseded'},
                              'suggestion':{**claim,'state':'inferred'}}}}
    view=prepare_advisor_context({'digest':'d'},'sales',context)
    assert view['timing_scope']['events']=={'out':claim,'suggestion':{**claim,'state':'inferred'}}
    assert 'timing_scope' not in context


def test_financial_scope_is_only_a_model_projection():
    quote={'status':'success','financial_terms':[{'amount':'10','conditions':['single use']}]}
    view=model_tool_result('quote',{},quote)
    assert 'fare_scope' in view and 'fare_scope' not in quote
    assert view['financial_terms']==quote['financial_terms']
    assert model_tool_result('quote',{}, {'status':'not_applicable'})=={'status':'not_applicable'}


def test_sales_method_does_not_change_other_modes_or_publish():
    base=default_configuration('catalog')
    candidate=consultation_candidate(base)
    snapshot=compile_catalog_release(candidate,Catalog(),trial=True)
    assert candidate['skills']==base['skills'] and candidate['policy']==base['policy']
    for mode in base['modes']:
        result=read_call(snapshot,'load_skill',{'name':'consultation'},mode=mode)
        assert (result.get('method_id')=='sales_consultation')==(mode=='sales')
    with pytest.raises(ValueError, match='Unreviewed method'):
        compile_catalog_release(candidate,Catalog(),trial=False)
