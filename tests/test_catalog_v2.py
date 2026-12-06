from datetime import date
import json
import pytest
from beta.catalog import Catalog, Entity, CatalogFact, CatalogPrice, ScopedRule, Scope, compile_rules
from beta.catalog_service import CatalogService

E = {'source_id': 'original', 'pointer': 'page/2', 'quote': 'private adjacent text', 'source_kind': 'business_document'}


def entity(id='route', **changes):
    return Entity(id=id, kind='route', names={'zh': '草原', 'en': 'Grassland'}, aliases=['Nalati'],
                  supplier_id='supplier-a', evidence=[E], source_version='2026', status='approved', **changes)


def price(**changes):
    args = dict(id='retail', product_id='route', supplier_id='supplier-a', audience='customer', kind='retail',
                amount='100', currency='CNY', unit='person', valid_from='2026-01-01', valid_until='2026-12-31',
                party_min=1, party_max=6, group_type='shared', evidence=[E], status='approved')
    args.update(changes)
    return CatalogPrice(**args)


def service(**changes):
    return CatalogService(Catalog(entities=[entity()], **changes), date(2026, 11, 28))


def test_internal_prices_and_source_quotes_cannot_leak():
    c = service(prices=[price(id='internal', audience='internal', kind='settlement', amount='77')])
    text = json.dumps(c.read(['route']))
    assert 'private adjacent text' not in text
    assert '77' not in text
    assert not c.quote('route', '2026-12-01', 2, 0, 'shared')['offers']


def test_unknown_constraints_retained_and_preferences_not_required():
    result = service().search('Nalati', [], [], {'english_guide': True}, {'pace': 'slow'})
    assert result['matches'][0]['unknown_constraints'] == ['english_guide']


def test_named_theme_ranks_ahead_of_general_service_caveat():
    generic=entity(id='general')
    generic.facts=[CatalogFact(id='caveat',key='operations',value='Winter access needs confirmation',
                             evidence=[E],status='approved',audience='customer')]
    seasonal=entity(id='seasonal')
    seasonal.names={'en':'Winter landscapes'}
    catalog=CatalogService(Catalog(entities=[generic,seasonal]))
    result=catalog.search('winter', ['route'], [], {}, {}, limit=1)
    assert result['matches'][0]['entity']['id']=='seasonal'
    assert result['coverage']['has_more_ranked_candidates']


def test_search_coverage_distinguishes_exhaustion_from_truncation_and_hidden_data():
    products=[entity(id='a'),entity(id='b'),entity(id='c')]
    hidden=entity(id='pending');hidden.status='imported'
    c=CatalogService(Catalog(entities=[*products,hidden]))
    result=c.search('',[],[],{}, {},limit=2)
    assert result['coverage']['customer_visible_catalogue_counts']=={'route':3}
    assert result['coverage']['eligible_after_explicit_filters']==3
    assert result['coverage']['returned']==2 and result['coverage']['has_more_ranked_candidates']
    all_results=c.search('',[],[],{}, {},limit=12)
    assert not all_results['coverage']['has_more_ranked_candidates']
    absent=c.search('', ['destination'], [], {}, {})
    assert absent['coverage']['eligible_after_explicit_filters']==0
    assert absent['coverage']['customer_visible_catalogue_counts']=={'route':3}


def test_search_coverage_reports_lexical_reduction_without_hiding_unknown_constraints():
    a=entity(id='a');a.aliases=['OnlyA'];b=entity(id='b');b.aliases=[]
    c=CatalogService(Catalog(entities=[a,b]))
    result=c.search('OnlyA',[],[],{'english_guide':True},{})
    assert result['coverage']['eligible_after_explicit_filters']==2
    assert result['coverage']['lexical_matches']==1
    assert result['coverage']['ranked_candidates']==1
    assert result['matches'][0]['unknown_constraints']==['english_guide']


def test_unapproved_fact_not_returned():
    product = entity(facts=[CatalogFact(id='f', key='hotel', value='Secret', evidence=[E])])
    c = CatalogService(Catalog(entities=[product]))
    assert c.read(['route'])['items'][0]['facts'] == []


def test_expired_and_undated_prices_not_executable():
    for p in [price(valid_until='2025-12-31', valid_from='2025-01-01'), price(valid_from=None, valid_until=None)]:
        assert not service(prices=[p]).quote('route', '2026-12-01', 2, 0, 'shared')['offers']


