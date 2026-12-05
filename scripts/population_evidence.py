"""Identify recorded source tapes across evaluation runners, not quality passes."""


def full_source_recordings(cases, result_records):
    """Return exact input evidence only, never infer success from a judge score.

    case_id scopes the identity; exact ordered inputs distinguish an original
    lifecycle from a rewritten diagnostic. Each result must contain the whole
    tape independently. Partial runs are not concatenated across versions.
    result_records is iterable so callers need not load the corpus in memory.
    """
    expected = {case['id']: case['turns'] for case in cases if case['turns']}
    recorded = {}
    for record_id, payload in result_records:
        case_id = payload.get('case_id')
        if case_id not in expected:
            continue
        actual = [turn['input'] for turn in payload.get('dialogue', []) if 'input' in turn]
        if actual == expected[case_id]:
            recorded.setdefault(case_id, []).append(record_id)
    return recorded
