"""Check a guided trial against the parent catalogue, using only local SQLite.

Run from the repository: python -B -m scripts.verify_guided_quotes <frozen directory>
The parent input is the original candidate.json, never its recorded results.
"""
import argparse
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT/'private/reception-alignment-20261218/7eb88f1433c9-17b9f64ab714-2c2d667c'
AS_OF = date(2026, 12, 18)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def hashed(path):
    return sha256(path.read_bytes()).hexdigest()


def tariff_tables(snapshot):
    groups = defaultdict(list)
    references = defaultdict(list)
    routes = [e['id'] for e in snapshot['catalog']['entities']
              if e['kind']=='route' and e['status']=='approved']
    for row in snapshot['catalog']['prices']:
        if row['status']!='approved' or row['audience']!='customer':
            continue
        if row['kind']=='retail':
            key = tuple(row[k] for k in ('product_id','group_type','valid_from','valid_until'))
            groups[key].append(row)
        elif row['kind']=='reference':
            references[row['product_id']].append(row)
    return routes, groups, references


def cases(key, prices):
    """Pick the first common eligible departure and calculate expected amounts independently."""
    pid, group, start, end = key
    sizes = [4,5,6] if group=='private' else [1,2,3,4,5,6]
    rules = [p['eligibility'] for p in prices]
    require(all(rule['status']=='approved' for rule in rules), 'Unapproved eligibility')
    day = date.fromisoformat(start)
    last = date.fromisoformat(end)
    while day<=last:
        if all((not rule['weekdays'] or day.weekday() in rule['weekdays'])
               and day.isoformat() not in rule['excluded_dates']
               and (day-AS_OF).days>=rule['minimum_notice_days'] for rule in rules):
            break
        day += timedelta(days=1)
    require(day<=last, 'No common qualifying departure')
    expected = {}
    for n in sizes:
        matching = [p for p in prices if p['party_min']<=n<=p['party_max']]
        require(len(matching)<=1, f'Ambiguous tariff for {n}')
        if matching:
            expected[n] = matching[0]
    require(sizes[0] in expected and {p['id'] for p in expected.values()}=={p['id'] for p in prices},
            'Headcount examples do not cover the entire source tariff')
    require(all(p['unit']=='person' and p['currency']=='CNY' and p['eligibility']['minimum_notice_days']==45
                for p in prices), 'Recheck currency, unit or notice rule')
    return dict(product_id=pid,group_type=group,departure=day.isoformat(),compare_party_sizes=sizes), expected


def render(engine, snapshot, query, mode, language, script=None, *, repeat=False):
    from beta.advisor_wire import TurnEvidence
    from beta.catalog_execution import CatalogExecutor
    from beta.db import Record, put
    from beta.domain import TripNeeds
    from beta.evidence_projection import compact_tool_history
    from beta.presentation_context import model_tool_result

    with Session(engine) as db:
        trip = put(db,'trip',TripNeeds(customer_id='synthetic').model_dump(mode='json'))
        session = put(db,'session',dict(trip_id=trip.id, release_id=snapshot['digest'], mode=mode))
        put(db,'message',dict(role='user',content='How do adult rates compare?'),owner=session.id)
        execute = CatalogExecutor(db,session,snapshot,session.revision).execute
        result = execute('quote',query,'price')
        comparison = result['party_comparison']
        view = model_tool_result('quote',query,result,snapshot=snapshot,mode=mode)
        projected = TurnEvidence().project('quote',view,query)
        wire = compact_tool_history([{'role':'tool','content':json.dumps(projected,ensure_ascii=False)}])[0]['content']
        require('party_comparison' in wire and 'unknown_counts' in wire, 'Missing projected party scope')
        if comparison.get('rows'):
            require('difference_per_adult' in wire and all(r['amount'] in wire for r in comparison['rows']),
                    'Missing amounts or differences on model wire')
        args = dict(kind='reply',ids=[query['product_id']],quote_source_id=result['quote_record_id'],
                    display_language=language)
        if script:
            args['chinese_script'] = script
        reply = execute('present',args,'display')
        require(reply.get('turn_complete') and reply.get('delivery_confirmed') is False,
                f'Presentation failed or not isolated: {reply.get("reason")}')
        msg = db.get(Record,reply['message_id']).payload
        card = db.get(Record,reply['presentation_id']).payload
        text = msg['content']
        require(card['quotation']['party_comparison']==comparison and card['product_id']==query['product_id']
                and msg['source_receipt']['presentation_id']==reply['presentation_id'], 'Wrong quote card')
        require(not card['delivery_confirmed'] and not comparison.get('availability_confirmed')
                and not result.get('customer_total_computed'), 'Booking, delivery or total asserted')
        require(all(trip.payload[k]['state']=='unknown' for k in ('party_size','composition')),
                'Examples were saved as customer facts')
        if comparison.get('rows') and script!='Hans':
            require(view['automatic_text_preview'][language]==text, 'Preview differs from the final response')
        if repeat:
            reordered = dict(query, compare_party_sizes=query['compare_party_sizes'][::-1])
            repeated = execute('quote',reordered,'second')
            again = execute('present',dict(args,quote_source_id=repeated['quote_record_id']),'redisplay')
            require(again.get('already_presented') and again['presentation_id']==reply['presentation_id'],
                    'Changing input order repeated the price')
            cards = db.scalars(select(Record).where(Record.owner==session.id,Record.kind=='presentation')).all()
            require(len(cards)==1, 'Duplicate card was persisted')
        return result, text  # Closing this session rolls back all synthetic records.


