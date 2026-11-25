"""Build portable metadata; only verified local blobs are marked available."""
import hashlib,json,mimetypes,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from beta.domain import Material,Evidence

def build(manifest, catalog, blob_root):
    result=[]
    for m in manifest:
        sha=m.get('sha256','');path=Path(blob_root)/sha if sha else None
        available=bool(path and path.is_file() and path.stat().st_size==m.get('bytes') and hashlib.sha256(path.read_bytes()).hexdigest()==sha)
        meta=m.get('metadata',{})
        routes=sorted({r['id'] for r in catalog['routes'] if m['id'] in r['material_ids']}|set(meta.get('route_variants',[])))
        result.append(Material(id=m['id'],title=m.get('title',m['id']),
            mime_type=mimetypes.guess_type('asset'+m.get('suffix',''))[0] or 'application/octet-stream',
            sha256=sha,bytes=m.get('bytes',0),blob_path=sha,route_ids=routes,
            description=meta.get('what_it_shows',''),available=available,
            evidence=[Evidence(source_id='material_assets:'+str(m.get('source_asset_id','missing')),
                pointer='knowledge_version:'+str(m.get('source_version_id','')),sha256=sha,
                quote=meta.get('source_ref',meta.get('source_filename','')),source_kind='legacy_release')]).model_dump(mode='json'))
    return result

if __name__=='__main__':
    items=build(json.loads(Path('private/material-export-manifest.json').read_text(encoding='utf8')),
        json.loads(Path('seed/catalog.json').read_text(encoding='utf8')),'private/material-blobs')
    Path('seed/materials.json').write_text(json.dumps(items,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'references':len(items),'available':sum(m['available'] for m in items),'unique_blobs':len({m['sha256'] for m in items})}))
