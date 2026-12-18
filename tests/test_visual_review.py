"""Image reviews have no authority to change an itinerary or usage rights."""
from copy import deepcopy
from hashlib import sha256

import pytest

from beta.catalog import Catalog
from beta.catalog_release import compile_catalog_release, default_configuration
from scripts.lifecycle_claim_review import fingerprint
from scripts.review_guided_photos import SOURCE, build


def photo(tmp_path):
    blob = b'visual proof'
    key = sha256(blob).hexdigest()
    (tmp_path/key).write_bytes(blob)
    graph = Catalog(materials=[dict(id='photo',sha256=key,mime_type='image/jpeg',
        blob_path='data/blobs/'+key,caption='Day three',status='imported',
        evidence=[dict(source_kind='business_document',source_id='original')])])
    base = compile_catalog_release(default_configuration('test'), graph, trial=True)
    row = dict(id='photo',sha256=fingerprint(base['catalog']['materials'][0]),
               blob_sha256=key,caption='A snowy peak',reason='Visible subject')
    return base, dict(base_digest=base['digest'],trial_only=True,business_approved=False,
                      groups=[],materials=[row])


def test_photo_review_is_separate_and_keeps_usage_and_original_evidence(tmp_path):
    base,review = photo(tmp_path)
    original = deepcopy(base)
    result, decisions = build(base,review,tmp_path)
    assert decisions[0]['business_approved'] is False and result['trial_only']
    assert original == base and base['digest'] != result['digest']
    picture = result['catalog']['materials'][0]
    assert picture['caption']=='A snowy peak' and picture['status']=='imported'
    assert picture['usage_permission']['state']=='unknown'
    assert [proof['source_id'] for proof in picture['evidence']]==['original',SOURCE.name]


@pytest.mark.parametrize('bad', ['old_graph','new_blob','changed_caption','live','duplicate'])
def test_photo_review_cannot_apply_to_another_version_or_file(tmp_path,bad):
    base,review = photo(tmp_path)
    row = review['materials'][0]
    if bad=='old_graph':
        review['base_digest']='stale'
    elif bad=='new_blob':
        (tmp_path/row['blob_sha256']).write_bytes(b'changed')
    elif bad=='changed_caption':
        row['sha256']='changed'
    elif bad=='live':
        review['business_approved']=True
    else:
        review['materials'].append(row)
    with pytest.raises(ValueError):
        build(base,review,tmp_path)
