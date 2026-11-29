"""Offline source-integrity audit. A match is not business approval."""
import hashlib
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
ROOT = Path(__file__).resolve().parents[1]


def pointer(document, location):
    value = document
    if not location:
        return value
    if not location.startswith('/'):
        raise ValueError('Invalid JSON pointer')
    for token in location[1:].split('/'):
        token = token.replace('~1', '/').replace('~0', '~')
        value = value[int(token)] if isinstance(value, list) else value[token]
    return value


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values(): yield from strings(child)
    elif isinstance(value, list):
        for child in value: yield from strings(child)


def verify(evidence, source_root, excerpt):
    if evidence.get('pointer','').startswith('image:'):
        return {'status':'visual_review_required','sha256':evidence.get('sha256',''),
                'pointer':evidence['pointer']}
    root = source_root.resolve()
    path = (root / evidence['source_id']).resolve()
    if not path.is_relative_to(root):
        return {'status':'invalid_source_path'}
    if not path.is_file():
        return {'status':'source_missing'}
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if not evidence.get('sha256') or sha != evidence['sha256']:
        return {'status':'hash_mismatch','actual_sha256':sha}
    try:
        located = pointer(json.loads(raw.decode('utf-8-sig')), evidence.get('pointer',''))
    except (ValueError, KeyError, IndexError, TypeError):
        return {'status':'pointer_unresolved'}
    excerpts=excerpt if isinstance(excerpt,list) else [excerpt]
    if not excerpts or any(not isinstance(item,str) or not item.strip() or not any(item in text for text in strings(located)) for item in excerpts):
        return {'status':'excerpt_not_found'}
    return {'status':'source_verified','sha256':sha,'pointer':evidence.get('pointer','')}


def audit(graph, source_root):
    rows=[]
    for entity in graph['entities']:
        for fact in entity['facts']:
            evidence = [verify(item,source_root,fact['value']) for item in fact['evidence']]
            rows.append({'entity_id':entity['id'],'fact_id':fact['id'], 'value':fact['value'],
                'evidence':evidence, 'verified':bool(evidence) and all(e['status']=='source_verified' for e in evidence)})
    return {'scope':'Tibet extracted fact excerpts only', 'business_approval':False,
            'facts':len(rows),'verified':sum(r['verified'] for r in rows),'rows':rows}


if __name__=='__main__':
    graph=json.loads((ROOT/'seed/tibet-v2/catalog.json').read_text(encoding='utf8'))
    report=audit(graph,ROOT/'seed/legacy')
    (ROOT/'docs/tibet-stage1/evidence-audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k!='rows'}))
