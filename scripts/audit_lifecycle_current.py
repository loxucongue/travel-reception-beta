"""Recheck the current rehearsal catalogue; publish aggregates, not transcripts."""
import hashlib,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.lifecycle_catalog import lifecycle_catalog
from beta.catalog_service import CatalogService


def main():
    graph,manifest=lifecycle_catalog();service=CatalogService(graph,mode='sales')
    routes=[e for e in graph.entities if e.kind=='route']
    introductions=[{'route':e.id,**{k:v for k,v in service.introduce([e.id]).items()
                         if k in ('status','missing_items','package_version')},
                    'items':len(service.introduce([e.id]).get('items',[]))} for e in routes]
    assets=[]
    for m in graph.materials:
        if m.status!='approved':continue
        path=Path('private/material-blobs')/m.sha256
        assets.append({'id':m.id,'verified':path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==m.sha256})
    knowledge=[e for e in graph.entities if e.kind=='knowledge']
    report={'scope':'current engineering rehearsal candidate; not business or supplier approval',
        'catalogue_sha256':hashlib.sha256(graph.model_dump_json().encode()).hexdigest(),
        'base_source_sha256':manifest['source_sha256'],'routes':len(routes),
        'knowledge_entities':len(knowledge),'knowledge_facts':sum(len(e.facts) for e in knowledge),
        'operating_conditions':manifest['operating_conditions'],'introductions':introductions,
        'asset_count':len(assets),'verified_assets':sum(a['verified'] for a in assets),
        'missing_assets':[a['id'] for a in assets if not a['verified']],
        'prices_with_typed_conditions':sorted({p.product_id for p in graph.prices if p.eligibility and p.calculation}),
        'limits':manifest['limitations']}
    Path('docs/lifecycle-20261202/current-catalog-audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('operating_conditions','introductions')},ensure_ascii=False))


if __name__=='__main__':main()
