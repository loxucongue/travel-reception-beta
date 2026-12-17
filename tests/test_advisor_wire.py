"""Advisor input projection must preserve service facts, decisions and execution scope."""
from copy import deepcopy
import json

import pytest

from beta.advisor_wire import source_key, source_view, earlier_directories, TurnEvidence
from beta.catalog_execution import CatalogExecutor
from beta.db import Record
from beta.scoped_rules import rule_selector, resolve_rules
from test_advisor_execution_receipts import env


def test_opaque_file_reference_preserves_facts_and_does_not_share_a_file_language():
    ref=dict(source_kind='business_document',source_id='中文_简体素材.png',
             pointer='p4',sha256='5'*64,schema_version=1)
    raw={'name':'巴士','facts':[{'id':'x','scope':{'modes':['sales']},'value':'需確認',
                                   'evidence':[ref,{**ref,'pointer':'p5'}]}],
         'other':{'evidence':[{**ref,'condition':'仅一月'}]},'guest_words':'简体中文'}
    frozen=deepcopy(raw)
    result=source_view(raw)
    assert frozen==raw and result['guest_words']==raw['guest_words']
    assert result['other']==raw['other']
    fact=result['facts'][0]
    assert (fact['id'],fact['value'],fact['scope'])==('x','需確認',{'modes':['sales']})
    assert fact['evidence'][0]=={'audit_ref':source_key(ref),'source_kind':'business_document'}
    assert fact['evidence'][0]!=fact['evidence'][1]
    assert ref['source_id'] not in str(fact)


def test_public_directory_has_titles_and_weak_matches_without_eliminating_candidates():
    tracker=TurnEvidence()
    entries=[dict(entity=dict(kind='knowledge',id=i,names={'zh':n}),matched_query_words=['市内','住宿'],
                  planning_conditions={'service':[],'service_scope':['按期另核']})
             for i,n in enumerate(('住宿和预订','交通衔接'))]
    view=tracker.project('search_catalog',dict(status='success',matches=entries),{})
    a,b=view['matches']
    assert a['literal_title_terms']==['住宿'] and b['literal_title_terms']==[]
    assert b['planning_conditions']=={'service_scope':['按期另核']}
    assert set(entries[1]['planning_conditions'])=={'service_scope','service'}
    assert 'literal_title_terms' not in entries[1] and tracker.progress()['lookups']==1


def page():
    return dict(status='success',coverage={'has_more_ranked_candidates':True},
                query_scope={'hard_constraints':{'region':'selected'}},
                route_index={'entries':[{'position':2,'id':'line','names':{'en':'five'}}]},
                matches=[dict(entity={'id':str(n),'kind':'knowledge','names':{'zh':'问答'},
                                      'summary':'a'*2300},
                              unknown_constraints=['lang'],matched_query_words=['bus'])
                         for n in (1,2)])


def call(tag,tool):
    return dict(id=tag,function={'name':tool})


def result(tag,value):
    return dict(role='tool',tool_call_id=tag,content=json.dumps(value,ensure_ascii=False))


def test_no_reduction_before_first_delivery_or_after_a_failed_lookup():
    turn=[{'role':'assistant','tool_calls':[call('a','search_catalog'),call('b','read_catalog')]},
          result('a',page()),result('b',dict(status='success',items=[{'id':'line'}]))]
    # Within one parallel group the agent has not seen either result yet.
    assert earlier_directories(turn)==turn
    more=turn+[{'role':'assistant','tool_calls':[call('c','read_catalog')]},
               result('c',dict(status='not_applicable',items=[{'id':'a'}]))]
    assert earlier_directories(more)==more
    more[-1]=result('c',dict(status='success',items=[]))
    assert earlier_directories(more)==more


def test_only_superseded_directory_compacted_with_order_scope_and_all_names():
    old=[{'role':'user','content':'Hello'}, {'role':'assistant','tool_calls':[call('a','search_catalog')]},
         result('a',page()), {'role':'assistant','tool_calls':[call('b','read_catalog')]},
         result('b',{'status':'success','items':[{'id':'1','conditions':'only this year'}]}),
         {'role':'assistant','tool_calls':[call('c','quote')]},result('c',{'status':'insufficient_data'}),
         {'role':'assistant','tool_calls':[call('d','search_catalog')]},result('d',page())]
    frozen=deepcopy(old)
    new=earlier_directories(old)
    assert old==frozen and new[:2]==old[:2] and new[3:]==old[3:]
    index=json.loads(new[2]['content'])
    assert index['coverage']==page()['coverage'] and index['query_scope']==page()['query_scope']
    assert [h['id'] for h in index['prior_directory_only']]==['1','line','2']
    assert index['prior_directory_only'][0]['unknown_constraints']==['lang']
    assert 'service evidence' in index['reload']
    assert len(new[2]['content'])<len(old[2]['content'])


def test_declared_actions_not_accepted_as_committed_results():
    t=TurnEvidence()
    t.project('present',{'status':'not_applicable','kind':'quote'},{})
    t.project('present',{'status':'success','kind':'introduction','complete':False},{})
    t.project('read_catalog',{'status':'not_applicable','items':[{'id':'z'}]},{})
    assert not t.progress()
    t.project('quote',{'status':'insufficient_data','quote_kind':'unpriced',
                       'quote_record_id':'q1'},{'product_id':'r'})
    assert t.progress()['no_price_in_last_quote']==['r']
    t.project('quote',{'status':'success','offers':[{}],'quote_record_id':'q2'},{'product_id':'r'})
    t.project('read_catalog',{'status':'success','items':[{'id':'r'}]}, {})
    assert t.progress()['no_price_in_last_quote']==[]
    assert t.progress()['details_read']==['r'] and not TurnEvidence().progress()


def test_write_with_no_catalogue_dependency_keeps_authority_and_source_checks(env, monkeypatch):
    import beta.catalog_execution as actions
    factory,snapshot=env
    def forbidden(*args,**kwargs):
        raise AssertionError('An unrelated field update rebuilt the product directory')
    monkeypatch.setattr(actions,'CatalogService',forbidden)
    with factory() as db:
        s=db.get(Record,'s')
        executor=CatalogExecutor(db,s,snapshot,s.revision)
        args=dict(field='dates',topic='origin_departure',state='known',source_id='u',quote='4月15至20日出发',
                  date_choices={'meaning':'departure','relation':'window',
                                'alternatives':[{'month':4,'day':15},{'month':4,'day':20}]})
        assert executor.execute('update_trip',args,'a')['claim']['value']['meaning']=='departure'
        with pytest.raises(ValueError):
            executor.execute('update_trip',dict(args,source_id='unknown'),'b')


def test_rule_selection_same_scope_and_permission_across_a_directory():
    from test_scoped_rules import rule, entity
    raw=[r.model_dump(mode='json') for r in [
        rule(),rule('mode',value='platform only',scope={'service_modes':['platform']},replaces=['base']),
        rule('private',key='internal',audience='internal')]]
    product=entity().model_dump(mode='json')
    choose=rule_selector(raw)
    for mode,expected in [('platform','mode'),('sales','base')]:
        assert [r['id'] for r in choose(product,mode)]==[expected]
        both=choose(product,mode,include_internal=True)
        assert both==resolve_rules(raw,product,mode,include_internal=True)
        both[0]['value']='modified'
        assert choose(product,mode)[0]['value']!='modified'
        assert len(both)==2
    with pytest.raises(ValueError):
        rule_selector(raw+raw)
