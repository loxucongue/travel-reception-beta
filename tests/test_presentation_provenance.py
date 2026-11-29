from beta.catalog import Catalog, Entity
from beta.catalog_service import CatalogService


def test_display_does_not_turn_model_reason_into_sourced_fact():
    catalog = CatalogService(Catalog(entities=[Entity(
        id='route', kind='route', names={'en': 'Example'}, supplier_id='supplier',
        source_version='2026', status='approved',
        evidence=[{'source_id': 'original', 'pointer': 'page/2', 'source_kind': 'business_document'}])]))
    identifier = catalog.catalog.entities[0].id
    result = catalog.present([identifier], {identifier: 'Guaranteed no hotel changes'}, 'recommendation')
    card = result['cards'][0]
    assert card['reason'] == 'Guaranteed no hotel changes'
    assert card['field_provenance']['reason'] == {'origin': 'model_argument', 'verified': False}
    assert 'reason' not in card['field_provenance']['catalogue_fields']
    assert card['evidence']
