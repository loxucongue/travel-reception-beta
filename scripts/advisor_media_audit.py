"""Local integrity check of the entire isolated catalogue, without external image requests."""
from collections import Counter,defaultdict
from pathlib import Path
from copy import deepcopy

from PIL import Image

from beta.catalog_release import compile_catalog_release
from beta.catalog_service import CatalogService
from beta.readiness import valid_blob, Probe, inspect_catalog
from scripts.advisor_continuity_trial import candidate, WORK,write


def audit_files(materials,root):
    root=root.resolve()
    files=[]
    for m in materials:
        key=m['sha256']
        item=dict(id=m['id'],sha256=key,state=m['status'],mime=m['mime_type'],
                  integrity=valid_blob(root,key),decoded=None,mime_matches=None)
        if item['integrity'] and item['mime'].startswith('image/'):
            try:
                with Image.open(root/key) as picture:
                    picture.load()
                    item['actual_mime']=Image.MIME.get(picture.format)
                    item.update(decoded=True,size=picture.size,mime_matches=Image.MIME.get(picture.format)==item['mime'])
            except (Image.DecompressionBombError, OSError, ValueError, SyntaxError) as error:
                item.update(decoded=False,issue=type(error).__name__)
        files.append(item)
    return files


def main():
    cfg,data=candidate()
    original=compile_catalog_release(cfg,data,trial=True)
    root=Path(__file__).resolve().parents[1]/'data/blobs'
    before=audit_files(original['catalog']['materials'],root)
    out=WORK/'media-candidate'
    out.mkdir(parents=True,exist_ok=True)
    write(out/'before.json',dict(digest=original['digest'],files=before))
    corrected=deepcopy(data)
    changes={}
    by_id={m['id']:m for m in corrected['materials']}
    supported={'image/png','image/jpeg','image/webp','image/gif'}
    for f in before:
        if not f['integrity'] or f['decoded'] is False:
            raise ValueError('Cannot repair missing or unreadable asset '+f['id'])
        if f['mime_matches'] is False:
            if f['actual_mime'] not in supported or f['mime'] not in supported:
                raise ValueError('Unsupported format '+f['id'])
            changes[f['id']]=dict(old=f['mime'],new=f['actual_mime'],state=f['state'])
            by_id[f['id']]['mime_type']=f['actual_mime']
    release=compile_catalog_release(cfg,corrected,trial=True)
    files=audit_files(release['catalog']['materials'],root)
    issues=[f['id'] for f in files if not f['integrity'] or f['decoded']==False or f['mime_matches']==False]
    approved={m['id'] for m in files if m['state']=='approved'}
    modes={}
    linked=defaultdict(set)
    for mode in cfg['modes']:
        for language in ('en','zh'):
            params=Probe(mode=mode,language=language,as_of='2026-12-12',inspect_linked_media=True)
            check=inspect_catalog(release,params,root)
            baseline=inspect_catalog(original,params,root)
            if baseline['rows']!=check['rows'] or check['invalid_blobs']:
                raise ValueError('Projection changed or unavailable: '+mode+' '+language)
        service=CatalogService(release['catalog'],params.as_of,mode)
        for e in service.entities.values():
            for m in e['material_references']:
                linked[m['id']].add(e['kind'])
        intro=set()
        direct=set()
        routes={}
        for row in check['rows']:
            ids={i['id'] for i in row.get('linked_media',[])}
            package={i['material_id'] for i in row.get('items',[]) if i.get('material_id')}
            direct.update(ids)
            intro.update(package)
            routes[row['id']]=dict(package=sorted(package),other=sorted(ids-package),
                                   themes=len(row.get('themes',[])),destinations=row.get('destinations',{}))
        if (direct|intro)-approved or set(linked)-approved:
            raise ValueError('Unexpected unpublished asset in a public projection')
        modes[mode]=dict(intro=len(intro),direct=len(direct),extra=len(direct-intro),
                         invalid=check['invalid_blobs'],routes=routes)
    stats=dict(states=dict(Counter(f['state'] for f in files)),issues=issues,
               distinct=len({m['sha256'] for m in files}),decoded=sum(f['decoded'] is True for f in files),
               linked=len(linked),approved_unlinked=sorted(approved-set(linked)),
               link_types=dict(Counter('+'.join(sorted(v)) for v in linked.values())))
    write(out/'report.json',dict(digest=release['digest'],base=original['digest'],changes=changes,modes=modes,stats=stats,files=files,
          scope='Byte integrity, decoding, MIME and catalogue references only. No semantic or production approval.'))
    print({**stats,'approved_unlinked':len(stats['approved_unlinked']),'issues':len(issues)})
    for mode,item in modes.items():
        print(mode,{k:v for k,v in item.items() if k!='routes'})
    if issues or any(m['invalid'] for m in modes.values()):
        raise ValueError('Inspect file-level issues')
    write(out/'configuration.json',cfg)
    write(out/'catalog.json',corrected)
    print(original['digest'],release['digest'],len(changes))


if __name__=='__main__':
    main()
