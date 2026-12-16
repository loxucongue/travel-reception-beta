"""Check what reaches the decision. These tests do not grade model responses."""
from copy import deepcopy
import json
from types import SimpleNamespace
import pytest
from pydantic import ValidationError

from beta.advisor_context import advisor_context, conversation_focus, guest_focus, public_service_limits
from beta.catalog import Catalog
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_runtime import system_context, model_input


def row(key, role, content, **kw):
    return SimpleNamespace(id=key, payload=dict(role=role,content=content,**kw))


def claim(origin, quote, state='known'):
    return dict(state=state,evidence=[dict(source_id=origin,quote=quote,source_kind='customer_event')])


@pytest.mark.parametrize('text,field,span',[
    ('朋友','travel_party','朋友'),
    ('朋友还没决定，我想和她商量','decision_participants','和她商量'),
    ('3位 我再參考一下 謝謝','party_size','3位'),
    ('我只想在這裡問，之後有需要再自己加','current_priority','只想在這裡問'),
    ('如果走不太動，需要人攙扶呢？','accessibility','需要人攙扶'),
    ('我們三位，預算還要留出機票','budget','預算還要留出機票'),
])
def test_context_links_only_current_quotes_without_assigning_an_action(text,field,span):
    history=[row('g1','user','Can we compare?'),row('a','assistant','Previous question',asked_for=['dates']),
             row('g2','user',text)]
    focus=conversation_focus(history)
    data={'conversation_focus':focus,'trip':{'travel_party':claim('g1','compare','inferred'),field:claim('g2',span)}}
    cfg=default_configuration('catalog')
    before=deepcopy(data)
    result=guest_focus(data,cfg,'sales')
    choice=result['exchange']
    assert choice['previous_reply_position']==2 and choice['previous_question_topics']==['dates']
    assert choice['claims_from_this_event']==[dict(field=field,state='known')]
    assert choice['read_whole_event']=='g2'
    assert focus['customer_statements_newest_first'][0]['content']==text
    assert 'first_invitation' in result['contact'] and 'action' not in choice and before==data
    prior=dict(data,recorded_contact_invitations=[{'source_revision':2}])
    assert guest_focus(prior,cfg,'sales')['contact']['invitation_on_record']
    assert 'first_invitation' not in guest_focus(prior,cfg,'sales')['contact']
    assert 'blocked' in guest_focus(data,cfg,'platform')['contact']
    for f in [conversation_focus(history,timed=True),conversation_focus(history,max_chars=1)]:
        assert 'exchange' not in guest_focus(dict(data,conversation_focus=f),cfg,'sales')


@pytest.mark.parametrize('requested,guest,timer',[(False,False,True),(True,True,True)])
def test_core_skill_event_selection_cannot_suppress_an_explicit_current_read(requested,guest,timer):
    cfg=default_configuration('catalog')
    cfg['skills']['review']={'summary':'Scheduled detail','instructions':'review body',
                             'auto_events':['scheduled_review']}
    cfg['modes']['sales']['core_skills'].append('review')
    snap=compile_catalog_release(cfg,Catalog(),trial=True)
    for timed,expected in [(True,timer),(False,guest)]:
        ctx=dict(conversation_focus=conversation_focus([],timed=timed),
                 retrieved_evidence=dict(release_digest=snap['digest'],sources=[
                     dict(tool='load_skill',arguments=dict(name='review'),result=dict(status='success'),
                          requested_now=requested)]))
        methods,_=system_context(snap,'sales',ctx)
        assert sum(m['instructions']=='review body' for m in methods)==int(expected)
        ctx['advisor_collaboration']={'control':'operator'}
        assert any(m['name']=='review' for m in system_context(snap,'sales',ctx)[0])==requested
    cfg['skills']['review']['auto_events']=['unrecognised']
    with pytest.raises(ValidationError):
        compile_catalog_release(cfg,Catalog(),trial=True)


