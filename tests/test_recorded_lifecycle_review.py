import hashlib
import json

import pytest
from beta.db import Job, factory, initialize, put
from scripts.review_recorded_lifecycle import source_bundle


def setup_source(tmp_path):
    engine, sessions = factory('sqlite:///' + str(tmp_path / 'review.db'))
    initialize(engine)
    raw = json.dumps([{'id': 'case', 'rubric': 'Keep original criteria'}]).encode()
    (tmp_path / 'suite.json').write_bytes(raw)
    with sessions() as db:
        release = put(db, 'release', {'digest': 'frozen-release'})
        job = Job(id='source-job', kind='evaluation', owner=release.id, status='blocked',
                  dedup_key='source-job', payload={'release_id': release.id, 'business_time': '2026-11-28T12:00:00+08:00'})
        db.add(job)
        result = put(db, 'evaluation_case', {'case_id': 'case', 'dialogue': [{'input': 'hello', 'output': 'answer'}],
                     'failure': 'Evaluator truncated', 'model_assessment': None}, owner=job.id)
        db.commit()
        result_id = result.id
    receipt = {'suite_file': 'suite.json', 'suite_sha256': hashlib.sha256(raw).hexdigest(),
               'release_digest': 'frozen-release'}
    (tmp_path / 'population-source-job.json').write_text(json.dumps(receipt))
    return sessions, result_id


def test_supplementary_bundle_keeps_original_failure_and_immutable_copy(tmp_path):
    sessions, rid = setup_source(tmp_path)
    from beta.db import Record
    with sessions() as db:
        bundle = source_bundle(db, rid, tmp_path)
        bundle['result']['dialogue'][0]['output'] = 'changed only locally'
        assert db.get(Record, rid).payload['dialogue'][0]['output'] == 'answer'
        assert bundle['original_failure'] == 'Evaluator truncated'
        assert bundle['case']['rubric'] == 'Keep original criteria'
        assert bundle['business_time'].startswith('2026-11-28')


@pytest.mark.parametrize('tamper', ['suite', 'release', 'running'])
def test_review_rejects_changed_or_active_source(tmp_path, tamper):
    sessions, rid = setup_source(tmp_path)
    with sessions() as db:
        if tamper == 'suite':
            (tmp_path / 'suite.json').write_text('[]')
        elif tamper == 'release':
            path = tmp_path / 'population-source-job.json'
            receipt = json.loads(path.read_text()); receipt['release_digest'] = 'different'
            path.write_text(json.dumps(receipt))
        else:
            db.get(Job, 'source-job').status = 'running'; db.commit()
        with pytest.raises(ValueError):
            source_bundle(db, rid, tmp_path)
