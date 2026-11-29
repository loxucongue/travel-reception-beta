from datetime import date

from beta.catalog import Catalog, Entity, CatalogFact, Scope, customer_catalog
from beta.catalog_service import CatalogService


def catalogue():
    evidence = [{'source_id': 'source', 'source_kind': 'business_document'}]
    facts = [CatalogFact(id=name, key=name, value=name, evidence=evidence,
                        audience=audience, status=status, scope=Scope(**scope))
             for name, scope, audience, status in [
                 ('local', {'destination_ids': ['tibet']}, 'customer', 'approved'),
                 ('foreign', {'destination_ids': ['other']}, 'customer', 'approved'),
                 ('supplier', {'destination_ids': ['tibet'], 'supplier_ids': ['another']}, 'customer', 'approved'),
                 ('product', {'destination_ids': ['tibet'], 'product_ids': ['route']}, 'customer', 'approved'),
                 ('sales', {'destination_ids': ['tibet'], 'service_modes': ['sales']}, 'customer', 'approved'),
                 ('private', {'destination_ids': ['tibet']}, 'internal', 'approved'),
                 ('pending', {'destination_ids': ['tibet']}, 'customer', 'imported'),
             ]]
    return Catalog(entities=[Entity(id='tibet', kind='destination', names={'en': 'Tibet'},
                                   facts=facts, evidence=evidence, status='approved', source_version='1')])


def test_destination_reads_own_scoped_facts_without_leaking_other_scopes():
    graph = catalogue()
    for mode, expected in [('platform', {'local'}), ('sales', {'local', 'sales'})]:
        public = customer_catalog(graph, date(2026, 11, 29), mode)
        assert {f['id'] for f in public[0]['facts']} == expected
        result = CatalogService(graph, today=date(2026, 11, 29), mode=mode).read(['tibet'])
        assert {f['id'] for f in result['items'][0]['facts']} == expected
    assert graph.entities[0].destination_ids == []
    assert len(graph.entities[0].facts) == 7
