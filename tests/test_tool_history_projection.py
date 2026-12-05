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


def test_repeated_material_and_fact_data_stay_local_in_order_without_mutation():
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
    # Readability trial deliberately retains business values in each message.
    for message in projected[1:]:
        body=json.loads(message['content'])
        assert 'tool_values_by_ref' not in body
        assert fact['text'] in message['content']
    # Each result is independent of earlier messages.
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


def test_current_comparison_keeps_each_hotel_value_and_complete_days_locally():
    from scripts.lifecycle_catalog import lifecycle_catalog
    from beta.catalog_service import CatalogService
    graph,_=lifecycle_catalog()
    service=CatalogService(graph)
    comparison=service.compare(['peach_9d_2027','peach_11d_2027'],['hotel','itinerary'])
    messages=[{'role':'tool','content':json.dumps(comparison,ensure_ascii=False)}]*2
    original=deepcopy(messages)
    for message in compact_tool_history(messages):
        wrapped=json.loads(message['content'])
        body=wrapped['data'] if 'evidence_by_ref' in wrapped else wrapped
        assert 'tool_values_by_ref' not in wrapped
        for actual,expected in zip(body['options'],comparison['options']):
            assert actual['id']==expected['id']
            assert [f['value'] for f in actual['dimensions']['hotel']['items']]==[
                f['value'] for f in expected['dimensions']['hotel']['items']]
            days=actual['dimensions']['itinerary']['days']
            source=expected['dimensions']['itinerary']['days']
            assert [d['day'] for d in days]==[d['day'] for d in source]
            assert [[a['value'] for a in d['activity_labels']] for d in days]==[
                [a['value'] for a in d['activity_labels']] for d in source]
            assert [d['overnight']['state'] for d in days]==[d['overnight']['state'] for d in source]
    assert messages==original
