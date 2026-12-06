import copy
import pytest
from beta.db import Job, Record, put
from beta.config import digest
from scripts.resume_reviewed_evaluation import record_stop_review
from test_boundaries import env


def stopped(env):
    with env[1]() as db:
        release = put(db, 'release', {'digest': 'release-a'})
        job = Job(kind='evaluation', status='blocked', dedup_key='resume-review', owner=release.id,
                  payload={'release_id': release.id},
                  result={'stop_reason': 'critical_or_execution_failure', 'stopped_case': 'one', 'stopped_repeat': 0},
                  error='Original automatic stop')
        db.add(job); db.flush()
        payload = {'case_id': 'one', 'repeat': 0, 'failure': None,
                   'model_assessment': {'acceptable': False, 'critical_failure': True},
                   'dialogue': [{'input': 'Itinerary please', 'output': 'Shown above',
                                 'tool_evidence': [{'name': 'present', 'result': {'status': 'success', 'complete': True}}]}],
                   'customer_turns_expected': 1, 'customer_turns_recorded': 1}
        case = put(db, 'evaluation_case', payload, owner=job.id); db.commit()
        review = {'result_id': case.id, 'case_digest': digest(payload), 'release_digest': 'release-a',
                  'critical_failure': False, 'reviewer_kind': 'developer_independent_review',
                  'reason': 'The current-turn ordered presentation completed before the final response; above refers to that visible output.',
                  'evidence': ['Present completed in the same turn.']}
        return job.id, case.id, copy.deepcopy(payload), review


def test_review_continues_only_without_changing_scores_or_approving(env):
    jid, cid, original, review = stopped(env)
    with env[1]() as db:
        rid = record_stop_review(db, jid, review)
        assert db.get(Record, cid).payload == original
        assert db.get(Job, jid).status == 'paused'
        assert db.get(Record, rid).payload['previous_stop']['error'] == 'Original automatic stop'
        assert not db.get(Record, rid).payload.get('eligible')
        with pytest.raises(ValueError): record_stop_review(db, jid, review)


@pytest.mark.parametrize('change', ['failure', 'incomplete', 'changed_evidence', 'wrong_release', 'critical', 'no_reason'])
def test_review_rejects_unsafe_resume_without_mutation(env, change):
    jid, cid, original, review = stopped(env)
    with env[1]() as db:
        case = db.get(Record, cid)
        if change in ('failure', 'incomplete'):
            p = copy.deepcopy(case.payload)
            if change == 'failure': p['failure'] = 'Tool failed'
            else: p['customer_turns_recorded'] = 0
            case.payload = p; db.commit(); review['case_digest'] = digest(p)
        elif change == 'changed_evidence': review['case_digest'] = 'stale'
        elif change == 'wrong_release': review['release_digest'] = 'other'
        elif change == 'critical': review['critical_failure'] = True
        else: review['reason'] = ''
        before = copy.deepcopy(case.payload)
        with pytest.raises(ValueError): record_stop_review(db, jid, review)
        assert db.get(Job, jid).status == 'blocked'
        assert db.get(Record, cid).payload == before
