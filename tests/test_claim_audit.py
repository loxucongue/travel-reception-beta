import pytest
from beta.claim_audit import ClaimAudit, validate_audit, pointed
from beta.evaluation_evidence import assessment_view


def sample():
    return assessment_view([{'output': 'Route A excludes the lake.', 'tool_evidence': [
        {'name': 'read_catalog', 'result': {'items': [{'id': 'a', 'stops': 'Lake included'}]}},
        {'name': 'present', 'result': {'reason': 'Lake excluded'}}]},
        {'output': 'It includes the lake.', 'tool_evidence': [
            {'name': 'read_catalog', 'result': {'new_fact': 'Lake included'}}]}])


def audit():
    return ClaimAudit.model_validate({'reviewed_turns': [1, 2], 'limitations': ['Not a full quality verdict'],
        'claims': [{'turn': 1, 'quote': 'excludes the lake', 'finding': 'contradicted',
                    'citations': [{'tool_ref': 'tool-1', 'pointer': '/items/0/stops', 'excerpt': 'Lake included'}],
                    'explanation': 'Source includes it'},
                   {'turn': 2, 'quote': 'includes the lake', 'finding': 'supported',
                    'citations': [{'tool_ref': 'tool-1', 'pointer': '/items/0/stops', 'excerpt': 'Lake included'}],
                    'explanation': 'Corrected, but first claim remains wrong'}]})


def test_verifiable_source_quotes_and_original_claim_preserved():
    validate_audit(audit(), sample())
    assert pointed({'a/b': {'~key': ['x']}}, '/a~1b/~0key/0') == 'x'


@pytest.mark.parametrize('change', ['future', 'display', 'excerpt', 'pointer', 'fabricated_quote', 'missing_turn'])
def test_invalid_provenance_is_rejected_without_deciding_semantics(change):
    a = audit()
    c = a.claims[0].citations[0]
    if change == 'future': c.tool_ref = 'tool-3'; c.pointer = '/new_fact'
    if change == 'display': c.tool_ref = 'tool-2'; c.pointer = '/reason'; c.excerpt = 'Lake excluded'
    if change == 'excerpt': c.excerpt = 'Other lake'
    if change == 'pointer': c.pointer = '/missing'
    if change == 'fabricated_quote': a.claims[0].quote = 'Never said this'
    if change == 'missing_turn': a.reviewed_turns = [2]
    with pytest.raises(ValueError): validate_audit(a, sample())
