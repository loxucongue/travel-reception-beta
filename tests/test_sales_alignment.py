"""Offline sales fixture checks. Private source and guest messages never leave the machine."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from beta.reception_entry import validate_services
from scripts.advisor_sales_alignment import SOURCE, _check_opening, _topics, align_sales

BASELINE = (Path(__file__).resolve().parents[1] / 'private/advisor-validation-20261217'
            / 'integrated/n-24311311cd-93ca773468/candidate.json')


def test_sales_source_covers_switches_and_followup_assets():
    data = json.loads(SOURCE.read_bytes())
    assert len(data['topics']) == 21
    assert data['topics'].keys() == data['short_intro_slots'].keys()
    assert data['reviewed_products'].keys() == data['routes'].keys() == data['nights'].keys()
    assert all(b - a == 2 for a, b in data['nights'].values())
    assert data['opening_assets']['au-cn-a10']['en']['kind'] == 'landmark'
    assert all(set(row) == {'zh', 'en'} for row in data['opening_assets'].values())
    for rows in data['topics'].values():
        assert rows and len({row[0] for row in rows}) == len(rows)
        for _, when, angle, facts, *media in rows:
            assert when and angle and 1 <= len(facts) <= 3
            assert len(media) <= 1 and not set(media) - data['media'].keys()


def test_topics_require_current_product_both_directions_and_public_facts():
    product = {'id': 'tour', 'material_ids': ['pic'], 'facts': [
        {'id': 'tour-f1', 'audience': 'customer', 'status': 'approved'}]}
    assets = {'pic': {'entity_ids': ['tour']}}
    rows = [['lake', 'Guest wants a lakeside photo', 'Show the lake', ['f1'], 'photo']]
    media = {'photo': 'pic'}
    topic, = _topics(product, assets, rows, media)
    assert topic['material_ids'] == ['pic'] and topic['fact_ids'] == ['tour-f1']
    for replacement in [{}, {'pic': {'entity_ids': ['elsewhere']}}]:
        with pytest.raises(ValueError):
            _topics(product, replacement, rows, media)
    with pytest.raises(ValueError):
        _topics({**product, 'material_ids': []}, assets, rows, media)
    for changed in [{'status': 'retired'}, {'audience': 'internal'}, {'id': 'unrelated-f1'}]:
        facts = [{**product['facts'][0], **changed}]
        with pytest.raises(ValueError):
            _topics({**product, 'facts': facts}, assets, rows, media)


def test_changed_overview_image_or_missing_permission_requires_review():
    pack = {'product_id': 'tour', 'items': [
        {'reference_id': 'zh-map', 'image_role': 'overview', 'material_by_language': {'en': 'en-map'}}]}
    assets = {lang + '-map': {'sha256': lang, 'entity_ids': ['tour']} for lang in ('zh', 'en')}
    review = {lang: {'id': lang + '-map', 'sha256': lang} for lang in ('zh', 'en')}
    _check_opening(pack, assets, review)
    for override in ({'sha256': 'replaced'}, {'entity_ids': ['other']}):
        with pytest.raises(ValueError):
            _check_opening(pack, {**assets, 'en-map': {**assets['en-map'], **override}}, review)
    with pytest.raises(ValueError):
        _check_opening(pack, {'zh-map': assets['zh-map']}, review)


@pytest.fixture
def source_n():
    if not BASELINE.exists():
        pytest.skip('Requires the isolated N reference catalog')
    return json.loads(BASELINE.read_bytes())


def test_candidate_keeps_market_scope_prices_and_material_permissions(source_n):
    config, graph = source_n['config'], source_n['catalog']
    original = deepcopy(source_n)
    cfg, catalog = align_sales(config, graph)
    validate_services({'config': cfg, 'catalog': catalog})
    assert source_n == original
    for key in ('delivery_choices', 'direct_text_approvals', 'policy', 'tools', 'provider'):
        assert cfg[key] == config[key]
    for mode, settings in cfg['modes'].items():
        if mode != 'sales':
            assert settings == config['modes'][mode]
    assert cfg['modes']['sales']['markets']['tw']['source'] == SOURCE.name + '#taiwan'
    assert cfg['scoped_methods']['sales_contact']['instructions'].partition('Record actual channel choice')[2] == (
        config['scoped_methods']['sales_contact']['instructions'].partition('Record actual channel choice')[2])
    examples = {(r.get('market', ''), r['occasion']): r for r in cfg['advisor_examples']
                if r['mode'] == 'sales' and not r.get('product_ids')}
    assert not examples['', 'introduced']['includes_invitation']
    assert examples['tw', 'quoted']['includes_invitation']
    assert not examples['tw', 'local']['includes_invitation']
    for key in ('prices', 'financial_terms', 'materials'):
        assert catalog[key] == graph[key]
    for old, edited in zip(graph['entities'], catalog['entities'], strict=True):
        for before, after in zip(old['facts'], edited['facts'], strict=True):
            if before == after:
                continue
            assert before['key'] == 'introduction_copy'
            assert before['status'] == after['status'] == 'approved'
            assert after['evidence'][0]['source_id'] == SOURCE.name
            assert set(after['value']) == {'zh', 'en', 'by_mode'}
            assert set(after['value']['by_mode']) == {'au_chinese'}
    for old, new in zip(graph['introductions'], catalog['introductions'], strict=True):
        if old['status'] != 'approved':
            assert old == new
            continue
        assert old['items'] == new['items']
        if old['product_id'] in ('au-cn-p9', 'au-cn-p11'):
            assert new['version'] != old['version']
            assert [i['image_role'] for i in new['items'] if i['kind'] == 'material'][-2:] == ['stay', 'vehicle']


def test_changed_itinerary_requires_new_copy_review(source_n):
    product = next(p for p in source_n['catalog']['entities'] if p['id'] == 'au-cn-p9')
    next(f for f in product['facts'] if f['id'] == 'au-cn-p9-f4')['value'] = 'Changed route'
    with pytest.raises(ValueError, match='changed itinerary'):
        align_sales(source_n['config'], source_n['catalog'])
