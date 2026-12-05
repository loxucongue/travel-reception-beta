from copy import deepcopy
import hashlib
import json

import pytest

from beta.catalog import Catalog, Entity, CatalogFact
from beta.catalog_service import CatalogService
from scripts.lifecycle_activity_review import apply_activity_review


def source():
    proof={'source_id':'supplier-day','source_kind':'business_document'}
    f=CatalogFact(id='activities',key='activities',value='Lake A; Museum B',
        evidence=[proof],status='approved',audience='customer')
    g=Catalog(entities=[Entity(id='day',kind='module',names={'en':'day'},
        evidence=[proof],source_version='1',status='approved',facts=[f])])
    raw=json.dumps(f.model_dump(mode='json'),ensure_ascii=False,sort_keys=True)
    review={'trial_only':True,'business_approved':False,'items':[{'module_id':'day','fact_id':'activities',
        'fact_sha256':hashlib.sha256(raw.encode('utf8')).hexdigest(),
        'labels':['Lake A','Museum B'],'reason':'Developer verified positive list in this fixture'}]}
    return g,review


def test_explicit_review_adds_derived_labels_without_rewriting_original():
    g,r=source();original=deepcopy(g.entities[0].facts[0])
    decisions=apply_activity_review(g,r)
    assert g.entities[0].facts[0]==original
    assert g.entities[0].facts[1].value==['Lake A','Museum B']
    assert decisions[0]['source_fact']==original.model_dump(mode='json')
    assert not decisions[0]['business_approved']
    with pytest.raises(ValueError,match='already exist'):apply_activity_review(g,r)


def test_source_drift_or_invented_span_requires_review():
    g,r=source();g.entities[0].facts[0].value='Lake C; Museum B'
    with pytest.raises(ValueError,match='source changed'):apply_activity_review(g,r)
    g,r=source();r['items'][0]['labels']=['Lake C']
    with pytest.raises(ValueError,match='original span'):apply_activity_review(g,r)


def test_real_migration_not_old_diagnostic_contains_shared_stops():
    from scripts.lifecycle_catalog import lifecycle_catalog
    g,manifest=lifecycle_catalog()
    assert len(manifest['activity_review']['decisions'])==20
    result=CatalogService(g).compare(['peach_9d_2027','peach_11d_2027'],['itinerary'])['itinerary_comparison']
    shared={item['label']:item['occurrences'] for item in result['shared']}
    assert shared['卡若拉冰川']['peach_9d_2027'][0]['day']==7
    assert shared['卡若拉冰川']['peach_11d_2027'][0]['day']==7
    assert shared['扎什伦布寺']['peach_9d_2027'][0]['day']==8
    assert shared['扎什伦布寺']['peach_11d_2027'][0]['day']==10
    differences={item['label']:item for item in result['differences']}
    assert differences['珠峰大本营']['state']=='not_documented_for_all_options'
    assert differences['珠峰大本营']['unknown_options']==['peach_9d_2027']
