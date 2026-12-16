"""No network, model or live DB. Real source checks run only on the protected workstation."""
from collections import Counter
from copy import deepcopy
from datetime import date, timedelta
import json

import pytest

from beta.catalog_service import CatalogService
from scripts import tibet_fare_review_20261216 as review


def test_winter_and_long_holidays_not_opened_by_a_range():
    band = {'ranges': [['01-01', '03-10'], ['10-15', '12-31']]}
    policy = dict(advisor_months=[], review_months=[12, 1, 2], holiday_ranges=[['02-01','02-16']],
                  unavailable_ranges=[['03-11', '04-30']])
    assert list(review._ranges(band, policy)) == [
        ('2027-03-01', '2027-03-10'), ('2027-10-15','2027-11-30')]
    assert list(review._ranges({'ranges': [['02-03','02-06']]},policy)) == []


def test_no_unverified_trial_or_modified_source(tmp_path):
    with pytest.raises(ValueError, match='rehearsal'):
        review.apply_fares({'trial_only': False})
    fake = tmp_path/'tariff.json'
    fake.write_text('{}', encoding='utf8')
    with pytest.raises(ValueError, match='Unreviewed source'):
        review._checked(fake, review.SOURCE_HASH)


def test_discount_is_specific_to_a_verified_tier():
    assert list(review._tiers(None)) == [('shared', 1, 6, 0, 0)]
    unverified = dict(private_from=6, discounts_per_person={'1':0,'2':100,'3':0})
    with pytest.raises(ValueError, match='Tier boundaries'):
        list(review._tiers(unverified))


@pytest.fixture(scope='module')
def draft():
    paths = [review.BASE, review.SOURCE, review.EXTRACT]
    if not all(path.is_file() for path in paths):
        pytest.skip('Protected December sales evidence absent')
    source = json.loads(review.BASE.read_text('utf8'))
    result = review.apply_fares(source)
    assert source == json.loads(review.BASE.read_text('utf8'))
    return result


@pytest.fixture(scope='module')
def service(draft):
    return CatalogService(draft['catalog'], date(2026,12,16),'sales')


def test_only_mapped_routes_and_reviewed_prices_change(draft):
    rows = draft['catalog']['prices']
    assert Counter(r['product_id'] for r in rows) == {
        'au-cn-a10':16, 'au-cn-b8':5, 'au-cn-l8':4, 'au-cn-p9':8, 'au-cn-p11':8, 'jiangnan-5d':3}
    for row in rows:
        if row['product_id'] not in review.SCOPE_HASH:
            continue
        assert row['audience']=='customer' and row['currency']=='CNY' and row['unit']=='person'
        assert row['eligibility']['minimum_notice_days']==45
        assert any('446' in a['pointer'] and a['sha256']==review.HTML_HASH for a in row['eligibility']['evidence'])
        assert any(a['sha256']==review.SOURCE_HASH for a in row['evidence'])
    assert all('旧版报价' not in str(t['value']) for e in draft['catalog']['entities']
               if e['id'] in review.SEASONAL for t in e['facts'] if t['status']=='approved')
    with pytest.raises(ValueError, match='Unreviewed product'):
        review.apply_fares(draft)


def test_review_rejects_tampered_product_and_price(draft):
    original = json.loads(review.BASE.read_text('utf8'))
    stale = deepcopy(original)
    next(e for e in stale['catalog']['entities'] if e['id']=='au-cn-l8')['supplier_id']='different'
    with pytest.raises(ValueError, match='Unreviewed product'):
        review.apply_fares(stale)
    next(p for p in original['catalog']['prices'] if p['product_id']=='au-cn-p9')['currency']='AUD'
    with pytest.raises(ValueError, match='Unexpected peach'):
        review.apply_fares(original)


def test_1979_march_partial_dates_and_alternative_not_price_transfer(service):
    march = service.quote('au-cn-l8',None,2,0,'shared',{'start':'2027-03-01','end':'2027-03-31'})
    assert march['quote_kind']=='window_reference' and len(march['offers'])==1
    assert march['offers'][0]['eligible_departure_dates']==['2027-03-02','2027-03-09']
    assert march['offers'][0]['reference_only'] and march['offers'][0]['amount']=='8280'
    closed = service.quote('au-cn-l8','2027-03-23',4,0,'shared')
    assert closed['offers']==[] and closed['quote_kind']=='unpriced'
    assert 'unavailable_ranges' in {r['field'] for r in closed['departure_check']['matches']}
    for n,unit in [(2,10780),(3,10780),(4,10580),(6,10380)]:
        q = service.quote('au-cn-p9','2027-03-22',n,0,'shared')
        assert q['offers'][0]['amount']==str(unit)
        assert q['offers'][0]['total']==str(n*unit)
        assert q['availability']['confirmed_departures'] is False
    assert service.quote('au-cn-p9','2027-03-23',2,0,'shared')['offers']==[]