def inspect_group(engine, snapshot, service, key, prices, item):
    from beta.catalog_service import CatalogService
    query, expected = cases(key, prices)
    pid, group, start, end = key
    day = date.fromisoformat(query['departure'])
    sizes = query['compare_party_sizes']
    missing = sorted(set(sizes)-expected.keys())
    item.update(departure=query['departure'],sizes=sizes,unpriced_sizes=missing)
    base = Decimal(expected[sizes[0]]['amount'])
    notice = prices[0]['eligibility']['minimum_notice_days']
    cutoff = day-timedelta(days=notice)
    for language, script, field in [('zh','Hant','text'),('zh','Hans','text_hans'),('en',None,'text_en')]:
        result, text = render(engine,snapshot,query,'sales',language,script,repeat=field=='text')
        item[field] = text
        comp = result['party_comparison']
        require(comp['status']==('partial' if missing else 'success') and comp['unpriced_sizes']==missing,
                'Incorrect treatment of a missing price')
        require((comp['product_id'],comp['group_type'],comp['valid_from'],comp['valid_until'])==key
                and comp['currency']=='CNY' and comp['departure']==day.isoformat(), 'Tariff applicability mismatch')
        require(comp['notice_calculation']['cutoff_by_departure'][query['departure']]==cutoff.isoformat(),
                'Advance booking deadline mismatch')
        rows = comp['rows']
        require([r['adults'] for r in rows]==list(expected), 'Missing or extra adult examples')
        require(day.isoformat() in text and str(notice) in text, 'Missing date or notice in display')
        for r in rows:
            n = r['adults']
            basis = expected[n]
            change = Decimal(basis['amount'])-base
            require(r['offer_id']==basis['id'] and r['evidence'] and r['amount']==basis['amount']
                    and Decimal(r['difference_per_adult'])==change, f'Wrong source, price or difference for {n}')
            line = text.splitlines()[sizes.index(n)+1] if not missing else text.splitlines()[list(expected).index(n)+1]
            require(line.startswith(str(n)+' ') and 'CNY '+basis['amount'] in line, f'Wrong rendered row for {n}')
            if change:
                require(str(abs(change)) in line, f'Missing difference for {n}')
        if missing:
            require(all((f'For {i} people' if language=='en' else f'{i} 位按') in text for i in missing),
                    'Missing unpriced notice')
        item['rows'] = [{k:r[k] for k in ('adults','offer_id','amount','difference_per_adult')} for r in rows]
    for elapsed in (notice,notice-1):
        edge = CatalogService(snapshot['catalog'],today=day-timedelta(days=elapsed),mode='sales')
        for price in prices:
            offers = edge.quote(pid,day.isoformat(),price['party_min'],0,group)['offers']
            require([o['offer_id'] for o in offers]==([price['id']] if elapsed==notice else []),
                    f'Notice boundary mismatch at {elapsed} days')
    require(not service.quote(pid,day.isoformat(),min(sizes),1,group)['offers'], 'Child priced as adult')
    item.update(minimum_notice=notice,cutoff=cutoff.isoformat(),passed=True)


