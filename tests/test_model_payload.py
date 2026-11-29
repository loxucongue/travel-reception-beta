import json
from copy import deepcopy

from scripts.model_payload_experiment import model_json


def expand(encoded):
    value = json.loads(encoded)
    if value.get('encoding') != 'exact-shared-objects-v1':
        return value
    def visit(node):
        if isinstance(node, dict):
            if set(node) == {'$shared'}:
                return value['shared'][node['$shared']]
            return {key: visit(child) for key, child in node.items()}
        return [visit(x) for x in node] if isinstance(node, list) else node
    return visit(value['payload'])


def test_repeated_evidence_is_lossless_without_mutating_audit_result():
    source = {'source_id': 'source', 'pointer': '/facts/1', 'sha256': 'a' * 64,
              'text': '保留来源及适用条件 unknown is not forbidden. ' * 30}
    raw = {'status': 'success', 'items': [{'id': i, 'value': 'unknown', 'evidence': [deepcopy(source)]}
                                      for i in range(12)]}
    before = deepcopy(raw)
    encoded = model_json(raw)
    assert json.loads(encoded)['encoding'] == 'exact-shared-objects-v1'
    assert expand(encoded) == raw == before
    assert len(encoded) < len(json.dumps(raw, ensure_ascii=False)) / 2


def test_small_results_and_reserved_marker_are_not_wrapped():
    for raw in [{'status': 'insufficient_data', 'missing': ['date']},
                {'items': [{'$shared': 'customer supplied literal', 'text': 'x' * 300}] * 10}]:
        assert json.loads(model_json(raw)) == raw


def test_near_duplicates_keep_different_conditions_and_unicode():
    base = {'text': '条款' * 300, 'allowed': False, 'amount': None}
    other = {**base, 'allowed': True, 'amount': 0}
    raw = {'items': [base, other, base, other], 'unknown': 'unknown'}
    assert expand(model_json(raw)) == raw
