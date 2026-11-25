import json,copy
from datetime import date
from pathlib import Path
import pytest
from beta.pricing import quote_offers
from beta.config import compile_release,seed_config

TODAY=date(2026,11,25)
CAT=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))

def quote(route,departure,party=2,mode='shared',children=0,special='ordinary'):
    return quote_offers(CAT['offers'],route,departure,party,mode,children,TODAY,trial=True,special_period=special)


def test_beijing_seasons_adults_and_no_extra_discount():
    result=quote('beijing_micro_5d','2027-07-15',4,'private')
    assert len(result['offers'])==1 and result['offers'][0]['per_person']=='6080'
    assert result['offers'][0]['conditions']['no_extra_discount']
    assert not quote('beijing_micro_5d','2027-07-15',4,'shared')['offers']
    assert not quote('beijing_micro_5d','2027-07-15',4,'private',1)['offers']
    assert not quote('beijing_micro_5d','2028-07-15',4,'private')['offers']
    assert not quote('beijing_micro_5d','2027-05-01',4,'private',special='holiday')['offers']


def test_month_unknown_is_a_reference_range_not_start_of_month():
    result=quote('peach_11d_2027','',4)
    assert result['status']=='reference_range' and result['missing']==['specific_departure_date']
    assert result['offers'][0]['per_person']=='12580'
    assert not result['excluded']


def test_tibet_date_constraints_and_special_departure_override():
    assert not quote('tibet_winter_8d','2026-12-17')['offers'] # notice <30
    assert not quote('tibet_winter_8d','2027-12-16')['offers'] # outside actual operating season
    result=quote('tibet_winter_8d','2027-02-05')
    assert len(result['offers'])==1 and result['offers'][0]['per_person']=='10980'
    assert result['offers'][0]['conditions']['fixed_departure']
    assert not quote('tibet_linzhi_8d','2027-01-12')['offers'] # conflicting winter scope


def test_yunnan_year_not_invented_and_children_and_holidays_not_priced():
    result=quote('yunnan_tw_8d','2027-07-01')
    assert len(result['offers'])==1 and result['offers'][0]['per_person']=='8980'
    assert result['offers'][0]['pricing_basis']=='current_reference'
    assert result['offers'][0]['valid_from'] is None and result['offers'][0]['requires_confirmation']
    assert not quote('yunnan_tw_8d','2027-05-01',special='holiday')['offers']
    assert not quote('yunnan_tw_8d','2027-07-01',3,children=1)['offers']
    assert not quote('yunnan_tw_8d','2027-07-01',7)['offers']
    assert not quote('yunnan_tw_8d','2027-07-01',4,'private')['offers']


def test_overview_private_and_shared_arithmetic_are_distinct():
    shared=quote('tibet_overview_10d','2027-10-19',4)
    private=quote('tibet_overview_10d','2027-10-19',4,'private')
    assert shared['offers'][0]['per_person']=='10280'
    assert private['offers'][0]['per_person']=='10680'
    assert not quote('tibet_overview_10d','2027-10-19',5,'private')['offers']


def test_release_children_are_bound_to_route_and_immutable():
    route=copy.deepcopy(CAT['routes'][0]);route['material_ids']=[]
    # Remove source module material refs consistently for this isolated fixture.
    for module in route['modules']:module['material_ids']=[]
    cfg=seed_config();cfg['destinations']=route['destinations'];cfg['route_ids']=['r']
    offers=[{'id':o['id'],'data':copy.deepcopy(o)} for o in CAT['offers'] if o['id'] in route['offer_ids']]
    snap=compile_release(cfg,[],[{'id':'r','data':route}],offers=offers,trial=True)
    offers[0]['data']['per_person']='1'
    assert snap['offers'][0]['data']['per_person']!='1'
    offers[0]['data']['route_id']='other'
    with pytest.raises(ValueError,match='scope'):compile_release(cfg,[],[{'id':'r','data':route}],offers=offers,trial=True)
