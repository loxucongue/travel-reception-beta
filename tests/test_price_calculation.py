from datetime import date
from decimal import Decimal
import pytest
from beta.catalog import Catalog, CatalogPrice
from beta.catalog_service import CatalogService
from beta.catalog_release import compile_catalog_release, default_configuration
from scripts.build_tibet_candidate import build
from test_price_eligibility import graph, quote, E


def test_formula_must_equal_stored_final_amount():
    price=graph().prices[0].model_dump(mode='json')
    with pytest.raises(ValueError,match='must equal'):
        CatalogPrice.model_validate({**price,'calculation':{'base_amount':'12780',
            'adjustments':[{'label':'discount','amount':'-200'}],'evidence':[E]}})
    with pytest.raises(ValueError):
        CatalogPrice.model_validate({**price,'calculation':{'base_amount':'NaN','evidence':[E]}})


def test_unapproved_calculation_cannot_quote_or_publish():
    g=graph()
    g.prices[0]=CatalogPrice.model_validate({**g.prices[0].model_dump(mode='json'),
        'calculation':{'base_amount':'12980','adjustments':[{'label':'discount','amount':'-200'}],
                       'evidence':[E],'status':'imported'}})
    assert quote(g,'2027-03-20')['missing']==['approved_price_calculation']
    with pytest.raises(ValueError,match='calculation'):
        compile_catalog_release(default_configuration('c'),g.model_dump(mode='json'))


def test_migrated_formulas_do_not_double_discount_or_assume_other_party_sizes():
    candidate,reviews=build()
    formulas=[p for p in candidate.prices if p.calculation]
    assert len(formulas)==16
    for price in formulas:
        assert price.calculation.status=='imported' and not price.conditions
        route=next(e for e in candidate.entities if e.id==price.product_id).model_copy(deep=True)
        route.status='approved'
        reviewed=price.model_copy(deep=True)
        reviewed.status=reviewed.eligibility.status=reviewed.calculation.status='approved'
        # Isolated approved test copy; source candidates remain unapproved.
        g=candidate.model_copy(deep=True)
        g.entities=[route if e.id==route.id else e for e in g.entities]
        g.prices=[reviewed if p.id==reviewed.id else p for p in g.prices]
        result=CatalogService(g,date(2026,11,28)).quote(route.id,'2027-03-20',price.party_min,0,price.group_type)
        assert result['status']=='success'
        offer=result['offers'][0]
        assert Decimal(offer['amount'])==price.amount==price.calculation.final_amount
        assert Decimal(offer['total'])==price.amount*price.party_min
        assert offer['adjustments_already_included']
        assert all('quote' not in e for e in offer['calculation']['evidence'])
        assert price.calculation.status=='imported'
    private=next(p for p in formulas if p.product_id=='peach_11d_2027' and p.party_min==4 and p.group_type=='private')
    assert private.amount==Decimal('12980')
    assert private.calculation.base_amount==Decimal('12780')
    assert [a.amount for a in private.calculation.adjustments]==[Decimal('400'),Decimal('-200')]
    assert not any(p.group_type=='private' and p.party_min==5 for p in formulas)
