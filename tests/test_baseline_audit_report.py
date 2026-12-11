import pytest

from scripts.report_advisor_baseline_audit_20261211 import public_message, selected


def event(**changes):
    return dict(source_event=1, timestamp='2026-12-02', attribution='inferred_human',
                text='公开答复', attachment_count=0, private=False, **changes)


@pytest.mark.parametrize('visibility', [True, None])
def test_internal_or_unknown_visibility_never_published(visibility):
    data = event()
    data['private'] = visibility
    with pytest.raises(ValueError):
        public_message(data)


def test_inferred_human_remains_inferred_and_private_fields_removed():
    data = event(internal_trace='do not expose')
    result = public_message(data)
    assert result['attribution'] == 'inferred_human'
    assert 'internal_trace' not in result


def test_system_event_cannot_become_advisor_answer():
    data = event()
    data['attribution'] = 'system'
    with pytest.raises(ValueError):
        public_message(data)


def test_held_out_body_not_selected_for_development_report():
    with pytest.raises(ValueError):
        selected({'held_out': True, 'timeline': [event()]}, [1])
