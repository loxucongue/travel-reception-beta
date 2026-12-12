import hashlib
import json
from copy import deepcopy
from datetime import date
import pytest
from beta.catalog_service import CatalogService
from scripts.restore_scoped_peach_prices_20261212 import BASE,ROOT,SOURCE,restore_prices


@pytest.fixture(scope='module')
def catalogue():
    if not BASE.exists() or not (ROOT/SOURCE).exists():pytest.skip('Protected migration inputs required')
    raw=(ROOT/SOURCE).read_bytes()
    source=json.loads(next(r for r in json.loads(raw)['runs'] if r['id']==15900)['input_snapshot'])
    base=json.loads(BASE.read_text('utf8'));before=deepcopy(base)
    result,audit=restore_prices(base,source,hashlib.sha256(raw).hexdigest())
    assert base==before
    return result,audit,base


@pytest.mark.parametrize('product,party,group,unit,total',[
    ('au-cn-p11',1,'shared','12780','12780'),('au-cn-p11',2,'shared','12780','25560'),
    ('au-cn-p11',3,'shared','12780','38340'),('au-cn-p11',4,'shared','12580','50320'),
    ('au-cn-p11',5,'shared','12580','62900'),('au-cn-p11',6,'shared','12380','74280'),
    ('au-cn-p11',4,'private','12980','51920'),('au-cn-p11',6,'private','12380','74280'),
    ('au-cn-p9',2,'shared','10780','21560'),('au-cn-p9',4,'private','10980','43920'),
    ('au-cn-p9',6,'private','10380','62280')])
def test_actual_quote_arithmetic(catalogue,product,party,group,unit,total):
    service=CatalogService(catalogue[0],today=date(2026,12,12),mode='sales')
    result=service.quote(product,'2027-03-20',party,0,group)
    assert result['status']=='success'
    assert [(o['amount'],o['total']) for o in result['offers']]==[(unit,total)]
    assert result['availability']['confirmed_departures'] is False
    assert any(t['kind']=='pricing_condition' for t in result['financial_terms'])


@pytest.mark.parametrize('product,day,party,children,group',[
    ('au-cn-p9','2027-04-15',2,0,'shared'),
    ('au-cn-p9','2027-03-23',2,0,'shared'),
    ('au-cn-p11','2027-03-20',5,0,'private'),
    ('au-cn-p11','2027-03-20',7,0,'shared'),
    ('au-cn-p9','2027-03-20',2,1,'shared'),
    ('en-p9','2027-03-20',2,0,'private')])
def test_outside_conditions_does_not_borrow_a_price(catalogue,product,day,party,children,group):
    result=CatalogService(catalogue[0],today=date(2026,12,12),mode='sales').quote(product,day,party,children,group)
    assert not result['offers']


def test_only_two_products_change_and_old_promotions_never_activate(catalogue):
    result,audit,base=catalogue
    old={e['id']:e for e in base['entities']}
    assert all(e==old[e['id']] for e in result['entities'] if e['id'] not in ['au-cn-p9','au-cn-p11'])
    restored=[p for p in result['prices'] if '-clean-' in p['id']]
    assert len(restored)==16
    assert all(p['conditions']==[] and p['calculation']['status']=='approved' for p in restored)
    text=json.dumps(restored,ensure_ascii=False)
    assert 'legacy_offer_price_cny' not in text and '12180' not in text and 'minimum_notice_days": 30' not in text
    assert len(audit)==2 and all(a['condition_conversion'] for a in audit)
    assert all(p in result['prices'] for p in base['prices'])
    assert result['materials']==base['materials']


def test_unknown_date_and_children_stay_conditional(catalogue):
    result=CatalogService(catalogue[0],today=date(2026,12,12),mode='sales').quote('au-cn-p9',None,2,None,None)
    assert result['status']=='success' and result['conditional_offers']
    assert not result['offers']
    assert 'children' in result['unresolved_customer_inputs']


def test_changed_source_not_auto_approved(catalogue):
    with pytest.raises(ValueError,match='Unreviewed source'):
        restore_prices(catalogue[2],{},'changed')


@pytest.mark.parametrize('product,fare,extra,total',[
    ('au-cn-p9','21560','2700','24260'),('au-cn-p11','25560','3200','28760')])
def test_restored_single_room_term_is_calculated_only_when_selected(catalogue,product,fare,extra,total):
    service=CatalogService(catalogue[0],today=date(2026,12,12),mode='sales')
    plain=service.quote(product,'2027-03-20',2,0,'shared')
    assert 'supplement_scenarios' not in plain
    result=service.quote(product,'2027-03-20',2,0,'shared',
        supplements=[{'term_id':product+'-clean-room-2027','quantity':1}])
    calculation=result['supplement_scenarios']['calculations'][0]
    assert (calculation['fare_total'],calculation['charges_total'],calculation['fare_plus_selected_charges'])==(fare,extra,total)


def test_room_supplement_cannot_cross_products(catalogue):
    result=CatalogService(catalogue[0],today=date(2026,12,12),mode='sales').quote(
        'au-cn-p9','2027-03-20',2,0,'shared',supplements=[{'term_id':'au-cn-p11-clean-room-2027','quantity':1}])
    assert not result['supplement_scenarios']['calculations']