def test_870_does_not_change_offer_or_assume_occupancy(service):
    result = service.quote('au-cn-p11','2027-03-22',None,None,'shared',party_bounds={'min':2,'max':3})
    offers = result['conditional_offers']
    assert len(offers)==2 and {o['amount'] for o in offers}=={'12780'}
    assert not result['customer_total_computed']
    assert all(o['reference_only'] and 'total' not in o for o in offers)
    assert service.quote('au-cn-p11','2027-03-22',3,1,'shared')['offers']==[]


@pytest.mark.parametrize('product,when,qty,kind,amount',[
    ('au-cn-b8','2027-03-04',2,'shared','7980'),
    ('au-cn-b8','2027-03-11',2,'shared','9480'),
    ('au-cn-b8','2027-04-22',2,'shared',None),
    ('au-cn-b8','2027-02-06',2,'shared',None),
    ('au-cn-l8','2027-03-04',2,'shared',None),
    ('au-cn-l8','2027-05-04',2,'shared',None),
    ('au-cn-l8','2027-05-11',2,'shared','9580'),
    ('au-cn-l8','2027-07-06',4,'shared','9980'),
    ('au-cn-l8','2027-10-12',2,'shared',None),
    ('au-cn-l8','2027-10-19',2,'shared','8280'),
    ('au-cn-l8','2027-12-07',2,'shared',None),
    ('au-cn-l8','2028-03-07',2,'shared',None),
    ('au-cn-l8','2027-03-02',7,'shared',None),
    ('au-cn-l8','2027-03-02',5,'private',None),
    ('au-cn-l8','2027-03-02',2,'custom',None),
    ('au-cn-w8','2027-02-18',2,'shared',None),
    ('en-b8','2027-03-04',2,'private',None),
    ('au-cn-a10','2027-03-02',4,'shared','10280'),
    ('au-cn-a10','2027-03-03',4,'private','10680'),
    ('au-cn-a10','2027-03-02',5,'private',None),
    ('au-cn-a10','2027-03-02',6,'shared',None),
    ('au-cn-a10','2027-03-02',6,'private','10080'),
    ('au-cn-a10','2027-04-20',6,'private',None),
])
def test_branches(service,product,when,qty,kind,amount):
    result = service.quote(product,when,qty,0,kind)
    assert [o['amount'] for o in result['offers']]==([amount] if amount is not None else [])
    assert not result.get('booking')
    if amount:
        assert result['offers'][0]['total']==str(int(amount)*qty)
        assert not result['offers'][0]['reference_only']


def test_unknown_date_and_window_crossing_price_bands(service):
    full = service.quote('au-cn-l8',None,2,0,'shared')
    assert full['quote_kind']=='conditional_reference' and full['requires_confirmation']
    assert all(v['reference_only'] for v in full['offers'])
    window = service.quote('au-cn-b8',None,2,0,'shared',{'start':'2027-03-01','end':'2027-03-31'})
    assert {v['amount']:v['eligible_departure_dates'] for v in window['offers']}=={
        '7980':['2027-03-04'], '9480':['2027-03-11','2027-03-18','2027-03-25']}
    assert all(v['reference_only'] for v in window['offers'])


def test_45_day_intersection_applies_to_dated_and_undated_lookups(service):
    original = service.today
    try:
        for pid,when in [('au-cn-l8','2027-03-02'),('au-cn-a10','2027-03-02'),
                         ('au-cn-b8','2027-03-04'),('au-cn-p9','2027-03-22'),('au-cn-p11','2027-03-22')]:
            service.today = date.fromisoformat(when)-timedelta(days=45)
            assert service.quote(pid,when,2,0,'shared')['offers']
            service.today += timedelta(days=1)
            assert not service.quote(pid,when,2,0,'shared')['offers']
            assert not service.quote(pid,None,2,0,'shared',{'start':when,'end':when})['offers']
    finally:
        service.today = original


