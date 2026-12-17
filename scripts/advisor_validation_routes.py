"""Verify every released route on the local business date. No contacts or providers."""
from collections import Counter
from datetime import date,timedelta
from hashlib import sha256
from html import escape
from pathlib import Path
from time import monotonic
import argparse, json

from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from beta.business_clock import frozen_business_time
from beta.catalog_execution import CatalogExecutor
from beta.catalog_release import release_tool_contracts
from beta.catalog_service import CatalogService
from beta.db import Base,put
from beta.domain import TripNeeds
from beta.scoped_rules import permission_denied
from scripts.advisor_quality_cycle import ROOT, require, read, digest, hashed
from scripts.advisor_validation_ledger import WORK
from scripts.audit_route_readiness import probe_price
from scripts.tibet_preview_20261216 import write_preview

DAY = date(2026,12,17)
HERE = WORK/'report'
MODES = {'sales':'中文销售','au_chinese':'澳洲中文','en_advisor':'英文顾问','platform':'原平台'}


def assets(g):
    out=Counter()
    for m in g['materials']:
        if m['status']!='approved':
            out[m['status']]+=1
            continue
        root=(ROOT/'data/blobs').resolve()
        path=(ROOT/m['blob_path']).resolve()
        require(path.parent==root and path.name==m['sha256'] and hashed(path)==m['sha256'],'Unexpected or changed blob')
        with Image.open(path) as img:
            img.verify()
        require(m['evidence'] and m['usage_permission']['state']=='known' and
                m['usage_permission']['value'] is True,'Check asset scope')
        out['checked']+=1
    return out


def introductions(snap):
    """Review all mode/language projections. Fail if an unavailable package leaks."""
    g=snap['catalog']
    routes={x['id']:x for x in g['entities'] if x['kind']=='route' and x['status']=='approved'}
    packs=[x for x in g['introductions'] if x['status']=='approved']
    require(sorted(p['product_id'] for p in packs)==sorted(routes),'One active presentation per route expected')
    require(set(snap['config']['modes'])==set(MODES),'Revisit mode expectations')
    report={}
    for mode in MODES:
        svc=CatalogService(g,today=DAY,mode=mode)
        for package in packs:
            pid=package['product_id']
            name=routes[pid]['names']['zh']
            item=report.setdefault(pid,dict(name=name,views={},text=0,images=0,receipts=[],prices=Counter()))
            for lang in ('zh','en'):
                key=mode+'/'+lang
                content=svc.introduce([pid],lang)
                if package['service_modes'] and mode not in package['service_modes']:
                    require(not content.get('items') and content['status']=='insufficient_data','Package out of scope')
                    item['views'][key]='outside'
                    continue
                require(content['status']=='success' and not permission_denied(snap,'present',[pid],mode),
                        f'Missing authorised presentation {pid}/{key}')
                items=content['items']
                require([r['id'] for r in items]==[r['id'] for r in package['items']] and
                        content['package_version']==package['version'] and content['package_id']==package['id'],
                        'Out of order or wrong version')
                text=[i for i in items if i['kind']=='text']
                images=[i for i in items if i['kind']=='material']
                require(text and images and len(text)+len(images)==len(items)
                        and all(i['value'].strip() and i.get('evidence') for i in text),'Missing content')
                index={m['id']:m for m in g['materials']}
                for i in images:
                    m=index[i['material_id']]
                    require(m['status']=='approved' and pid in m['entity_ids'],'Unverified route image')
                item['views'][key]=[i.get('material_id') or i['fact_id'] for i in items]
                item['text']=len(text)
                item['images']=len(images)
    return report


