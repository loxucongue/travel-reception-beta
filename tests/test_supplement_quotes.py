from copy import deepcopy
from datetime import date
import json
import pytest
from beta.catalog import Catalog, FinancialTerm
from beta.catalog_actions import Quote
from beta.catalog_service import CatalogService
from beta.catalog_release import compile_catalog_release,default_configuration
from test_reference_prices import graph as reference_graph, E
from test_catalog_execution import context,execute
from beta.business_clock import frozen_business_time
from beta.db import Record,put
from test_boundaries import env,client


def graph():
    g=reference_graph(kind='retail',reference_terms=None,valid_from='2027-01-01',valid_until='2027-12-31')
    g.financial_terms=[FinancialTerm(id='single',product_id='r',kind='room_supplement',
        description='Per person staying alone, whole trip',amount='2300',currency='CNY',unit='person_trip',
        conditions=['Applies only when occupying a single room'],valid_from='2027-01-01',valid_until='2027-12-31',
        evidence=[E],audience='customer',status='approved',
        calculation={'offer_ids':['reference'],'evidence':[E],'status':'approved'})]
    return Catalog.model_validate(g.model_dump())


def quote(g=None,**patch):
    return CatalogService(g or graph(),today=date(2026,12,6)).quote(**{
        'product_id':'r','departure':'2027-03-10','party_size':2,'children':0,'group_type':'shared',
        'supplements':[{'term_id':'single','quantity':1}],**patch})


def test_program_combines_exact_recorded_charge_and_fare_without_assigning_room():
    r=quote();s=r['supplement_scenarios'];c=s['calculations'][0]
    assert c['fare_total']=='15160' and c['charges_total']=='2300' and c['fare_plus_selected_charges']=='17460'
    assert r['offers'][0]['total']=='15160' and r['financial_terms_included_in_total'] is False
    assert not s['booking'] and 'roommate_availability' in s['not_checked']
    assert 'PRIVATE' not in json.dumps(r)
    assert c['selected_charges'][0]['conditions'] and c['selected_charges'][0]['evidence']
    assert 'supplement_scenarios' not in quote(supplements=[])


@pytest.mark.parametrize('change',['internal','retired','unreviewed','currency','partial_validity','other_fare'])
def test_unproven_applicability_never_produces_a_combined_total(change):
    g=graph();t=g.financial_terms[0]
    if change=='internal':t.audience='internal'
    elif change=='retired':t.status='retired'
    elif change=='unreviewed':t.calculation.status='imported'
    elif change=='currency':t.currency='USD'
    elif change=='partial_validity':t.valid_from=date(2027,4,1)
    elif change=='other_fare':
        p=g.prices[0].model_copy(deep=True);p.id='other';p.group_type='private';g.prices.append(p)
        t.calculation.offer_ids=['other']
    assert not quote(g)['supplement_scenarios']['calculations']


def test_unknown_internal_and_foreign_ids_do_not_reveal_internal_amount_or_existence():
    g=graph();g.financial_terms[0].audience='internal'
    a=quote(g)['supplement_scenarios']
    b=quote(supplements=[{'term_id':'missing','quantity':1}])['supplement_scenarios']
    assert a==b and '2300' not in str(a)
    g=graph();p=g.prices[0].model_copy(deep=True);p.id='internal-fare';p.audience='internal';g.prices.append(p)
    g.financial_terms[0].calculation.offer_ids.append(p.id)
    assert p.id not in json.dumps(quote(g))


def test_unknown_child_fare_and_reference_year_never_become_a_room_inclusive_quote():
    assert not quote(children=1)['supplement_scenarios']['calculations']
    g=graph();g.prices[0]=reference_graph().prices[0]
    assert quote(g)['references']
    assert not quote(g)['supplement_scenarios']['calculations']


def test_unknown_composition_does_not_gain_a_total_through_room_supplements():
    r=quote(children=None)
    assert r['conditional_offers'][0]['unresolved_customer_inputs']==['children']
    assert not r['supplement_scenarios']['calculations']
    assert 'calculated_fare' in r['supplement_scenarios']['missing']
    assert not quote(party_size=None)['supplement_scenarios']['calculations']
    assert not quote(supplements=[{'term_id':'single','quantity':3}])['supplement_scenarios']['calculations']


def test_charge_covers_entire_quoted_window_and_does_not_silently_choose_a_date():
    g=graph();g.financial_terms[0].valid_until=date(2027,3,15)
    assert not quote(g,departure='',departure_window={'start':'2027-03-01','end':'2027-03-31'})['supplement_scenarios']['calculations']
    assert quote(g,departure='',departure_window={'start':'2027-03-01','end':'2027-03-10'})['supplement_scenarios']['calculations']


