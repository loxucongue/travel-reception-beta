"""Compile reviewed visual descriptions as a separate offline trial. No deployment."""
from pathlib import Path
import json
import sys
from unittest.mock import patch

from beta.catalog import Catalog
from beta.catalog_actions import read_call
from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.config import digest
from scripts.advisor_quality_cycle import ROOT, read, write, hashed, require
from scripts.lifecycle_claim_review import apply_claim_review

SOURCE = ROOT / 'seed/visual-review-20261218.json'


def build(base, review, blobs):
    require(base.get('trial_only') and base['digest']==review['base_digest']==digest(
        {k:v for k,v in base.items() if k!='digest'}), 'Review a matching trial first')
    graph = Catalog.model_validate(base['catalog'])
    ids = {m.id: m for m in graph.materials}
    rows = review['materials']
    require(len(rows)==len({v['id'] for v in rows})>0 and not review['groups'], 'Expected unique photos only')
    for row in rows:
        item = ids[row['id']]
        require(row['caption'].strip() and row['blob_sha256']==item.sha256 and
                hashed(blobs/item.sha256)==item.sha256, 'Reviewed image changed')
    updated, decisions = apply_claim_review(graph, review, source_id=SOURCE.name)
    cfg = base['config']
    with patch.dict('os.environ', MODEL_PROFILES=json.dumps({cfg['provider']:base['model_spec']}),
                    PAID_MODELS_ENABLED='false'):
        new = compile_catalog_release(cfg, updated, trial=True)
    release_tool_contracts(new)
    require(new['digest']!=base['digest'] and new['config']==cfg and new['model_spec']==base['model_spec'],
            'Configuration drift')
    for key, value in base['catalog'].items():
        if key!='materials':
            require(new['catalog'][key]==value, 'Outside caption review')
    for old, current in zip(graph.materials, updated.materials, strict=True):
        require(old.model_copy(update={'caption':current.caption,'evidence':current.evidence})==current,
                'Unexpected photo scope change')
    return new, decisions


def run(directory):
    review=read(SOURCE)
    new, decisions=build(read(directory/'candidate.json'),review,ROOT/'data/blobs')
    refs={x['id']:x['caption'] for x in review['materials']}
    hits=set()
    for route in new['catalog']['entities']:
        affected=set(route['material_ids']) & refs.keys()
        if route['kind']!='route' or not affected:
            continue
        for mode in new['config']['modes']:
            result=read_call(new,'read_catalog',dict(ids=[route['id']],dimensions=['materials']),mode=mode)
            if result['status']!='success':
                continue
            photos=result['items'][0].get('material_references',[])
            for photo in photos:
                if photo['id'] in refs:
                    require(photo['id'] in affected and photo['caption']==refs[photo['id']], 'Caption mismatch')
                    hits.add((route['id'],mode,photo['id']))
    require({row[2] for row in hits}==set(refs), 'No verified projection for a reviewed photo')
    out=directory.parent/('photo-review-'+new['digest'][:12])
    out.mkdir(exist_ok=False)
    write(out/'candidate.json',new)
    write(out/'review.json',dict(parent=review['base_digest'],digest=new['digest'],
        release_scope='trial_only', business_approved=False, review_sha256=hashed(SOURCE),
        inputs={x.name:hashed(x) for x in (Path(__file__),ROOT/'scripts/lifecycle_claim_review.py')},
        decisions=decisions, projections=sorted(hits)))
    print(out,len(decisions),len(hits))


if __name__=='__main__':
    run(Path(sys.argv[1]))
