import pytest
from beta.claim_audit import ClaimAudit, validate_audit, indexed_evidence


def sample():
    return indexed_evidence([{'output': 'Route A excludes the lake.', 'tool_evidence': [
        {'name': 'read_catalog', 'result': {'items': [{'id': 'a', 'stops': 'Lake included'}]}},
        {'name': 'present', 'result': {'reason': 'Lake excluded'}}]},
        {'output': 'It includes the lake.', 'tool_evidence': [
            {'name': 'read_catalog', 'result': {'new_fact': 'Lake included'}}]}])


def audit():
    return ClaimAudit.model_validate({'reviewed_turns': [1, 2], 'limitations': ['Not a full quality verdict'],
        'claims': [{'turn': 1, 'quote': 'excludes the lake', 'finding': 'contradicted',
                    'citations': ['source-1'],
                    'explanation': 'Source includes it'},
                   {'turn': 2, 'quote': 'includes the lake', 'finding': 'supported',
                    'citations': ['source-1'],
                    'explanation': 'Corrected, but first claim remains wrong'}]})


def test_verifiable_source_quotes_and_original_claim_preserved():
    validate_audit(audit(), sample())
    assert sample()['evidence_sources']['source-1']['value'] == {'id': 'a', 'stops': 'Lake included'}
    assert sample()['evidence_sources']['source-1']['pointer'] == '/items/0'


@pytest.mark.parametrize('change', ['future', 'missing_id', 'missing_evidence', 'fabricated_quote', 'missing_turn'])
def test_invalid_provenance_is_rejected_without_deciding_semantics(change):
    a = audit()
    if change == 'future': a.claims[0].citations = ['source-2']
    if change == 'missing_id': a.claims[0].citations = ['source-99']
    if change == 'missing_evidence': a.claims[0].citations = []
    if change == 'fabricated_quote': a.claims[0].quote = 'Never said this'
    if change == 'missing_turn': a.reviewed_turns = [2]
    with pytest.raises(ValueError): validate_audit(a, sample())


def test_index_keeps_typed_values_unknowns_and_excludes_model_actions():
    from copy import deepcopy
    outputs = [{'output': 'Unknown', 'tool_evidence': [
        {'name': 'quote', 'result': {'status': 'insufficient_data', 'missing': ['date']}},
        {'name': 'compare_options', 'result': {'options': [{'id': 'a', 'dimensions': {'hotel': None}}], 'partial': True}},
        {'name': 'load_skill', 'result': {'instructions': 'A method'}},
        {'name': 'present', 'result': {'reason': 'No hotel changes'}}]}]
    before = deepcopy(outputs)
    view = indexed_evidence(outputs)
    assert outputs == before
    assert len(view['evidence_sources']) == 2
    assert view['evidence_sources']['source-1']['value']['missing'] == ['date']
    assert view['evidence_sources']['source-2']['value']['dimensions']['hotel'] is None
    assert view['evidence_sources']['source-2']['result_context'] == {'partial': True}
    assert view['evidence_sources']['source-2']['pointer'] == '/options/0'


def test_empty_search_retains_its_scope_and_does_not_prove_global_unavailability():
    outputs = [{'output': 'No results for this query', 'tool_evidence': [
        {'name': 'search_catalog', 'result': {'matches': [], 'no_match_is_not_service_unavailability': True}}]}]
    view = indexed_evidence(outputs)
    source = view['evidence_sources']['source-1']
    assert source['pointer'] == ''
    assert source['value'] == outputs[0]['tool_evidence'][0]['result']