def receipts(snap,report):
    """Exercise the real executor on full and interrupted introductions, without a language model."""
    engine=create_engine('sqlite://')
    Base.metadata.create_all(engine)
    try:
        for pid,item in report.items():
            for mode,lang,partial in [('sales','zh',False),('au_chinese','en',True)]:
                key=mode+'/'+lang
                if item['views'][key]=='outside':
                    continue
                with Session(engine,expire_on_commit=False) as db:
                    trip=put(db,'trip',TripNeeds(customer_id='probe').model_dump(mode='json'))
                    session=put(db,'session',{'trip_id':trip.id,'mode':mode,'release_id':snap['digest']})
                    db.commit()
                    args=dict(kind='introduction',ids=[pid],display_language=lang)
                    if partial:
                        args['introduction_limit']=1
                    runner=CatalogExecutor(db,session,snap,session.revision)
                    def send(n):
                        return runner.execute('present',args,session.id+str(n))
                    displayed=send(1)
                    require(displayed['status']=='success' and send(1)==displayed,'Idempotency failure')
                    sequence=list(displayed['items'])
                    if partial:
                        require(not displayed['complete'] and len(sequence)==1,'Partial display not preserved')
                        session.revision+=1
                        db.commit()
                        require(send(2)['reason']=='conversation_superseded_or_handed_off','Stale action executed')
                        runner=CatalogExecutor(db,session,snap,session.revision)
                        args.pop('introduction_limit')
                        displayed=send(3)
                        require(displayed['start_item_index']==1,'Resumed at the wrong item')
                        sequence+=displayed['items']
                    require(displayed['complete'] and displayed['total_items']==len(sequence)
                            and not displayed.get('delivery_confirmed') and send(4)['already_presented'],
                            'Incorrect display receipt')
                    require([i.get('material_id') or i['fact_id'] for i in sequence]==item['views'][key],
                            'Content differs from the selected package')
                    item['receipts'].append(dict(mode=mode,language=lang,interrupted=partial,count=len(sequence)))
                    db.commit()
    finally:
        engine.dispose()


def pricing(snap,report):
    service=CatalogService(snap['catalog'],today=DAY,mode='sales')
    checked=[];rejects=Counter()
    for price in service.catalog.prices:
        proof=probe_price(service,price,DAY)
        require(proof['source_count']>0 and proof['result'] in
                ('calculated_fare','conditional_reference','customer_confirmation_required'),
                'Check availability of '+price.id)
        pid=price.product_id
        report[pid]['prices'][proof['result']]+=1
        checked.append(proof)
        q=proof['probe']
        if price.kind!='retail':
            continue
        def quote_ids(day=q['date'],party=q['party'],child=0,group=q['group_type']):
            return {f['offer_id'] for f in service.quote(pid,day,party,child,group)['offers']}
        checks={
            'after_end':quote_ids(day=(price.valid_until+timedelta(days=1)).isoformat()),
            'before_start':quote_ids(day=(price.valid_from-timedelta(days=1)).isoformat()),
            'above_party':quote_ids(party=price.party_max+1),
            'different_group':quote_ids(group='shared' if q['group_type']=='private' else 'private')}
        if price.children!='included':
            checks['child_price_unknown']=quote_ids(child=1)
        for reason,offers in checks.items():
            require(price.id not in offers,f'{price.id} leaking through {reason}')
            rejects[reason]+=1
    return dict(checked=checked,negative_tests=rejects)


def review(snap):
    require(snap['trial_only'] and digest({k:v for k,v in snap.items() if k!='digest'})==snap['digest'],
            'Refuse a live or altered release')
    release_tool_contracts(snap)
    with frozen_business_time(DAY.isoformat()+'T12:00:00+08:00'):
        report=introductions(snap)
        files=assets(snap['catalog'])
        prices=pricing(snap,report)
        receipts(snap,report)
        results=dict(digest=snap['digest'],day=DAY.isoformat(),material=files,routes=report,price=prices)
        HERE.mkdir(exist_ok=True)
        (HERE/'线路核验明细.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),'utf8')
        write_preview(snap,HERE/'线路图文预览.html',all_routes=True)
        return results


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('candidate',type=Path)
    args=p.parse_args()
    start=monotonic()
    result=review(read(args.candidate))
    print('Checked',len(result['routes']),result['material'],result['price']['negative_tests'],round(monotonic()-start,2))
