"""Bad guest-note arguments must be repairable without changing the guest record."""
import asyncio
from copy import deepcopy
import json

import pytest
from pydantic import ValidationError

from beta.catalog_actions import UpdateTrip, schemas
from beta.catalog_runtime import reception
from beta.db import Job, Record
from beta.tool_failures import tool_failure
from beta.advisor_delivery import visible_contracts
from test_runtime_safety import setup, store


BUDGET = {'amount': 5400, 'currency': 'CNY', 'unit': 'per_person'}
DATE = {'meaning': 'arrival', 'relation': 'approximate', 'alternatives': [{'month': 7, 'day': 12}]}


@pytest.mark.parametrize('review', [False, True])
def test_wire_describes_allowed_shapes_only(review):
    original = schemas(['update_trip'], connection_review=review)
    saved = deepcopy(original)
    config = {'delivery_choices': {'guided_delivery': True, 'channels': {}},
              'modes': {'sales': {'proactive_contact': False}}}
    args = visible_contracts(original,config,'sales',{})[0]['function']['parameters']
    assert original==saved
    assert 'exactly amount, currency and unit' in args['properties']['value']['description']
    dates = args['$defs']['TravelDateChoices']
    assert 'precision' not in json.dumps(args)
    assert set(dates['properties']) == {'meaning', 'place', 'relation', 'alternatives'}
    assert 'Omit unknown parts' in args['properties']['date_choices']['description']


@pytest.mark.parametrize('field,quote,legal,malformed,path', [
    ('budget', '每人预算5400人民币，机票另算', {'value': BUDGET},
     {'value': {**BUDGET, 'basis': 'unsupported-scope'}}, ['value', 'basis']),
    ('dates', '大约7月12日抵达', {'topic': 'timing_1', 'date_choices': DATE},
     {'date_choices': {**DATE, 'precision': 'day'}}, ['date_choices', 'precision']),
])
def test_guest_note_repair_in_reception(store, field, quote, legal, malformed, path):
    sid, jid = setup(store)
    with store() as db:
        message_id = db.get(Job, jid).payload['message_id']
        db.get(Record, message_id).payload = {'role': 'user', 'content': quote}
        trip_id = db.get(Record, sid).payload['trip_id']
        original = deepcopy(db.get(Record, trip_id).payload)
        db.commit()

    fixed = {'field': field, 'quote': quote, 'source_id': message_id, 'state': 'known', **legal}

    class Model:
        def __init__(self, _):
            self.call = 0

        async def stream(self, system, messages, *args):
            self.call += 1
            if self.call == 1:
                yield {'type': 'tool', 'id': 'bad', 'name': 'update_trip',
                       'arguments': json.dumps({**fixed, **malformed})}
            elif self.call == 2:
                error = json.loads(messages[-1]['content'])
                assert error['status'] == 'invalid_arguments' and error['retryable']
                assert not error['state_changed']
                assert error['fields'][0]['path'] == path
                assert quote not in messages[-1]['content'] and 'unsupported-scope' not in messages[-1]['content']
                with store() as db:
                    assert db.get(Record, trip_id).payload == original
                yield {'type': 'tool', 'id': 'fixed', 'name': 'update_trip', 'arguments': json.dumps(fixed)}
            else:
                assert self.call == 3
                assert json.loads(messages[-1]['content'])['status'] == 'success'
                yield {'type': 'text', 'text': '了解～'}

    asyncio.run(reception(store, jid, Model))
    with store() as db:
        assert db.get(Job, jid).status == 'completed'
        assert not db.get(Record, sid).payload.get('handoff')
        claim = db.get(Record, trip_id).payload[field]
        if field == 'dates':
            claim = claim['timing_1']
            assert claim['value']['alternatives'] == [{'month': 7, 'day': 12, 'year': None}]
            assert claim['value']['meaning'] == 'arrival'
        else:
            assert claim['value'] == BUDGET
        assert claim['evidence'][0]['quote'] == quote


@pytest.mark.parametrize('bad', [None, 50, {'amount': 50, 'currency': 'CNY'}, {**BUDGET, 'other': 'x'}])
def test_invalid_known_budget_does_not_coerce_or_record_missing_facts(bad):
    data = {'field': 'budget', 'state': 'known', 'source_id': 'u', 'quote': '预算还没算好', 'value': bad}
    original = deepcopy(data)
    with pytest.raises(ValidationError) as issue:
        UpdateTrip.model_validate(data)
    field = tool_failure(issue.value)['fields'][0]
    assert field['path'][0] == 'value' and 'do not guess' in field['message']
    assert data == original


def test_preserve_undecided_known_concern_and_unconfirmed_budget():
    common = {'source_id': 'u', 'quote': '预算还没算好'}
    assert UpdateTrip.model_validate({**common, 'field': 'budget', 'state': 'undecided'}).value is None
    cost = UpdateTrip.model_validate({**common, 'field': 'concerns', 'topic': 'cost', 'state': 'known'})
    assert cost.value == common['quote']
    provisional = UpdateTrip.model_validate({**common, 'field': 'budget', 'state': 'inferred', 'value': {'amount': 500}})
    assert provisional.state == 'inferred'


def test_date_extra_key_still_rejected_and_unknown_day_stays_unknown():
    data = {'field': 'dates', 'state': 'known', 'topic': 'timing_1', 'source_id': 'u', 'quote': '七月出发',
            'date_choices': {'meaning': 'departure', 'alternatives': [{'month': 7}]}}
    month = UpdateTrip.model_validate(data).date_choices.alternatives[0]
    assert month.day is None and month.year is None
    data['date_choices']['alternatives'][0]['precision'] = 'month'
    with pytest.raises(ValidationError):
        UpdateTrip.model_validate(data)
