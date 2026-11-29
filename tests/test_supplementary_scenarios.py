import json
from pathlib import Path
import pytest
from scripts.replay_rehearsal_case import diagnostic_cases
from beta.evaluation_fixtures import install_fixture
from beta.domain import TripNeeds
from beta.db import Record, put
from sqlalchemy import select
from test_boundaries import env


SOURCE = Path(__file__).resolve().parents[1] / 'docs/tibet-stage1/plan-edit-scenarios.json'


def test_saved_plan_diagnostic_installs_independent_state_for_both_languages(env):
    with env[1]() as db:
        plan_ids = []
        for language in ('zh','en'):
            case = diagnostic_cases('plan-edit-'+language,SOURCE)[0]
            trip = put(db,'trip',TripNeeds(customer_id='fixture-customer').model_dump(mode='json'))
            session = put(db,'session',{'trip_id':trip.id,'mode':case['mode']})
            install_fixture(db,session,case['fixture'])
            plan = db.scalar(select(Record).where(Record.kind=='travel_plan',Record.owner==session.id))
            assert plan.payload['trip_id'] == trip.id
            assert len(plan.payload['items']) == 9
            assert plan.payload['items'][5]['module_id'] == 'peach_9d_2027-day-6'
            assert plan.payload['items'][0]['note'] == 'Keep arrival arrangement'
            assert plan.payload['assumptions']
            assert not case['held_out']
            plan_ids.append(plan.id)
        assert len(set(plan_ids)) == 2


def test_external_diagnostic_cannot_claim_holdout_and_rejects_missing_rubric(tmp_path):
    data = json.loads(SOURCE.read_text(encoding='utf8'))
    data['cases'][0]['held_out'] = True
    path = tmp_path / 'case.json'
    path.write_text(json.dumps(data),encoding='utf8')
    assert diagnostic_cases('plan-edit-zh',path)[0]['held_out'] is False
    data['cases'][0]['rubric'] = ''
    path.write_text(json.dumps(data),encoding='utf8')
    with pytest.raises(ValueError,match='rubric'):
        diagnostic_cases('plan-edit-zh',path)