def test_child_unknown_not_adult_multiplication():
    c = service(prices=[price()])
    assert c.quote('route', '2026-12-01', 2, 1, 'shared')['missing'] == ['child_price']
    assert c.quote('route', '2026-12-01', 2, 0, 'shared')['offers'][0]['total'] == '200'


@pytest.mark.parametrize('prices', [[], [price(status='imported')],
    [price(audience='internal', kind='settlement')]])
def test_undecided_date_does_not_hide_missing_approved_customer_price(prices):
    result = service(prices=prices).quote('route', '', 2, 0, 'shared')
    assert result['missing'] == ['applicable_retail_price']
    assert result['unresolved_customer_inputs'] == ['departure_date']
    assert result['offers'] == [] and result['status'] == 'insufficient_data'


def test_undecided_date_with_approved_price_still_requires_applicability_check():
    result = service(prices=[price()]).quote('route', '', 2, 0, 'shared')
    assert result['missing'] == [] and result['requires_confirmation']
    assert result['quote_kind'] == 'conditional_reference'
    assert result['offers'][0]['total'] == '200'
    assert result['offers'][0]['departure'] == '' and result['offers'][0]['reference_only']


def test_compare_unknown_is_visible():
    c = CatalogService(Catalog(entities=[entity('a'), entity('b')]))
    result = c.compare(['a', 'b'], ['hotel'])
    assert all(o['dimensions']['hotel']['state'] == 'unknown' for o in result['options'])


def test_broken_and_cross_supplier_references_rejected():
    with pytest.raises(ValueError): Catalog(entities=[entity(module_ids=['absent'])])
    with pytest.raises(ValueError): Catalog(entities=[entity()], prices=[price(supplier_id='supplier-b')])


def test_rules_require_explicit_exception_and_do_not_allow_permission_override():
    base = ScopedRule(id='global', key='contact', value=True, kind='method', evidence=[E])
    local = ScopedRule(id='local', key='contact', value=False, kind='method', scope=Scope(service_modes=['platform']), evidence=[E])
    with pytest.raises(ValueError): compile_rules([base, local])
    local.replaces = ['global']
    assert len(compile_rules([base, local])) == 2
    base.kind = 'permission'
    with pytest.raises(ValueError): compile_rules([base, local])


def test_unknown_module_combinability_is_not_saleable_itinerary():
    m = Entity(id='m', kind='module', names={'en': 'day'}, source_version='v1', evidence=[E], status='approved',
               duration_days={'state':'known','value':1,'evidence':[E]})
    c = CatalogService(Catalog(entities=[m]))
    result = c.check_plan({'id':'p','trip_id':'t','source_event_revision':1,'items':[{'module_id':'m'}]}, 10)
    assert result['status'] == 'insufficient_data'
    assert {u['field'] for u in result['unknown']} == {'combination', 'transport', 'overnight_arrangement'}


def test_plan_cannot_be_empty_or_invent_connection_across_missing_module():
    modules = [Entity(id=id,kind='module',names={'en':id},evidence=[E],status='approved',
        source_version='1',duration_days={'state':'known','value':1,'evidence':[E]}) for id in ('a','c')]
    c = CatalogService(Catalog(entities=modules))
    base = {'id':'p','trip_id':'t','source_event_revision':1}
    with pytest.raises(ValueError):
        c.check_plan({**base,'items':[]},10)
    result = c.check_plan({**base,'items':[{'module_id':id} for id in ('a','missing','c')]},10)
    assert result['status'] == 'insufficient_data'
    assert result['known_days'] == 2
    assert {'module_id':'missing','field':'approved_module'} in result['unknown']
    assert not any(x.get('from')=='a' and x.get('to')=='c' for x in result['unknown'])
    assert 'final_price' in result['not_checked']
    assert result['inventory_confirmed'] is False
    assert result['duration_complete'] is False
    assert result['holiday_fit']=='unknown'