def test_every_2027_day_against_the_original_seasonal_policy(service):
    original = json.loads(review.SOURCE.read_text('utf8'))
    # Independently captured input, different from the run used for migration.
    routes = json.loads(next(r['input_snapshot'] for r in original['runs'] if r['id']==15901))['skills']['routes']
    matches = Counter()
    for pid, route in review.SEASONAL.items():
        policy = routes[route]['seasonal_pricing']
        group = policy.get('group_pricing')
        for offset in range(365):
            day = date(2027,1,1)+timedelta(days=offset)
            md = day.isoformat()[5:]
            band = next((b for b in policy['bands'] if any(a<=md<=b_end for a,b_end in b['ranges'])),None)
            blocked = any(a<=md<=b for a,b in policy['holiday_ranges']+policy['unavailable_ranges'])
            for size in range(1,8):
                for kind in ('shared','private'):
                    expected = []
                    if band and 3<=day.month<=11 and size<=6 and not blocked:
                        if kind=='shared' and day.weekday()==policy['weekday'] and not (group and size>=group['private_from']):
                            expected = [band['price_cny']-(group['discounts_per_person'][str(size)] if group else 0)]
                        if kind=='private' and group and str(size) in group['private_supplements_per_person']:
                            expected = [band['price_cny']-group['discounts_per_person'][str(size)]
                                        +group['private_supplements_per_person'][str(size)]]
                    result = service.quote(pid,day.isoformat(),size,0,kind)
                    assert [int(o['amount']) for o in result['offers']]==expected, (pid,day,size,kind)
                    matches[pid]+=len(expected)
    assert matches=={'au-cn-a10':543, 'au-cn-l8':174, 'au-cn-b8':204}


def test_closed_date_survives_missing_fares_and_holiday_does_not_mean_closed(service):
    from beta.source_reply import fare_text
    for party,group in [(7,'shared'),(None,'private')]:
        q=service.quote('au-cn-l8','2027-03-23',party,None,group)
        assert '不開團' in fare_text(q,False) and '不开团' in fare_text(q,False,True)
        assert 'does not operate' in fare_text(q,True)
    holiday=service.quote('au-cn-l8','2027-10-12',4,0,'private')
    assert '不开团' not in fare_text(holiday,False,True) and not holiday['offers']


def test_party_example_distinct_from_actual_party(service):
    from beta.source_reply import fare_text
    q=service.quote('au-cn-p9','2027-03-22',3,0,'shared')
    q['party_context']={'query_scope':'reference'}
    assert all('10780' not in fare_text(q,*args) for args in [(True,),(False,),(False,True)])
    q=service.quote('au-cn-l8','2027-03-02',2,None,'shared')
    q['party_context']={'bound_counts':{'party_size':2}}
    assert '2 位成人拼團' in fare_text(q,False)


def test_linked_supplement_needs_matching_trip(service):
    for dt,qty,child in [('2027-03-23',2,0),('2027-03-22',2,1),('2027-03-22',7,0)]:
        q=service.quote('au-cn-p9',dt,qty,child,'shared')
        assert not any(t.get('amount') for t in q['financial_terms'])
    q=service.quote('au-cn-p9','2027-03-22',2,None,None)
    assert any(t.get('amount')=='2700' for t in q['financial_terms'])


def test_no_date_and_many_matching_dates_keep_fare_and_guide_scope(service):
    from beta.source_reply import fare_text
    undated=service.quote('au-cn-p9',None,2,None,'shared')
    window=service.quote('au-cn-p9',None,4,0,'private',{'start':'2027-03-20','end':'2027-04-10'})
    for args,guide,scope,matching in [((True,),'Mandarin','dates to check','departures unconfirmed'),
                                      ((False,),'中文導遊','團期待核','成團待確認'),
                                      ((False,True),'中文导游','团期待核','成团待确认')]:
        for q,needs in [(undated,[scope,'10780']),(window,[matching,'10980','22'])]:
            text=fare_text(q,*args)
            assert all(word in text for word in [*needs,guide,'2027-03-20','2027-04-10'])


def test_a10_six_people_booking_together_is_not_shared(service):
    facts=service.entities['au-cn-a10']['facts']
    options=[f['value'] for f in facts if f['key']=='service_options']
    assert len(options)==1 and '6位一起报名按独团' in options[0]['scope']
    assert options[0]['options'][0]['party_max']==5
