import json
from scripts.build_tibet_candidate import build, ROOT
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
        restored={}
        for condition in price.conditions:
            restored.update(condition.value)
        for key in ('weekdays','minimum_notice_days'):
            if key in original['conditions']:
                restored[key]=getattr(price.eligibility,key)
        assert restored==original['conditions']
        assert str(price.amount)==original['per_person']
        assert price.status=='imported'
        assert price.eligibility.status=='imported'
    assert sum(r['reason'].startswith('daily itinerary') for r in reviews)==4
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
