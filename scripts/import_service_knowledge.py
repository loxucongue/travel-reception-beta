"""Create a review-only catalogue from preserved public-knowledge evidence.

Does not approve, merge into a published release or import legacy instructions.
"""
import hashlib
import json
from pathlib import Path

from beta.catalog import Catalog, CatalogFact, Entity


def build_candidate(root: Path):
    review = json.loads((root / 'docs/tibet-stage1/global-knowledge-review.json').read_text(encoding='utf-8'))
    source = root / review['source_file']
    if hashlib.sha256(source.read_bytes()).hexdigest() != review['sha256']:
        raise ValueError('Public knowledge source changed; re-extract and review first')
    raw = json.loads(source.read_text(encoding='utf-8'))
    entities = []
    for item in review['items']:
        value = raw
        for part in item['source_pointer'].strip('/').split('/'):
            value = value[int(part)] if isinstance(value, list) else value[part]
        if value['text'] != item['value']:
            raise ValueError(f"Source mismatch: {item['id']}")
        evidence = dict(source_id=f"global-knowledge:{review['source_id']}:{review['revision_id']}",
                        pointer=item['source_pointer'] + '/text', quote=item['value'],
                        sha256=review['sha256'], source_kind='legacy_release')
        entities.append(Entity(id='knowledge-' + item['id'].replace(':', '-'), kind='knowledge',
            names={'zh': item['module'] + ' · ' + str(int(item['id'].rsplit(':', 1)[1]) + 1)},
            source_version=str(review['revision_id']),
            evidence=[evidence], facts=[CatalogFact(id=item['id'], key='service_information',
                value=item['value'], evidence=[evidence], audience='customer', status='imported')],
            status='imported'))
    return Catalog(entities=entities)


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    candidate = build_candidate(root)
    target = root / 'seed/tibet-v2/service-knowledge-candidate.json'
    target.write_text(candidate.model_dump_json(indent=2), encoding='utf-8')
    print(f'{len(candidate.entities)} pending knowledge entries; no release changed')
