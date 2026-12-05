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


def context_probe(graph):
    """Isolated real catalogue probe; no live database writes or model calls."""
    from time import perf_counter
    from statistics import median
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from beta.db import Base,put
    from beta.business_clock import frozen_business_time
    from beta.catalog_release import compile_catalog_release,default_configuration
    from beta.catalog_actions import read_call
    from beta.context import source_context,SOURCE_CONTEXT_CHARS
    from beta.evidence_projection import compact_evidence
    engine=create_engine('sqlite://')
    Base.metadata.create_all(engine)
    snapshot=compile_catalog_release(default_configuration('report-only'),graph,trial=True)
    try:
        with Session(engine) as db, frozen_business_time('2026-12-05T12:00:00+08:00'):
            for name in ('consultation','contact','comparison'):
                args={'name':name}
                put(db,'tool',{'name':'load_skill','arguments':args,'release_digest':snapshot['digest'],
                    'result':read_call(snapshot,'load_skill',args,mode='sales')},owner='probe')
            args={'ids':['peach_9d_2027','peach_11d_2027'],'dimensions':['itinerary','duration_days']}
            original=read_call(snapshot,'compare_options',args,mode='sales')
            call=put(db,'tool',{'name':'compare_options','arguments':args,'release_digest':snapshot['digest'],
                'result':original},owner='probe')
            db.commit()
            elapsed=[]
            for _ in range(10):
                started=perf_counter()
                context=source_context(db,'probe',snapshot)
                elapsed.append(perf_counter()-started)
            entry=next(e for e in context['sources'] if e['source_call_id']==call.id)
            assert entry['result']['itinerary_comparison']==original['itinerary_comparison']
            assert call.payload['result']==original
            assert not context['omitted_reload_if_needed']
            assert len(entry['context_view']['omitted'])==2
            size=len(json.dumps(compact_evidence(context['sources']),ensure_ascii=False))
            assert size<=SOURCE_CONTEXT_CHARS
            report={'source_date':original['source_as_of'],'stored_comparison_chars':len(json.dumps(original,ensure_ascii=False)),
                'projected_complete_comparison_chars':len(json.dumps(compact_evidence(original),ensure_ascii=False)),
                'retained_evidence_chars_with_three_method_selections':size,'evidence_cap_chars':SOURCE_CONTEXT_CHARS,
                'retained_comparison':'all shared/different occurrences, coverage, qualifiers and source evidence',
                'omitted_day_tables':entry['context_view']['omitted'],'original_unchanged':True,
                'local_sqlite_cache_ms':{'samples':len(elapsed),'median':round(median(elapsed)*1000,3),
                    'maximum':round(max(elapsed)*1000,3)},'not_measured':'Flash latency, PostgreSQL load, 30-minute stability'}
        with Session(engine) as db, frozen_business_time('2026-12-06T00:01:00+08:00'):
            context=source_context(db,'probe',snapshot)
            assert all(e['tool']=='load_skill' for e in context['sources'])
            assert context['omitted_reload_if_needed'][0]['reason'].startswith('business_date_changed_or_unknown')
            report['next_business_day']='comparison requires re-query; configured methods remain selected'
        return report
    finally:
        engine.dispose()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--tests',default='output/flash-hardening-20261205-tests.xml')
    parser.add_argument('--out',default='docs/flash-hardening-20261205/verification.json')
    args=parser.parse_args()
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
            'reference_records':len([p for p in prices if p.kind=='reference' and p.reference_terms]),
            'unresolved_conditions':len([p for p in prices if p.conditions]),
            'missing_validity':len([p for p in prices if not p.valid_from or not p.valid_until])})
    reference_probe=service.quote('yunnan_tw_8d','2027-07-15',2,0,'shared')
    if (reference_probe['offers'] or len(reference_probe['references'])!=1 or
            reference_probe['references'][0]['amount']!='8980' or
            reference_probe['references'][0]['validity_state']!='year_unconfirmed'):
        raise ValueError('Unknown-year reference price is missing or treated as confirmed')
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
        'reference_price_probe':{'query':{'product_id':'yunnan_tw_8d','departure':'2027-07-15','party_size':2,'children':0,'group_type':'shared'},
            'result':reference_probe,'converted_records':len(manifest['reference_price_review']['decisions']),
            'review_sha256':manifest['reference_price_review']['sha256'],'business_approved':False,
            'remaining':'Ali advisory departure requires explicit customer confirmation; not converted by this change'},
        'cross_turn_context_probe':context_probe(graph),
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
            'real-model feedback diagnosis and candidate effect verification','final Flash multi-turn quality gates','all real customer lifecycles',
            'final 30-minute concurrent observation','test-server release and ingress acceptance']}
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'tests':tests,'budget':report['budget'],'deployed':False},ensure_ascii=False))


if __name__=='__main__':main()