def verify(folder, baseline, report):
    manifest = read(folder/'manifest.json')
    frozen = folder/'frozen-source'
    # Load the actual recorded executor, even if the working checkout has moved.
    require('beta/catalog_execution.py' in manifest['files'], 'Missing frozen runtime manifest')
    for name, expected in manifest['files'].items():
        if name.startswith('beta/'):
            require(hashed(frozen/name)==expected, 'Frozen source mismatch: '+name)
    sys.path.insert(0,str(frozen))
    from beta.business_clock import frozen_business_time
    from beta.catalog_release import release_tool_contracts
    from beta.catalog_service import CatalogService
    from beta.config import digest
    from beta.db import Base

    snapshot, parent = read(folder/'candidate.json'),read(baseline/'candidate.json')
    for item in (snapshot,parent):
        require(item['trial_only'] and digest({k:v for k,v in item.items() if k!='digest'})==item['digest'],
                'Trial digest mismatch')
    require(manifest['parent']==parent['digest'] and manifest['digest']==snapshot['digest'], 'Wrong parent or trial')
    report.update(candidate=folder.name+'/candidate.json', digest=snapshot['digest'],sha256=hashed(folder/'candidate.json'),
                  baseline=parent['digest'],probe_sha256=hashed(Path(__file__)))
    quote = next(t['function'] for t in release_tool_contracts(snapshot) if t['function']['name']=='quote')
    require('compare_party_sizes' in quote['parameters']['properties'], 'Missing comparison contract')
    report['frozen_contract'] = True
    routes, groups, refs = tariff_tables(parent)
    require(tariff_tables(snapshot)==(routes,groups,refs), 'Price records changed from the parent')
    count = sum(map(len,groups.values()))
    report.update(approved_routes=len(routes),retail_rows=count,retail_groups=len(groups))
    require((len(routes),count,len(groups))==(21,41,21), 'Review changed tariff coverage')
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with frozen_business_time(AS_OF.isoformat()+'T10:00:00+08:00'):
        service = CatalogService(snapshot['catalog'],today=AS_OF,mode='sales')
        for (pid,group,start,end), prices in groups.items():
            item = dict(product=pid,group=group,period=[start,end],passed=False)
            report['retail_checks'].append(item)
            try:
                inspect_group(engine,snapshot,service,(pid,group,start,end),prices,item)
            except Exception as exc:
                report['errors'].append([pid,group,start,type(exc).__name__,str(exc)[:200]])
        for pid in routes:
            if any(key[0]==pid for key in groups):
                continue
            item = dict(product=pid,passed=False)
            report['remaining_routes'].append(item)
            try:
                query = dict(product_id=pid, group_type='private' if refs.get(pid) else 'shared',
                             compare_party_sizes=[2,4,6])
                english = pid.startswith('en-')
                result,text = render(engine,snapshot,query,'en_advisor' if english else 'sales','en' if english else 'zh')
                examples = result.get('conditional_references',[])
                item.update(kind=result['quote_kind'],references=len(examples),text=text)
                require(not result.get('conditional_offers') and not result.get('offers')
                        and not result['party_comparison'].get('rows'), 'Unsupported retail price returned')
                require(len(examples)==len(refs.get(pid,[])), 'Missing or additional reference rates')
                item['passed']=True
            except Exception as exc:
                report['errors'].append([pid,type(exc).__name__,str(exc)[:200]])
    engine.dispose()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--baseline',type=Path,default=BASELINE)
    parser.add_argument('--output',type=Path)
    options=parser.parse_args()
    folder=options.folder.resolve(strict=True)
    destination=options.output or folder/'prices.json'
    result=dict(as_of=AS_OF.isoformat(), method='Frozen executor, synthetic SQLite, parent tariff versus quote, wire, rendered message and receipt. No model or external delivery.',
                retail_checks=[],remaining_routes=[],errors=[])
    try:
        verify(folder,options.baseline,result)
    except Exception as exc:
        result['errors'].append(['setup',type(exc).__name__,str(exc)[:200]])
    checks=result['retail_checks']
    summary=dict(retail_passed=sum(c['passed'] for c in checks),
                 rows_compared=sum(len(c.get('rows',[])) for c in checks if c['passed']),
                 rendered_replies=sum(k in c for c in checks for k in ('text','text_hans','text_en')),
                 other_routes_passed=sum(c['passed'] for c in result['remaining_routes']))
    if not result['errors'] and tuple(summary.values())!=(21,98,63,16):
        result['errors'].append(['coverage','Check missing scenarios'])
    result['summary']={**summary,'errors':len(result['errors'])}
    if destination.exists() and read(destination)!=result:
        parser.error('An earlier report exists. Keep it and choose a different --output.')
    if not destination.exists():
        with destination.open('x',encoding='utf-8') as handle:
            json.dump(result,handle,ensure_ascii=False,indent=2)
    print(json.dumps(result['summary']),destination)
    if result['errors']:
        print(result['errors'][:4])
        return 1
    return 0


if __name__=='__main__':
    sys.dont_write_bytecode=True
    raise SystemExit(main())
