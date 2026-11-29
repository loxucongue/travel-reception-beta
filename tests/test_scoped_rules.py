import json
import pytest
from beta.catalog import Catalog, ScopedRule, CatalogFact
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_actions import read_call
from beta.catalog_runtime import prompt
from beta.catalog_service import CatalogService
from beta.scoped_rules import resolve_rules
from test_catalog_v2 import E, entity


def rule(id='base', **changes):
    value=dict(id=id,key='consultation',value='general advice',kind='method',evidence=[E],status='approved')
    value.update(changes)
    return ScopedRule(**value)


def snapshot(rules, entities=None):
    return compile_catalog_release(default_configuration('catalog'),
        Catalog(entities=entities or [entity()],rules=rules),trial=True)


def test_scoped_exception_chain_is_order_independent_and_mode_specific():
    rules=[rule(),rule('mode',value='platform advice',scope={'service_modes':['platform']},replaces=['base']),
           rule('product',value='specific advice',scope={'service_modes':['platform'],'product_ids':['route']},replaces=['mode'])]
    raw=[r.model_dump(mode='json') for r in rules]
    product=entity().model_dump(mode='json')
    assert [r['id'] for r in resolve_rules(raw,product,'platform')]==['product']
    assert resolve_rules(raw,product,'platform')==resolve_rules(raw[::-1],product,'platform')
    assert [r['id'] for r in resolve_rules(raw,product,'sales')]==['base']
    assert [r['id'] for r in resolve_rules(raw,mode='platform')]==['mode']


def test_draft_exception_does_not_replace_approved_parent():
    rules=[rule(),rule('draft',value='draft',scope={'product_ids':['route']},replaces=['base'],status='imported')]
    result=CatalogService(Catalog(entities=[entity()],rules=rules)).read(['route'])
    assert [r['id'] for r in result['items'][0]['applicable_rules']]==['base']


def test_internal_permission_executes_without_disclosing_internal_value_or_excerpt():
    s=snapshot([rule(key='tool:read_catalog',kind='permission',value=False,audience='internal',scope={'product_ids':['route']})])
    assert read_call(s,'read_catalog',{'ids':['route']},mode='platform')['reason']=='tool_permission_denied'
    visible=CatalogService(s['catalog']).read(['route'])
    assert visible['items'][0]['applicable_rules']==[]
    assert 'private adjacent text' not in json.dumps(visible)


def test_global_method_enters_prompt_without_raw_source_excerpt():
    p=prompt(snapshot([rule()]),'sales')
    assert 'general advice' in p
    assert 'private adjacent text' not in p


def test_mode_scoped_fact_is_visible_only_in_matching_service_mode():
    product=entity(facts=[CatalogFact(id='f',key='contact',value='mode-specific',scope={'service_modes':['sales']},evidence=[E],status='approved',audience='customer')])
    graph=Catalog(entities=[product])
    assert CatalogService(graph,mode='sales').read(['route'])['items'][0]['facts']
    assert not CatalogService(graph,mode='platform').read(['route'])['items'][0]['facts']


@pytest.mark.parametrize('changes',[
    {'key':'tool:quote','kind':'permission','value':'false'},
    {'key':'tool:missing','kind':'permission','value':False},
    {'scope':{'supplier_ids':['unknown']}},
    {'scope':{'destination_ids':['unknown']}},
    {'key':'tool:schedule_followup','kind':'permission','value':False,'scope':{'product_ids':['route']}},
])
def test_unsupported_permissions_and_unknown_scopes_rejected_at_compile(changes):
    with pytest.raises(ValueError): snapshot([rule(**changes)])
