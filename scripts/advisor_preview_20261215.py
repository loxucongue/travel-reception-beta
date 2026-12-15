"""Render the real, isolated introduction executor output. No model or live session."""
import hashlib
import json
from pathlib import Path
from collections import Counter

from beta.catalog_execution import CatalogExecutor
from beta.db import Base, Record, factory, put
from beta.domain import TripNeeds
from beta.readiness import Probe, inspect_catalog
from scripts.advisor_comparison_20261215 import PARENT, ROOT, WORK, read
from beta.config import digest


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def exercise(sessions, snapshot, row, probe):
    with sessions() as db:
        trip=put(db,'trip',TripNeeds(customer_id='demo').model_dump(mode='json'))
        session=put(db,'session',dict(trip_id=trip.id,release_id=snapshot['digest'],mode=probe.mode))
        sid=session.id
        put(db,'message',dict(role='user',content='Show me this route.'),owner=sid)
        db.commit()
    args=dict(kind='introduction',ids=[row['id']],display_language=probe.language)
    def run(n,**kw):
        with sessions() as db:
            session=db.get(Record,sid)
            result=CatalogExecutor(db,session,snapshot,session.revision).execute('present',{**args,**kw},f'{sid}_{n}')
            db.commit()
            return result
    first=run(1,introduction_limit=2)
    if row['intro']=='scope':
        require(first['status']!='success' and not first.get('items'),row['id'])
        return
    require(first.get('next_item_index')==2 and not first['complete'],(row['id'],str(first)[:180]))
    require(first==run(1,introduction_limit=2),'Call replay mismatch')
    second=run(2)
    require(second['start_item_index']==2 and second['complete'] and
            not first['delivery_confirmed'] and not second['delivery_confirmed'],row['id'])
    require(first['items']+second['items']==row['items'],'Unexpected presentation order')
    last=run(3)
    require(last['already_presented'] and not last['items'],'Repeated introduction')


def check():
    baseline=read(PARENT/'candidate.json')
    trial=read(WORK/'trial/candidate.json')
    for snap in [baseline,trial]:
        require(snap['trial_only'] and digest({k:v for k,v in snap.items() if k!='digest'})==snap['digest'],'snapshot')
    for key in ('prices','financial_terms','materials','rules'):
        require(baseline['catalog'][key]==trial['catalog'][key],key)
    materials={m['id']:m for m in trial['catalog']['materials']}
    engine,sessions=factory('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    verified=set()
    data={}
    counts=Counter()
    additions=set()
    updated=set()
    for mode in trial['config']['modes']:
        for language in ('zh','en'):
            probe=Probe(mode=mode,language=language,as_of='2026-12-15')
            def rows(snap):
                return {r['id']:r for r in inspect_catalog(snap,probe,Path('data/blobs'))['rows']}
            before=rows(baseline)
            after=rows(trial)
            require(before.keys()==after.keys() and len(after)==21,'Product list')
            bucket=data[f'{mode}/{language}']={}
            for rid,row in after.items():
                state=row['intro']
                require(before[rid]['intro']==state and state in ('scope','available'),(rid,state))
                counts[state]+=1
                exercise(sessions,trial,row,probe)
                if state=='scope':
                    continue
                old=before[rid]['items']
                prev={i['id'] for i in old}
                require([i for i in row['items'] if i['id'] in prev]==old,rid)
                output=[]
                for item in row['items']:
                    if item['kind']=='material':
                        m=materials[item['material_id']]
                        sha=m['sha256']
                        ext={'image/jpeg':'jpg','image/png':'png'}[m['mime_type']]
                        path=Path('线路图库')/f'{sha}.{ext}'
                        if sha not in verified:
                            for file in (ROOT/path,Path(m['blob_path'])):
                                require(hashlib.sha256(file.read_bytes()).hexdigest()==sha,file)
                            verified.add(sha)
                        output.append(dict(photo=path.as_posix()))
                    else:
                        added=item['id'] not in prev
                        require(item['value'] and item['evidence'],item['id'])
                        if added:
                            require(len(item['evidence'])>1 and item['evidence'][-1]['source_kind']=='operator_review',rid)
                            additions.add(item['id'])
                            updated.add(rid)
                        output.append(dict(text=item['value'],added=added))
                bucket[rid]=dict(name=row['name'],items=output)
            print(mode,language,len(bucket),flush=True)
    require(len(updated)==20 and len(additions)==26,'Scope drift')
    results=dict(counts,changed=len(updated),added=len(additions),unique_files=len(verified),candidate=trial['digest'])
    write_report(data,results)
    print(results)


def write_report(data,results):
    rows=read(PARENT/'D/1674-B-1.json')['dialogue'][9:12]
    samples=[dict(guest=r['input'],before=r['output']) for r in rows]
    payload=json.dumps(dict(routes=data,samples=samples),ensure_ascii=False).replace('<','\\u003c')
    template=Path(__file__).with_suffix('.html').read_text('utf8')
    (ROOT/'顾问接待对照.html').write_text(template.replace('__DATA__',payload),encoding='utf8')
    (WORK/'pack-check.json').write_text(json.dumps(results,indent=2),encoding='utf8')


if __name__=='__main__':
    check()