def test_check_plan_without_customer_holiday_days_computes_only_known_duration():
    from beta.catalog_actions import CheckPlan
    assert CheckPlan(plan_id='p').holiday_days is None
    m=Entity(id='m',kind='module',names={'en':'documented day'},source_version='1',
        evidence=[E],status='approved',duration_days={'state':'known','value':1,'evidence':[E]},
        overnight={'state':'known','value':'Source hotel arrangement, not inventory','evidence':[E]})
    c=CatalogService(Catalog(entities=[m]))
    base={'id':'p','trip_id':'t','source_event_revision':1,'items':[{'module_id':'m'}]}
    result=c.check_plan(base)
    assert result['known_days']==1 and result['duration_complete'] is True
    assert result['holiday_days'] is None and result['holiday_fit']=='not_checked'
    assert 'holiday_duration_fit' in result['not_checked']
    assert not any(x['field']=='overnight_arrangement' for x in result['unknown'])
    assert 'accommodation_availability' in result['not_checked']
    assert result['inventory_confirmed'] is False
    constrained=c.check_plan({**base,'items':[{'module_id':'m'},{'module_id':'m'}]},1)
    assert constrained['holiday_fit']=='exceeds_available_days'
    assert constrained['status']=='not_applicable'


def test_read_search_compare_have_no_mutations():
    c = service()
    before = c.catalog.model_dump_json()
    c.search('grassland', [], [], {}, {})
    c.read(['route'])
    assert c.catalog.model_dump_json() == before


def test_multiple_facts_remain_searchable_and_comparable_without_overwrite():
    a=entity('a',facts=[CatalogFact(id='hotel',key='accommodation',value='Hilton in Lhasa',evidence=[E],audience='customer',status='approved'),
        CatalogFact(id='oxygen',key='accommodation',value='One night without oxygen',evidence=[E],audience='customer',status='approved'),
        CatalogFact(id='private',key='accommodation',value='Supplier settlement confidential',evidence=[E],audience='internal',status='approved')])
    c=CatalogService(Catalog(entities=[a,entity('b')]))
    found=c.search('Hilton',[],[],{}, {})
    assert [m['entity']['id'] for m in found['matches']]==['a']
    assert 'accommodation' in found['matches'][0]['available_dimensions']
    result=c.compare(['a','b'],['accommodation'])
    items=result['options'][0]['dimensions']['accommodation']['items']
    assert [f['fact_id'] for f in items]==['hotel','oxygen']
    assert all(f['evidence'] for f in items)
    assert result['options'][1]['dimensions']['accommodation']['state']=='unknown'
    assert 'settlement confidential' not in json.dumps(result)


def test_ambiguous_fact_filter_retains_candidate_for_model_review():
    a=entity('a',facts=[CatalogFact(id='one',key='english_guide',value=True,evidence=[E],audience='customer',status='approved'),
        CatalogFact(id='two',key='english_guide',value=False,evidence=[E],audience='customer',status='approved')])
    c=CatalogService(Catalog(entities=[a]))
    found=c.search('',[],[],{'english_guide':True},{})
    assert found['matches'][0]['ambiguous_constraints']==['english_guide']
    assert found['matches'][0]['unknown_constraints']==['english_guide']
    # Reordering source facts cannot change eligibility.
    a.facts.reverse()
    c2=CatalogService(Catalog(entities=[a]))
    assert c2.search('',[],[],{'english_guide':True},{})['matches']==found['matches']


def test_structured_boolean_is_not_numeric_one():
    a=entity(facts=[CatalogFact(id='f',key='english_guide',value=True,evidence=[E],audience='customer',status='approved')])
    c=CatalogService(Catalog(entities=[a]))
    assert not c.search('',[],[],{'english_guide':1},{})['matches']
    assert c.search('',[],[],{'english_guide':True},{})['matches']


def test_structural_duration_filters_and_preferences_preserve_unknowns():
    c = CatalogService(Catalog(entities=[
        entity('eight', duration_days={'state':'known','value':8,'evidence':[E]}),
        entity('nine', duration_days={'state':'known','value':9,'evidence':[E]}),
        entity('unknown'),
        entity('inferred', duration_days={'state':'inferred','value':8,'evidence':[E]}),
    ]))
    before = c.catalog.model_dump_json()
    result = c.search('', ['route'], [], {'duration_days':9}, {})
    by_id = {m['entity']['id']:m for m in result['matches']}
    assert set(by_id) == {'nine', 'unknown', 'inferred'}
    assert by_id['nine']['unknown_constraints'] == []
    assert by_id['unknown']['unknown_constraints'] == ['duration_days']
    assert by_id['inferred']['unknown_constraints'] == ['duration_days']
    preferred = c.search('', ['route'], [], {}, {'duration_days':9})['matches']
    assert len(preferred) == 4 and preferred[0]['entity']['id'] == 'nine'
    assert preferred[0]['preference_matches'] == 1
    assert c.catalog.model_dump_json() == before
