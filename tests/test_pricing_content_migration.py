"""Source-scoped price migration must retain applicability and non-price services."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path

import pytest
from beta.catalog import Catalog
from beta.catalog_service import CatalogService
from scripts.lifecycle_catalog import lifecycle_catalog
from scripts.lifecycle_price_rules import apply_content_review

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def inputs():
    graph, _ = lifecycle_catalog()
    review = json.loads((ROOT / 'docs/flash-hardening-20261206/pricing-content-review.json').read_text(encoding='utf8'))
    return graph, review


def test_quote_results_preserved_while_raw_price_duplicates_retired(inputs):
    source, review = inputs
    graph = source.model_copy(deep=True)
    before = CatalogService(source, today=date(2026, 11, 28))
    decisions = apply_content_review(graph, review)
    Catalog.model_validate(graph.model_dump(mode='json'))
    after = CatalogService(graph, today=date(2026, 11, 28))
    assert graph.prices == source.prices
    assert graph.introductions == source.introductions
    assert len(decisions[0]['originals']) == 18
    visible = after.read(['beijing_micro_5d'])['items'][0]
    public_facts = json.dumps(visible['facts'], ensure_ascii=False)
    assert all(v not in public_facts for v in ('5,780', '5,580', '5,380', '6,280', '6,080', '5,880'))
    assert any('24小時接送機' in str(f['value']) for f in visible['facts'])
    assert any('小費（每位每天¥30）' in str(f['value']) for f in visible['facts'])
    assert len(visible['financial_terms']) == 6
    for term in visible['financial_terms']:
        assert any('成人' in c and '另計' in c for c in term['conditions'])
        assert len(term['evidence']) >= 2
    for party, children in [(2, 0), (3, 1), (6, 0)]:
        args = dict(product_id='beijing_micro_5d', departure=None, party_size=party, children=children, group_type='private')
        old, new = before.quote(**args), after.quote(**args)
        # Fare applicability, arithmetic and missing-child conditions are unchanged.
        for key in ('offers', 'references', 'missing', 'status'):
            assert old.get(key) == new.get(key)
        coverage = new['calculation_coverage']
        assert coverage['requested_party'] == {'total':party,'children':children,'group_type':'private'}
        assert coverage['separate_party_components'] == 'not_calculated'
        if children:
            assert coverage['state'] == 'unpriced'
            assert not new['offers'] and not new['references']
        else:
            assert coverage['state'] == 'conditional_reference'


def test_unverified_supplement_condition_rejected_before_retirement(inputs):
    source, original = inputs
    graph = source.model_copy(deep=True)
    review = deepcopy(original)
    review['entries'][0]['terms'][0]['condition_excerpts'][0]['excerpt'] = 'Unverified condition'
    with pytest.raises(ValueError, match='source excerpt'):
        apply_content_review(graph, review)
    assert graph == source


def test_changed_source_rejected(inputs):
    source, original = inputs
    graph = source.model_copy(deep=True)
    review = deepcopy(original)
    review['entries'][0]['retire'][0]['sha256'] = '0' * 64
    with pytest.raises(ValueError, match='source changed'):
        apply_content_review(graph, review)
    assert graph == source