def test_shortcuts_do_not_separate_a_service_condition_from_its_dependencies():
    test={'id':'A','kind':'route','facts':[
        {'key':'service_scope','id':'a','value':'entire restriction'},
        {'key':'service_scope','id':'b','value':'only in May','qualifying_fact_ids':['c']}]}
    projected,=public_service_limits([test])
    assert 'conditions' not in projected and projected['fact_ids']==['a','b']
    for key,value in [('valid_until','2027-05-01'),('qualifying_facts',[{'id':'c'}]),('value','x'*421)]:
        item=deepcopy(test)
        item['facts']=[{**test['facts'][0],key:value}]
        assert 'conditions' not in public_service_limits([item])[0]


@pytest.fixture(scope='module')
def candidate():
    from scripts.tibet_decisions_20261216 import SOURCE, build
    if not SOURCE.is_file():
        pytest.skip('Private catalogue required')
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv('MODEL_PROFILES','{}')
        yield build()


@pytest.mark.parametrize('routes',[['au-cn-p9','au-cn-p11'],['au-cn-p11','au-cn-p9'],
                                   ['au-cn-w8','au-cn-l8','jiangnan-5d']])
def test_comparison_preserves_each_products_own_limits_and_sources(candidate,routes):
    ctx={'trip':{'selected_route':{'state':'known','value':routes[-1]}},'method_entity_ids':routes[:-1],
         'conversation_focus':conversation_focus([row('q','user','What about the other one?')])}
    facts={e['id']:[f for f in e['facts'] if f['key']=='service_scope']
           for e in candidate['catalog']['entities'] if e['id'] in routes}
    methods,data=system_context(candidate,'sales',ctx)
    assert not any(m['name']=='reengagement' for m in methods)
    limits=data['conversation_focus']['product_limits_for_reply']
    assert [r['product_id'] for r in limits]==routes
    assert all(spec['conditions']==[f['value'] for f in facts[spec['product_id']]] for spec in limits)
    assert not data['current_product_evidence']['omitted']
    text,_=model_input(candidate,'sales',ctx)
    for spec in limits:
        assert spec['conditions'][0] in text and spec['fact_ids'][0] in text
    # The full public boundaries alone take ~5,550 characters for the
    # three-route case. Smaller budgets must declare any omitted route.
    tight=advisor_context(candidate,'sales',ctx,max_chars=4300)
    assert {r['id'] for r in tight['products']+tight['omitted']}==set(routes)
    assert all('reload' in r and 'facts' not in r for r in tight['omitted'])
    assert all(any(f['key']=='service_scope' for f in r['facts']) for r in tight['products'])
    short=advisor_context(candidate,'sales',ctx,max_chars=6000)
    assert [item['id'] for item in short['products']]==routes
    for item in short['products']:
        actual,=[f for f in item['facts'] if f['key']=='service_scope']
        # Public reads remove raw supplier quotations while retaining provenance.
        assert actual['evidence']==[{k:v for k,v in e.items() if k!='quote'}
                                    for e in facts[item['id']][0]['evidence']]
        assert item['reload']['arguments']['ids']==[item['id']]
    assert not advisor_context(candidate,'sales',ctx,max_chars=10)['products']


def test_candidate_fact_bindings_leave_prices_and_introductions_untouched(candidate):
    from scripts.tibet_decisions_20261216 import SOURCE, BINDINGS, revise
    from beta.catalog_service import CatalogService
    original=json.loads(SOURCE.read_text('utf8'))
    assert original['model_spec']==candidate['model_spec']
    for key in ['introductions','materials','prices','financial_terms']:
        assert original['catalog'][key]==candidate['catalog'][key]
    service=CatalogService(candidate['catalog'],mode='sales')
    for product,targets in BINDINGS.items():
        facts={f['id']:f for f in service.entities[product]['facts']}
        for fid in targets:
            limit,=[x for x in facts[fid]['qualifying_facts'] if x['key']=='service_scope']
            assert limit['scope']['product_ids']==[product] and limit['evidence']
    original['config']['modes']['sales']['proactive_contact']=False
    with pytest.raises(ValueError,match='parent'):
        revise(original)
