"""Validate blobs and prepare a publishable data package without promoting it."""
from copy import deepcopy
from datetime import date
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,read,write,configure
from beta.catalog import Catalog,customer_catalog
from beta.catalog_release import compile_catalog_release


def main():
    configure(26);source=OUT/'candidate-v4';cfg=read(source/'configuration.json');before=read(source/'catalog.json')
    graph=deepcopy(before);id='m-ad2072580e8168fd305a2c42'
    item=next(m for m in graph['materials'] if m['id']==id)
    assert item['status']=='conflict' and not item['entity_ids']
    assert all(id not in e['material_ids'] for e in graph['entities'])
    assert all(id not in json.dumps(p) for p in graph['introductions'])
    item['status']='retired'
    checks={}
    for mode in cfg['modes']:
        for day in (date(2026,11,20),date(2026,12,10),date(2027,3,20)):
            old=customer_catalog(Catalog.model_validate(before),day,mode)
            new=customer_catalog(Catalog.model_validate(graph),day,mode)
            assert old==new,'Retirement must not change customer-visible data'
            checks[f'{mode}:{day}']=hashlib.sha256(json.dumps(new,sort_keys=True).encode()).hexdigest()
    snapshot=compile_catalog_release(cfg,graph,trial=False)
    blobs=[]
    for m in graph['materials']:
        if m['status']!='approved':continue
        path=(ROOT/m['blob_path']).resolve()
        assert path.is_relative_to(ROOT/'data/blobs')
        assert path.is_file(),f'Missing blob {m["id"]}'
        actual=hashlib.sha256(path.read_bytes()).hexdigest()
        assert actual==m['sha256'],f'Blob changed {m["id"]}'
        blobs.append({'id':m['id'],'sha256':actual,'bytes':path.stat().st_size})
    target=OUT/'publishable-v4';target.mkdir(exist_ok=True)
    write(target/'catalog.json',graph);write(target/'configuration.json',cfg)
    report={'scope':'Data validation only, no release promotion or effect approval','source':'candidate-v4',
        'digest':snapshot['digest'],'retired_unused_material':id,'original':next(m for m in before['materials'] if m['id']==id),
        'reason':'Conflicting location captions; no verified resolution. Retired rather than guessing.',
        'customer_projection_equivalence':checks,'validated_approved_blobs':blobs,
        'counts':{k:len(v) for k,v in graph.items() if isinstance(v,list)}}
    write(target/'preflight.json',report)
    print(json.dumps({'schema':'publishable','effect':'not_yet_approved','approved_blobs':len(blobs),
        'counts':report['counts'],'customer_projection_checks':len(checks)}))


if __name__=='__main__':main()
