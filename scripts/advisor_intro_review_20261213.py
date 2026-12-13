"""Render the actual rehearsal receipts, with separate illustrative closing questions."""
import json
from pathlib import Path
from hashlib import sha256
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from beta.catalog_execution import CatalogExecutor
from beta.context import introduction_context
from beta.db import Base, Record, put
from beta.domain import TripNeeds
from scripts.advisor_intro_20261213 import BASE, ROOT, build, read


def execute(trial, packages):
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    book, assets = {}, {}
    by_id = {e['id']:e for e in trial['catalog']['entities']}
    by_media = {m['id']:m for m in trial['catalog']['materials']}
    n=0
    for rid, variants in packages.items():
        book[rid] = dict(name=next(iter(by_id[rid]['names'].values())),views={})
        for slot,pairs in variants.items():
            mode,lang=slot.split('/')
            with Session(engine) as db:
                trip = put(db,'trip',TripNeeds(customer_id='offline').model_dump(mode='json'))
                session = put(db,'session',dict(trip_id=trip.id, release_id=trial['digest'],mode=mode))
                db.commit()
                sid=session.id
                call = CatalogExecutor(db,session,trial,session.revision)
                args = dict(kind='introduction',ids=[rid],display_language=lang)
                first=call.execute('present',args,'first-'+sid)
                if not first.get('complete') or first['delivery_confirmed']:
                    raise ValueError((rid, slot, first.get('status')))
                db.commit()
            with Session(engine) as db:
                session=db.get(Record,sid)
                duplicate=CatalogExecutor(db,session,trial,session.revision).execute('present',args,'again-'+sid)
                saved=db.scalars(select(Record).where(Record.owner==sid,Record.kind=='presentation')).one()
                history=introduction_context(db,sid)['recorded_introductions']
                if not (duplicate.get('already_presented') and len(history)==1
                        and history[0]['complete'] and history[0]['id']==saved.id
                        and saved.payload['items']==first['items']):
                    raise ValueError('Duplicate or missing receipt')
                rows=[]
                items=saved.payload['items']
                for photo,text in zip(items[::2],items[1::2]):
                    mid=photo['material_id']
                    if mid not in assets:
                        m=by_media[mid]
                        path=(ROOT/m['blob_path']).resolve()
                        if not path.is_relative_to((ROOT/'data/blobs').resolve()) or sha256(path.read_bytes()).hexdigest()!=m['sha256']:
                            raise ValueError('Unexpected file')
                        assets[mid]=path.as_uri()
                    rows.append([mid,text['value']])
                if rows!=pairs:
                    raise ValueError('Display differs from preview')
                book[rid]['views'][slot]=rows
                n+=1
    engine.dispose()
    return dict(book=book,assets=assets,count=n,digest=trial['digest'])


def main():
    _,trial=build()
    folder=BASE/'opening-candidates'/trial['digest']
    data=execute(trial,read(folder/'packages.json'))
    page=Path(__file__).with_name('advisor_intro_review_20261213.html').read_text('utf8')
    out=BASE/'线路图文演练.html'
    out.write_text(page.replace('/*PAYLOAD*/',json.dumps(data,ensure_ascii=False).replace('<',r'\u003c')),'utf8')
    print(data['count'],'sessions with committed previews and duplicate checks',len(data['assets']),'assets')


if __name__=='__main__':
    main()