def test_cannot_submit_arbitrary_amounts_duplicate_charges_or_zero_waiver():
    for selections in ([{'term_id':'single','quantity':0}],[{'term_id':'single','quantity':True}],
            [{'term_id':'single','quantity':1,'amount':1}],[{'term_id':'single','quantity':1}]*2):
        with pytest.raises(ValueError):Quote(product_id='r',supplements=selections)
    g=graph();second=g.financial_terms[0].model_copy(deep=True);second.id='other-single';g.financial_terms.append(second)
    assert not quote(g,supplements=[{'term_id':'single','quantity':1},{'term_id':'other-single','quantity':1}])['supplement_scenarios']['calculations']


def test_cross_product_link_and_unreviewed_release_are_rejected():
    g=graph();g.financial_terms[0].calculation.offer_ids=['missing']
    with pytest.raises(ValueError,match='outside product'):Catalog.model_validate(g.model_dump())
    g=graph();g.financial_terms[0].calculation.status='imported'
    with pytest.raises(ValueError,match='single:calculation'):
        compile_catalog_release(default_configuration('test'),g.model_dump(mode='json'))


def test_quote_execution_and_presentation_preserve_program_result_and_revision(context):
    context[1]['catalog']=graph().model_dump(mode='json');context[1]['config']['tools'].append('quote')
    with frozen_business_time('2026-12-06T12:00:00+08:00'):
        args={'product_id':'r','departure':'2027-03-10','party_size':2,'children':0,
            'group_type':'shared','query_scope':'reference','supplements':[{'term_id':'single','quantity':1}]}
        q=execute(context,'quote',args,'calculation')
        p=execute(context,'present',{'kind':'quote','ids':['r'],'quote_source_id':'calculation'},'card')
        assert p['quotation']==q and q['supplement_scenarios']['calculations'][0]['fare_plus_selected_charges']=='17460'
        assert execute(context,'quote',args,'calculation')==q
        with context[0]() as db:
            session=db.get(Record,'session');session.revision+=1;db.commit()
        assert execute(context,'present',{'kind':'quote','ids':['r'],'quote_source_id':'calculation'},'stale')['status']=='not_applicable'


def test_charge_edit_requires_review_and_preserves_old_release(env):
    c=client(env);g=graph().model_dump(mode='json')
    with env[1]() as db:
        put(db,'catalog',g,id='charge-edit');db.commit()
    edited=deepcopy(g);edited['financial_terms'][0]['calculation']['evidence'][0]['quote']='Reviewed condition update'
    r=c.put('/api/domain/catalog/charge-edit',json={'revision':1,'data':edited});assert r.status_code==200,r.text
    saved=r.json();t=saved['data']['financial_terms'][0]
    assert t['status']==t['calculation']['status']=='imported'
    r=c.post('/api/domain/catalog/charge-edit/financial_terms/single/review',json={
        'revision':saved['revision'],'decision':'approved','note':'Test only; verify condition and fare association'})
    assert r.status_code==200,r.text
    assert r.json()['data']['financial_terms'][0]['calculation']['status']=='approved'


def test_migrated_peach_supplement_is_bound_to_its_own_source_and_fares():
    from scripts.lifecycle_catalog import lifecycle_catalog
    g,manifest=lifecycle_catalog()
    s=CatalogService(g,today=date(2026,12,6))
    for product,fare,extra,total in [('peach_11d_2027','12780','3200','15980'),
                                   ('peach_9d_2027','10780','2700','13480')]:
        q=s.quote(product,'2027-03-20',1,0,'shared',
            supplements=[{'term_id':product+'.single-occupancy','quantity':1}])
        c=q['supplement_scenarios']['calculations'][0]
        assert (c['fare_total'],c['charges_total'],c['fare_plus_selected_charges'])==(fare,extra,total)
        term=next(t for t in g.financial_terms if t.id==product+'.single-occupancy')
        assert all(next(p for p in g.prices if p.id==i).product_id==product for i in term.calculation.offer_ids)
        assert term.calculation.evidence==term.evidence
        other='peach_9d_2027' if '11d' in product else 'peach_11d_2027'
        assert not s.quote(product,'2027-03-20',1,0,'shared',
            supplements=[{'term_id':other+'.single-occupancy','quantity':1}])['supplement_scenarios']['calculations']
    assert not manifest['business_approved']
