from copy import deepcopy
import json

from beta.evidence_projection import compact_evidence
from scripts.context_fact_projection_20261211 import compact_runtime_context


def expand_facts(projected):
    if 'context_facts_by_ref' not in projected:
        return projected
    def walk(value):
        if isinstance(value, dict):
            if set(value) == {'context_fact_ref'}:
                return deepcopy(projected['context_facts_by_ref'][value['context_fact_ref']])
            return {key: walk(item) for key, item in value.items()}
        if isinstance(value, list):
            return [walk(item) for item in value]
        return value
    return walk(projected['data'])


def test_complete_records_roundtrip_with_query_scope_and_order_unchanged():
    fact = {'id': 'hotel', 'value': 'Verified source hotel ' * 70,
            'qualifiers': {'booking': 'unknown'}, 'evidence': [{'source_id': 'A', 'quote': 'q' * 600}]}
    payload = {'retrieved': [
        {'call': '1', 'product': 'p1', 'facts': [fact, fact]},
        {'call': '2', 'product': 'p2', 'facts': [fact]}],
        'current': {'facts': [fact]}, 'uncertain': None, 'confirmed': False}
    before = deepcopy(payload)
    projected = compact_runtime_context(payload)
    assert len(projected['context_facts_by_ref']) == 1
    assert expand_facts(projected) == compact_evidence(payload)
    assert payload == before
    assert len(json.dumps(projected)) < len(json.dumps(compact_evidence(payload)))


def test_same_identifier_with_different_conditions_or_sources_stays_distinct():
    base = {'id': 'same', 'value': 'Long source wording ' * 70,
            'qualifiers': {'product': 'a', 'service': 'Chinese', 'price': None},
            'evidence': [{'source_id': 'supplier-a', 'quote': 'q' * 500}]}
    variants = [base, {**deepcopy(base), 'value': None},
                {**deepcopy(base), 'qualifiers': {'product': 'b', 'service': 'English', 'price': 0}},
                {**deepcopy(base), 'evidence': [{'source_id': 'supplier-b', 'quote': 'q' * 500}]}]
    payload = {'a': {'facts': variants}, 'b': {'facts': list(reversed(variants))}}
    result = compact_runtime_context(payload)
    # The null-valued record is short after evidence indexing and stays inline.
    assert len(result['context_facts_by_ref']) == 3
    assert expand_facts(result) == compact_evidence(payload)


def test_unique_short_and_reserved_records_do_not_add_an_index():
    for payload in [
        {'facts': [{'value': None}, {'value': None}]},
        {'facts': [{'id': 'one', 'value': 'unique ' * 500}]},
        {'facts': [{'value': 'long ' * 500}] * 4, 'context_fact_ref': 'untrusted'},
        {'customer_message': 'same ' * 500, 'previous_message': 'same ' * 500},
    ]:
        assert compact_runtime_context(payload) == compact_evidence(payload)


def test_each_request_is_self_contained_and_no_cross_request_record_cache():
    fact = {'id': 'same-id', 'value': 'old ' * 500}
    second = {'id': 'same-id', 'value': 'new ' * 500}
    for record in (fact, second):
        raw = {'a': {'facts': [record]}, 'b': {'facts': [record]}}
        result = compact_runtime_context(raw)
        assert expand_facts(result) == compact_evidence(raw)
        assert list(result['context_facts_by_ref'].values()) == [record]
