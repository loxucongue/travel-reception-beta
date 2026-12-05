from copy import deepcopy
import json

from beta.evidence_projection import compact_tool_history


def unpack(messages):
    pool = {}
    result = []
    def expand(value):
        if isinstance(value, dict):
            if set(value) == {'tool_value_ref'}:
                return expand(pool[value['tool_value_ref']])
            return {k: expand(v) for k, v in value.items()}
        if isinstance(value, list): return [expand(v) for v in value]
        return value
    for m in messages:
        if m['role'] != 'tool': continue
        body = json.loads(m['content'])
        pool.update(body.get('tool_values_by_ref', {}))
        result.append(expand(body['data']) if 'tool_values_by_ref' in body else body)
    return result


def test_repeated_material_and_fact_data_roundtrip_in_order_without_mutation():
    fact = {'text': 'same sourced product statement ' * 80,
            'evidence': [{'source_id': 'supplier-A', 'pointer': '/conditions'}],
            'unknown': None, 'allowed': False}
    other = {**fact, 'evidence': [{'source_id': 'supplier-B', 'pointer': '/conditions'}]}
    payloads = [{'items': [fact, other]}, {'cards': [other, fact, fact]}, {'selected': fact}]
    messages = [{'role': 'user', 'content': 'leave original message alone'}]
    messages += [{'role': 'tool', 'tool_call_id': str(i), 'content': json.dumps(p)} for i, p in enumerate(payloads)]
    original = deepcopy(messages)
    projected = compact_tool_history(messages)
    assert unpack(projected) == payloads
    assert messages == original
    assert projected[0] == messages[0]
    assert [m['tool_call_id'] for m in projected[1:]] == ['0', '1', '2']
    assert len(json.dumps(projected)) < len(json.dumps(messages)) / 2
    # A new request must carry its own definitions; no process-global pool.
    assert unpack(compact_tool_history(messages[-1:])) == payloads[-1:]


def test_unknowns_distinct_scopes_and_model_authored_claims_are_preserved():
    text = 'long shared description ' * 80
    payloads = [{'fact': text, 'scope': ['r1'], 'reason': {'value': text, 'verified': False}},
                {'fact': text, 'scope': ['r2'], 'availability': 'unknown', 'price': None}]
    messages = [{'role': 'tool', 'content': json.dumps(v)} for v in payloads]
    assert unpack(compact_tool_history(messages)) == payloads


def test_reserved_source_keys_or_non_json_do_not_turn_into_references():
    for content in ['not JSON', json.dumps({'tool_value_ref': 'v1', 'text': 'x' * 1000})]:
        messages = [{'role': 'tool', 'content': content}]
        assert compact_tool_history(messages) == messages


def test_small_results_and_non_tool_history_remain_unchanged():
    messages = [{'role': 'assistant', 'content': 'answer', 'tool_calls': []},
                {'role': 'tool', 'content': json.dumps({'status': 'not_applicable', 'reason': 'unknown'})}]
    assert compact_tool_history(messages) == messages
