from copy import deepcopy
import json
from pathlib import Path

import pytest
from beta.catalog_service import CatalogService
from scripts.lifecycle_catalog import lifecycle_catalog
from scripts.material_fact_review import apply_material_facts


@pytest.fixture(scope='module')
def source():
    graph, _ = lifecycle_catalog()
    review = json.loads(Path('docs/flash-hardening-20261206/poster-lodging-review.json').read_text(encoding='utf8'))
    return graph, review


def test_source_panels_reach_hotel_comparison_and_daily_itinerary(source):
    graph, review = source
    old = graph.model_dump(mode='json')
    candidate, decisions = apply_material_facts(graph, review, 'private/material-blobs')
    assert graph.model_dump(mode='json') == old
    assert candidate.prices == graph.prices and candidate.introductions == graph.introductions
    modules = {e.id: e for e in candidate.entities}
    assert modules['peach_11d_2027-day-8'].overnight.value['property'] == '絨布旅館'
    assert modules['peach_11d_2027-day-9'].overnight.value['property'] == '希爾頓'
    assert modules['peach_9d_2027-day-2'].overnight.value['property'] == '波密山水'
    assert modules['peach_9d_2027-day-9'].overnight.state == 'unknown'
    service = CatalogService(candidate.model_dump(mode='json'))
    products = [r['product_id'] for r in review['products']]
    comparison = service.compare(products, ['hotel', 'itinerary'])
    raw = json.dumps(comparison, ensure_ascii=False)
    assert all(d['fact']['id'] in raw and d['sha256'] in raw for d in decisions)
    assert '絨布旅館' in raw and '波密山水' in raw
    # Other routes do not inherit the reviewed poster's accommodation.
    assert all(e == modules[e.id] for e in graph.entities if not e.id.startswith('peach_'))


@pytest.mark.parametrize('change', ['wrong_hash', 'other_route_day', 'duplicate_day', 'unowned_material', 'existing_claim'])
def test_changed_sources_or_cross_scope_cannot_be_silently_overwritten(source, change):
    graph, original = source
    graph = graph.model_copy(deep=True)
    review = deepcopy(original)
    row = review['products'][0]
    if change == 'wrong_hash': row['sha256'] = '0' * 64
    if change == 'other_route_day': row['overnights'][0]['module_id'] = 'peach_9d_2027-day-1'
    if change == 'duplicate_day': row['overnights'].append(deepcopy(row['overnights'][0]))
    if change == 'unowned_material': row['material_id'] = 'routes12-9d-itinerary'
    if change == 'existing_claim':
        from beta.domain import Claim
        m = next(e for e in graph.entities if e.id == row['overnights'][0]['module_id'])
        m.overnight = Claim(value='Already reviewed', state='known', evidence=m.evidence)
    before = graph.model_dump(mode='json')
    with pytest.raises(ValueError): apply_material_facts(graph, review, 'private/material-blobs')
    assert graph.model_dump(mode='json') == before


def test_additional_posters_use_same_importer_without_filling_unread_or_departure_days(source):
    graph, _ = source
    review = json.loads(Path('docs/flash-hardening-20261206/additional-poster-lodging-review.json').read_text(encoding='utf8'))
    candidate, decisions = apply_material_facts(graph, review, 'private/material-blobs')
    modules = {e.id: e for e in candidate.entities}
    assert sum(len(d['module_changes']) for d in decisions) == 20
    assert modules['tibet_linzhi_8d-day-1'].overnight.value['property'] == '希爾頓花園'
    assert modules['tibet_linzhi_8d-day-8'].overnight.state == 'unknown'
    assert modules['tibet_ali_15d-day-7'].overnight.value['property'] == '止熱寺多人間'
    assert modules['tibet_ali_15d-day-9'].overnight.state == 'unknown'
    assert modules['tibet_ali_15d-day-15'].overnight.state == 'unknown'
    assert candidate.prices == graph.prices
