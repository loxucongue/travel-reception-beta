from datetime import date
from pathlib import Path

from beta.catalog import Catalog, CatalogFact, Entity
from beta.catalog_actions import Search
from beta.catalog_service import CatalogService
from scripts.import_service_knowledge import build_candidate

E = dict(source_id='source', pointer='/fact', source_kind='business_document')


def test_import_is_complete_sourced_and_never_publishes_pending_knowledge():
    candidate = build_candidate(Path(__file__).resolve().parents[1])
    assert len(candidate.entities) == 31
    assert all(e.kind == 'knowledge' and e.status == 'imported' for e in candidate.entities)
    assert all(f.status == 'imported' and f.evidence[0].sha256 for e in candidate.entities for f in e.facts)
    assert not candidate.rules and not candidate.prices
    assert CatalogService(candidate).read([candidate.entities[0].id])['items'] == []


def test_approved_knowledge_uses_normal_search_and_fact_visibility():
    article = Entity(id='company', kind='knowledge', names={'en':'Company service'},
        evidence=[E], source_version='1', status='approved', facts=[
            CatalogFact(id='public', key='service', value='Itinerary consultation',
                        evidence=[E], audience='customer', status='approved'),
            CatalogFact(id='private', key='internal', value='Private supplier contact',
                        evidence=[E], status='approved'),
            CatalogFact(id='expired', key='old', value='Expired offer', evidence=[E],
                        audience='customer', status='approved', valid_until=date(2020,1,1))])
    service = CatalogService(Catalog(entities=[article]))
    query = Search(query='consultation', kinds=['knowledge'])
    result = service.search(**query.model_dump())
    assert [x['entity']['id'] for x in result['matches']] == ['company']
    item = service.read(['company'])['items'][0]
    assert [f['id'] for f in item['facts']] == ['public']
    assert 'itinerary' not in item
    # A regional filter does not silently turn company-wide knowledge into regional policy.
    assert not service.search('consultation', ['knowledge'], ['tibet'], {}, {})['matches']
