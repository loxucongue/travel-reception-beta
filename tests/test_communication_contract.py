import pytest
from beta.communication import CommunicationUpdate


def test_model_sees_allowed_values_and_cross_field_mapping():
    schema=CommunicationUpdate.model_json_schema()
    assert 'current_platform' in schema['properties']['value']['enum']
    assert 'channel_preference: current_platform' in schema['properties']['value']['description']


def test_misplaced_but_known_value_returns_actionable_options():
    with pytest.raises(ValueError,match='current_platform'):
        CommunicationUpdate(field='channel_preference',value='provided',source_id='customer',quote='stay here')


def test_unknown_value_error_discloses_legal_values():
    with pytest.raises(ValueError,match='current_platform'):
        CommunicationUpdate(field='channel_preference',value='stay_on_platform',source_id='customer',quote='stay here')
