"""Build a pending-review graph only from validated original-document citations."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from beta.catalog import Catalog,Entity,CatalogFact

ROOT=Path(__file__).resolve().parents[1]


def key(*parts): return hashlib.sha256('\x00'.join(parts).encode()).hexdigest()[:24]


def build(manifest, batches):
    originals={s['source_id']:s for s in manifest['originals']}
    objects={}; reviews=[]; sections=[]; covered=set()
    for batch in batches:
        source=originals[batch['source_id']]
        if batch['source_sha256']!=source['sha256']: raise ValueError('Original fingerprint mismatch')
        document=json.loads(Path(source['extracted_path']).read_text(encoding='utf8'))
        pointers={p['pointer']:p['text'] for p in document['segments']}
        evidence_base={'source_id':source['source_id'],'source_kind':'business_document','sha256':source['sha256']}
        for item in batch['result']['objects']:
            for fact in item['facts']:
                pointer,offset=fact['pointer'].rsplit('/chars/',1)
                text=pointers.get(pointer,'')[int(offset):int(offset)+5000]
                if not fact['quote'].strip() or fact['quote'] not in text: raise ValueError('Source changed or invalid citation')
            if item['kind'] in ('condition','method','marketing'):
                sections.append({'source_id':source['source_id'],'supplier_hint':source['supplier_folder'],**item,'status':'imported'})
                continue
            canonical='entity-'+key(source['sha256'],item['kind'],item['local_name'])
            evidence=[{**evidence_base,'pointer':f['pointer'],'quote':f['quote']} for f in item['facts']]
            if not evidence:
                reviews.append({'source_id':source['source_id'],'object':item['local_name'],'reason':'object has no verifiable evidence'});continue
            if canonical not in objects:
                objects[canonical]=Entity(id=canonical,kind=item['kind'],names={'zh':item['local_name']},
                    supplier_id='supplier-hint-'+key(source['supplier_folder']),source_version=source['sha256'],
                    evidence=evidence,status='imported')
            entity=objects[canonical]
            for fact in item['facts']:
                fid='fact-'+key(source['sha256'],fact['pointer'],fact['quote'])
                if any(f.id==fid for f in entity.facts):continue
                # Model labels are suggestions, not authority to expose internal supplier text.
                entity.facts.append(CatalogFact(id=fid,key=fact['key'],value=fact['value'],
                    evidence=[{**evidence_base,'pointer':fact['pointer'],'quote':fact['quote']}],
                    audience='internal',status='imported',scope={'supplier_ids':[entity.supplier_id],'product_ids':[canonical]}))
                sections.append({'source_id':source['source_id'],'entity_id':canonical,'fact_id':fid,
                    'proposed_audience':fact['audience'],'category':fact['category'],'status':'review_required'})
            if item['parent_name']:
                reviews.append({'source_id':source['source_id'],'entity_id':canonical,
                                'parent_name':item['parent_name'],'reason':'parent relation pending source-aware review'})
        covered.add(source['source_id'])
        reviews.extend({'source_id':source['source_id'],**r} for r in batch['result']['review'])
    for source_id in originals:
        if source_id not in covered:reviews.append({'source_id':source_id,'reason':'original extracted; semantic decomposition not completed'})
    graph=Catalog(entities=list(objects.values()))
    return graph,{'entities_by_kind':dict(Counter(e.kind for e in graph.entities)),
        'originals':len(originals),'originals_with_some_structured_output':len(covered),
        'sections_and_classifications':sections,'review_items':reviews,'business_approved':False}


if __name__=='__main__':
    root=ROOT/'private/xinjiang-v2'
    manifest=json.loads((root/'manifest.json').read_text(encoding='utf8'))
    batches=[json.loads(p.read_text(encoding='utf8')) for p in sorted((root/'structured-v2').glob('*.json')) if '.failed.' not in p.name]
    graph,report=build(manifest,batches)
    (root/'catalog-candidate.json').write_text(graph.model_dump_json(indent=2),encoding='utf8')
    (root/'catalog-review.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:report[k] for k in ('entities_by_kind','originals','originals_with_some_structured_output')}))
