"""Read-only evidence for Flash hardening; never enables a model or writes a ledger."""
import hashlib
import json
import sqlite3
import argparse
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path

from beta.catalog_service import CatalogService
from scripts.lifecycle_catalog import lifecycle_catalog
from scripts.run_lifecycle_population import runtime_fingerprint


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--tests',default='output/flash-hardening-20261205-tests.xml')
    parser.add_argument('--out',default='docs/flash-hardening-20261205/verification.json')
    args=parser.parse_args()
    target=Path('docs/flash-hardening-20261205')
    output=Path(args.out)
    if output.exists():raise ValueError('Evidence already exists; choose a new filename to retain the old result')
    test_path=Path(args.tests)
    test_suites=ET.parse(test_path).getroot().findall('testsuite')
    tests={key:sum(int(s.get(key,'0')) for s in test_suites) for key in ('tests','failures','errors','skipped')}
    if not tests['tests'] or tests['failures'] or tests['errors']:
        raise ValueError('Final free regression must pass before recording verification')
    authorization=json.loads(Path('private/lifecycle-budget-20261204.json').read_text(encoding='utf8'))
    with sqlite3.connect('file:private/real-acceptance.db?mode=ro',uri=True) as db:
        budget=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
        boundary=datetime.fromisoformat(authorization['authorization']['authorized_at']).replace(tzinfo=None).isoformat(sep=' ')
        costs=[json.loads(r[0]) for r in db.execute("select payload from records where kind='cost' and created_at>=?",(boundary,))]
    charged=sum(c.get('charged_cny',0) for c in costs)
    unsettled=sum(c['reserved_cny'] for c in costs if c['status']!='settled_upper_bound')
    delta=budget['reserved_cny']-authorization['authorization']['spent_at_start']
    if abs(delta-charged-unsettled)>0.000001:raise ValueError('Ledger does not reconcile')
    graph,manifest=lifecycle_catalog()
    service=CatalogService(graph,today=date(2026,12,5))
    comparisons=service.compare(['peach_9d_2027','peach_11d_2027'],['itinerary','duration_days'])
    itinerary=comparisons['itinerary_comparison']
    shared={r['label']:r for r in itinerary['shared']}
    if not {'扎什伦布寺','卡若拉冰川'}<=set(shared):raise ValueError('Actual route shared stops lost')
    dates=service.quote('peach_11d_2027','',2,0,'shared',
        departure_window={'start':'2027-03-01','end':'2027-03-31'})
    if not dates['offers'] or not all(o['notice_calculation'] for o in dates['offers']):
        raise ValueError('Expected source-backed March reference dates')
    price_coverage=[]
    for route in [e for e in graph.entities if e.kind=='route']:
        prices=[p for p in graph.prices if p.product_id==route.id]
        price_coverage.append({'route':route.id,'records':len(prices),
            'unresolved_conditions':len([p for p in prices if p.conditions]),
            'missing_validity':len([p for p in prices if not p.valid_from or not p.valid_until])})
    from beta.evidence_projection import compact_evidence
    report={'created_at':datetime.now(timezone.utc).isoformat(),'runtime':runtime_fingerprint(),
        'authorized_model':'deepseek-flash','live_model_validation':'not_run_this_stage',
        'free_tests':{**tests,'path':str(test_path),'sha256':hashlib.sha256(test_path.read_bytes()).hexdigest()},
        'earlier_failure':{'path':'output/flash-hardening-20261205-tests-first-failed.xml',
            'reason':'new notice calculation leaked original evidence quote; fixed positive projection, original regression retained'},
        'initial_actual_source_probe':{'shared_labels':0,'reason':'Current migrated modules lacked activity_labels although old diagnostic catalogue had them',
            'fix':'20 daily modules reviewed against exact original spans and source hashes; actual migration regression added',
            'review':'docs/flash-hardening-20261205/activity-review.json'},
        'source_sha256':manifest['source_sha256'],'price_coverage':price_coverage,
        'actual_catalogue_probe':{'shared_stops':list(shared.values()),
            'comparison_payload_chars':len(json.dumps(comparisons,ensure_ascii=False)),
            'model_projection_chars':len(json.dumps(compact_evidence(comparisons),ensure_ascii=False)),
            'dimension_comparison':comparisons['dimension_comparison'],
            'march_notice':[{'offer':o['offer_id'],'notice':o['notice_calculation']} for o in dates['offers']],
            'availability':dates['availability'],'business_approved':False},
        'budget':{'authorization':authorization['authorization']['id'],'cap':50,'charged':charged,
            'unsettled':unsettled,'remaining':authorization['task_stop_at_reserved_cny']-budget['reserved_cny']},
        'this_stage_paid_requests':0,'deployed':False,'production_modified':False,
        'overall_goal_complete':False,'pending':['facts and business coverage audit','context and methods',
            'feedback attribution','final Flash multi-turn quality gates','all real customer lifecycles',
            'final 30-minute concurrent observation','test-server release and ingress acceptance']}
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'tests':tests,'budget':report['budget'],'deployed':False},ensure_ascii=False))


if __name__=='__main__':main()
