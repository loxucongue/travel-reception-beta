import pytest
from beta.catalog_release import compile_catalog_release, default_configuration

E = {'source_id': 'business-source', 'source_kind': 'business_document'}


@pytest.mark.parametrize('kind', ['fact', 'price', 'condition', 'material'])
@pytest.mark.parametrize('status', ['imported', 'conflict'])
def test_nested_unreviewed_data_blocks_publication_but_allows_trial(kind, status):
    fact = {'id': 'pending', 'key': 'hotel', 'value': 'example', 'evidence': [E], 'status': status}
    graph = {'entities': [{'id': 'route', 'kind': 'route', 'names': {'zh': '西藏'},
                           'supplier_id': 'supplier', 'evidence': [E], 'source_version': 'v1',
                           'status': 'approved', 'facts': [fact] if kind == 'fact' else []}]}
    if kind in ('price', 'condition'):
        graph['prices'] = [{'id': 'price', 'product_id': 'route', 'supplier_id': 'supplier',
                            'evidence': [E], 'status': status if kind == 'price' else 'approved',
                            'conditions': [fact] if kind == 'condition' else []}]
    if kind == 'material':
        graph['materials'] = [{'id': 'image', 'sha256': 'a'*64, 'blob_path': 'example.jpg',
                               'mime_type': 'image/jpeg', 'evidence': [E], 'status': status}]
    cfg = default_configuration('catalog')
    with pytest.raises(ValueError, match='Unreviewed catalogue'):
        compile_catalog_release(cfg, graph)
    assert compile_catalog_release(cfg, graph, trial=True)['trial_only']


def test_approved_fact_can_publish():
    graph = {'entities': [{'id': 'route', 'kind': 'route', 'names': {'zh': '西藏'},
                           'evidence': [E], 'source_version': 'v1', 'status': 'approved',
                           'facts': [{'id': 'fact', 'key': 'days', 'value': 11,
                                      'evidence': [E], 'status': 'approved'}]}]}
    assert not compile_catalog_release(default_configuration('catalog'), graph)['trial_only']
