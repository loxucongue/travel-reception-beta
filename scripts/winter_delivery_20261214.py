"""Local execution check for every bilingual package, without inference or channel access."""
from hashlib import sha256

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from beta.catalog_execution import CatalogExecutor
from beta.context import introduction_context
from beta.db import Base, Record, put
from scripts.harbin_catalog_20261213 import ROOT, WORK, read, write


def verify_delivery(trial):
    assert trial['trial_only']
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    routes = sorted(e['id'] for e in trial['catalog']['entities']
                    if e['kind']=='route' and e['status']=='approved')
    assets = {m['id']:m for m in trial['catalog']['materials']}
    images, checks = set(), []
    for route in routes:
        for language in ('zh','en'):
            mode = 'au_chinese' if route.startswith('au-cn-') else 'sales'
            sid = f'{route}-{language}'
            args = dict(ids=[route], kind='introduction', display_language=language)
            with sessions() as db:
                s = put(db, 'session', dict(release_id=trial['digest'],mode=mode), id=sid)
                db.commit()
                ex = CatalogExecutor(db,s,trial,s.revision)
                first = ex.execute('present',dict(args,introduction_limit=1),sid+'-start')
                assert not first['complete'] and first['next_item_index']==1, sid
                db.commit()
            with sessions() as db:
                s = db.get(Record,sid)
                ex = CatalogExecutor(db,s,trial,s.revision)
                rest = ex.execute('present',args,sid+'-rest')
                assert rest['start_item_index']==1 and rest['complete'], sid
                db.commit()
                assert ex.execute('present',args,sid+'-rest') == rest
                duplicate = ex.execute('present',args,sid+'-again')
                assert duplicate['already_presented'] and not duplicate['items'], sid
                assert len(introduction_context(db,sid)['recorded_introductions'])==2
                items = first['items'] + rest['items']
                assert len(items)==len(set(i['id'] for i in items))==rest['total_items']
                assert all(x['delivery_confirmed'] is False and x['product_id']==route for x in [first,rest])
                pictures = [i['material_id'] for i in items if i['kind']=='material']
                assert 3<=len(pictures)==len(set(pictures))<=4, sid
                for mid in pictures:
                    if mid not in images:
                        a = assets[mid]
                        assert a['status']=='approved' and sha256((ROOT/a['blob_path']).read_bytes()).hexdigest()==a['sha256']
                        images.add(mid)
                view = ex.execute('read_catalog',dict(ids=[route],detail_level='complete'),sid+'-details')
                assert view['status']=='success' and [i['id'] for i in view['items']]==[route]
                checks.append(dict(route=route,language=language,mode=mode,
                                   package=first['package_id'],images=pictures,items=len(items)))
    engine.dispose()
    return dict(digest=trial['digest'], products=len(routes), packages=len(checks),
                distinct_images=len(images), executions=checks)


if __name__=='__main__':
    result = verify_delivery(read(WORK/'trial.json'))
    write(WORK/('delivery-'+result['digest'][:12]+'.json'),result)
    print({k:v for k,v in result.items() if k!='executions'})
