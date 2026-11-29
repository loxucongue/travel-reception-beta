import json
from scripts.build_tibet_candidate import build, ROOT, explicit_daily_blocks
from beta.catalog import customer_catalog
from datetime import date


def test_tibet_graph_is_isolated_unapproved_and_price_conditions_preserved():
    graph, reviews = build()
    legacy=json.loads((ROOT/'seed/catalog-separated.json').read_text(encoding='utf8'))
    originals={p['id']:p for p in legacy['offers']}
    assert sum(e.kind=='route' for e in graph.entities)==7
    assert {e.names['zh'] for e in graph.entities if e.kind=='destination'}=={'西藏'}
    assert not customer_catalog(graph,date(2026,11,29))
    assert len(graph.prices)==48
    for price in graph.prices:
        original=originals[price.id]
        migrated=next((r for r in reviews if r.get('offer_id')==price.id and r.get('classification')=='price_calculation'),None)
        restored=dict(migrated['original_conditions']) if migrated else {}
        for condition in price.conditions:
            restored.update(condition.value)
        for key in ('weekdays','minimum_notice_days'):
            if key in original['conditions']:
                restored[key]=getattr(price.eligibility,key)
        assert restored==original['conditions']
        assert str(price.amount)==original['per_person']
        assert price.status=='imported'
        assert price.eligibility.status=='imported'
    assert sum(r['reason'].startswith('daily itinerary') for r in reviews)==2
    assert all(e.combination=='unknown' for e in graph.entities if e.kind=='module')


def test_fact_candidates_are_exact_spans_of_original_text():
    graph,_=build()
    legacy=json.loads((ROOT/'seed/catalog-separated.json').read_text(encoding='utf8'))
    originals={r['id']:r for r in legacy['routes']}
    for entity in graph.entities:
        if entity.kind!='route':continue
        for fact in entity.facts:
            pointer=fact.evidence[0].pointer
            index=int(pointer.split('/')[-1])
            assert fact.value in originals[entity.id]['facts'][index]['text']


def test_explicit_day_parser_does_not_invent_boundaries_or_accommodation():
    evidence=[{'source_id':'original','source_kind':'business_document'}]
    assert not explicit_daily_blocks('D1\nArrival\nD3\nDeparture',3,evidence)
    assert not explicit_daily_blocks('Visit D1 mountain, then a lake',2,evidence)
    assert not explicit_daily_blocks('D1\nA\nD2\n',2,evidence)
    days=explicit_daily_blocks('D1\nArrival\nHotel TBD\nD2\nDeparture',2,evidence)
    assert days[0]['activities']=='Arrival\nHotel TBD'
    assert 'overnight_city' not in days[0]
    graph,_=build()
    modules=[e for e in graph.entities if e.id.startswith('tibet_ali_15d-day-')]
    assert len(modules)==15
    assert all(e.overnight.state=='unknown' and e.transport.state=='unknown' for e in modules)
    assert all(e.facts[0].key=='raw_day_text' for e in modules if e.id!='tibet_ali_15d-day-4')
    day4=next(e for e in modules if e.id=='tibet_ali_15d-day-4')
    assert any(f.key=='activities' and '珠峰大本營' in f.value for f in day4.facts)
    assert not any('200' in f.value for f in day4.facts)
