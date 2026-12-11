"""Regression checks for offline price/source conversion; no paid model or DB."""
from datetime import date
import hashlib
import json
from pathlib import Path

import pytest

from beta.catalog import Catalog, customer_catalog
from scripts.review_inherited_business_20261211 import (
    BASE, EXPECTED_SHA, PRODUCTS, ROOT, SOURCE, prepare, valid_band_intervals,
)


def test_winter_year_range_requires_operating_period_intersection():
    result = valid_band_intervals({'years': [2026, 2027],
        'operating_periods': [['2026-12-15', '2027-02-28']],
        'holiday_ranges': [['02-01', '02-16']]}, [['12-15', '12-31'], ['01-01', '02-28']])
    assert result == [[date(2026, 12, 15), date(2027, 1, 31)],
                      [date(2027, 2, 17), date(2027, 2, 28)]]


def test_cross_year_month_day_and_review_months():
    result = valid_band_intervals({'years': [2027], 'review_months': [1, 12],
                                  'unavailable_ranges': [['02-10', '02-20']]}, [['12-15', '02-28']])
    assert result == [[date(2027, 2, 1), date(2027, 2, 9)],
                      [date(2027, 2, 21), date(2027, 2, 28)]]


@pytest.fixture(scope='module')
def real_review():
    source = ROOT / SOURCE
    if not source.is_file() or not (ROOT / BASE).is_file():
        pytest.skip('Protected source snapshot not available; public CI runs pure calendar checks')
    raw = source.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == EXPECTED_SHA
    snapshot = json.loads(next(r for r in json.loads(raw)['runs'] if r['id'] == 15900)['input_snapshot'])
    base = json.loads((ROOT / BASE).read_text(encoding='utf8'))
    original = json.dumps(base, sort_keys=True)
    draft, report = prepare(base, snapshot, EXPECTED_SHA, ROOT / 'private/material-blobs')
    assert json.dumps(base, sort_keys=True) == original
    return base, draft, report


def new_prices(draft, product):
    return [p for p in draft['prices'] if p['product_id'] == product and '-dependency-' in p['id']]


def test_full_source_coverage_and_material_integrity(real_review):
    _, _, report = real_review
    assert len(report['facts']) == 112
    assert len(report['ordered_groups']) == 60
    assert len(report['materials']) == 60
    assert all(m['local_hash_verified'] for m in report['materials'])
    assert not any(m['new_library_exact_match'] for m in report['materials'])
    # The source really has dangling service.requirements references. Preserve
    # the failed readiness gate rather than inventing a source to turn it green.
    assert report['introduction_source_gate_passed'] is False
    missing = report['unresolved_introduction_references']
    assert len(missing) == 6
    assert all(g['missing'] == ['service.requirements'] for g in missing)
    assert all(g['original'].get('delivery_mode') for g in report['ordered_groups'])
    assert any(g['original'].get('seasonal_override') for g in report['ordered_groups'])


@pytest.mark.parametrize('mode', [None, 'sales', 'consultation'])
@pytest.mark.parametrize('day', [date(2026, 12, 11), date(2027, 3, 20), date(2027, 7, 1)])
def test_no_effective_source_restoration(real_review, mode, day):
    base, draft, _ = real_review
    assert customer_catalog(Catalog.model_validate(base), day, mode) == customer_catalog(Catalog.model_validate(draft), day, mode)
    original = {e['id']: e['status'] for e in base['entities']}
    assert {e['id']: e['status'] for e in draft['entities']} == original


def test_a10_private_and_shared_arithmetic_no_double_discount(real_review):
    _, draft, _ = real_review
    prices = new_prices(draft, 'au-cn-a10')
    low = [p for p in prices if p['valid_from'] == '2027-03-01']
    lookup = {(p['group_type'], p['party_min']): p['amount'] for p in low}
    assert lookup['shared', 4] == '10280'
    assert lookup['private', 4] == '10680'
    assert lookup['private', 6] == '10080'
    assert ('shared', 6) not in lookup
    assert ('private', 5) not in lookup
    assert all(p['party_max'] <= 6 for p in prices)


@pytest.mark.parametrize('product,amount4,amount6,old_offer', [
    ('au-cn-p11', '12980', '12380', '12180'),
    ('au-cn-p9', '10980', '10380', None),
])
def test_peach_formula_and_prior_commitment_not_new_offer(real_review, product, amount4, amount6, old_offer):
    _, draft, _ = real_review
    prices = new_prices(draft, product)
    lookup = {(p['group_type'], p['party_min']): p['amount'] for p in prices}
    assert lookup['private', 4] == amount4
    assert lookup['private', 6] == amount6
    assert lookup['shared', 5] == lookup['shared', 4]
    assert ('private', 5) not in lookup
    if old_offer:
        assert old_offer not in lookup.values()
    assert all(p['valid_from'] == '2027-03-20' and p['valid_until'] == '2027-04-10' for p in prices)


def test_special_departure_does_not_inherit_weekday_or_discount(real_review):
    _, draft, _ = real_review
    winter = new_prices(draft, 'au-cn-w8')
    special = [p for p in winter if '-special-' in p['id']]
    assert len(special) == 6
    assert all(p['amount'] == '10980' and p['group_type'] == 'shared' and
               p['valid_from'] == p['valid_until'] == '2027-02-05' and
               p['eligibility']['weekdays'] == [] for p in special)
    ordinary = [p for p in winter if '-special-' not in p['id']]
    assert all('2026-12-15' <= p['valid_from'] <= p['valid_until'] <= '2027-02-28' for p in ordinary)
    assert not any(p['valid_from'] <= '2027-02-05' <= p['valid_until'] for p in ordinary)


def test_unknown_passport_lead_time_not_silently_encoded(real_review):
    _, draft, _ = real_review
    prices = [p for product in PRODUCTS for p in new_prices(draft, product)]
    assert prices
    assert all(p['status'] == 'imported' and p['conditions'][0]['status'] == 'conflict' for p in prices)
    assert all(p['eligibility']['minimum_notice_days'] == 0 for p in prices)
    assert all(p['eligibility']['status'] == p['calculation']['status'] == 'imported' for p in prices)


def test_tips_are_product_scoped_and_peach_not_computable(real_review):
    _, draft, _ = real_review
    tips = {t['product_id']: t for t in draft['financial_terms'] if t['id'].endswith('-dependency-tip')}
    assert tips['au-cn-a10']['amount'] == '60'
    assert tips['au-cn-a10']['unit'] == 'person_day'
    assert tips['au-cn-p11']['amount'] == '30'
    assert tips['au-cn-p11']['unit'] == 'unknown'
    assert tips['au-cn-p11']['calculation'] is None
    assert 'au-cn-w8' not in tips


def test_conflicting_old_entitlements_are_not_promoted(real_review):
    _, draft, report = real_review
    gifts = [f for f in report['facts'] if f['category'] == 'gift']
    assert len(gifts) == 5
    assert all(f['proposed_text'] is None for f in gifts if f['product_id'] in ('au-cn-a10', 'au-cn-b8', 'au-cn-w8'))
    for e in draft['entities']:
        for f in e['facts']:
            if f['key'] == 'archived_dependency_source':
                assert f['audience'] == 'internal' and f['status'] == 'imported'
