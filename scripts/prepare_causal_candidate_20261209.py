"""Evidence-backed image relationship correction, isolated from paid A/B data.

Two supplied filenames assign the same visible garden/building to different
places. Keep both originals; withdraw the canonical image's precise location
uses instead of guessing a new caption or silently replacing the source.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import argparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from beta.catalog import Catalog
from beta.catalog_service import CatalogService


def prepare():
    source = ROOT / 'private/quality-evidence-20261209/candidate-l'
    out = ROOT / 'private/causal-20261209/candidate-source-corrected'
    if out.exists() and any(out.iterdir()):
        raise ValueError('Do not overwrite an existing candidate')
    out.mkdir(exist_ok=True)
    graph = json.loads((source / 'catalog.json').read_text('utf8'))
    config = json.loads((source / 'configuration.json').read_text('utf8'))
    ids = ['m-ad2072580e8168fd305a2c42', 'm-7554a3d4d5deca2dfc955049']
    originals = [deepcopy(m) for m in graph['materials'] if m['id'] in ids]
    assert len(originals) == 2
    for m in originals:
        assert hashlib.sha256((ROOT / m['blob_path']).read_bytes()).hexdigest() == m['sha256']
    canonical = next(m for m in graph['materials'] if m['id'] == ids[0])
    canonical['status'] = 'conflict'
    canonical['entity_ids'] = []
    canonical['caption'] = '来源地点冲突：同画面分别标为拙政园和胡雪岩故居；未确认前不作为具体景点配图。'
    canonical['evidence'] = [e for m in originals for e in m['evidence']]
    affected = []
    for entity in graph['entities']:
        if ids[0] in entity['material_ids']:
            affected.append({'entity_id': entity['id'], 'removed_material_id': ids[0]})
            entity['material_ids'].remove(ids[0])
    for package in graph['introductions']:
        removed = [i for i in package['items'] if i['kind'] == 'material' and i['reference_id'] == ids[0]]
        if removed:
            affected.append({'introduction_id': package['id'], 'removed_items': removed})
            package['items'] = [i for i in package['items'] if i not in removed]
            package['version'] += '-source-conflict-20261209'
    graph = Catalog.model_validate(graph).model_dump(mode='json')
    service = CatalogService(graph)
    assert all(ids[0] not in entity['material_ids'] for entity in service.entities.values())
    for package in graph['introductions']:
        assert not any(i['kind'] == 'material' and i['reference_id'] == ids[0] for i in package['items'])
    config['name'] = '事实保留与素材来源纠正 · 未通过回复质量验收'
    report = {'scope': 'Delegated development review only; no default switch or production publication',
        'source_catalog_sha256': hashlib.sha256((source / 'catalog.json').read_bytes()).hexdigest(),
        'evidence': 'Local supplied HTML R-7 asks for SH-13-2 胡雪岩故居. Archive SH-13-2 and canonical ZJ3 拙政園 visibly depict the same building and composition; the source labels conflict. Visual similarity does not establish either location.',
        'original_materials': originals, 'changes': affected,
        'preserved': 'Original files and retired aliases remain. No destination inferred from architecture. 德壽宮 and other independently sourced images remain available.',
        'verification': {'schema_valid': True, 'conflicted_material_hidden': True, 'introduction_references_removed': True}}
    for name, value in [('catalog.json', graph), ('configuration.json', config), ('source-review.json', report)]:
        (out / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), 'utf8')
    print(json.dumps({'output': str(out), 'affected_records': len(affected), 'verification': report['verification']}, ensure_ascii=False))


def qualify():
    source = ROOT / 'private/causal-20261209/candidate-source-corrected'
    out = source.parent / 'candidate-qualified'
    out.mkdir(exist_ok=False)
    graph = json.loads((source / 'catalog.json').read_text('utf8'))
    route = next(e for e in graph['entities'] if e['id'] == 'jiangnan-5d')
    parents = ['jiangnan-5d-f1', 'jiangnan-5d-f14']
    qualifier = 'jiangnan-5d-accommodation-description'
    for fact in route['facts']:
        if fact['id'] in parents: fact['qualifier_fact_ids'] = [qualifier]
    graph = Catalog.model_validate(graph).model_dump(mode='json')
    record = CatalogService(graph).read(['jiangnan-5d'], ['included'])['items'][0]['facts'][0]
    assert record['qualifying_facts'][0]['value']['rating_authority'] == {'state':'unknown'}
    review = {'parent_fact_ids':parents, 'qualifier_fact_id':qualifier,
        'reason':'Included and introduced accommodation share the existing sourced rating qualification; no new product fact or supplier claim.',
        'source_catalog_sha256':hashlib.sha256((source / 'catalog.json').read_bytes()).hexdigest()}
    for name, value in [('catalog.json',graph), ('configuration.json',json.loads((source/'configuration.json').read_text('utf8'))), ('qualification-review.json',review)]:
        (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),'utf8')
    print(out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['sources','qualify'], nargs='?', default='sources')
    if parser.parse_args().action == 'qualify': qualify()
    else: prepare()
