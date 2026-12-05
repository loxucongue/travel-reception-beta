import json
from datetime import date
from pathlib import Path

import pytest

from beta.catalog_service import CatalogService
from scripts.lifecycle_catalog import lifecycle_catalog
from scripts.lifecycle_reference_review import apply_reference_review, source_hash
from test_reference_prices import graph


def test_actual_source_migration_preserves_twenty_records_and_all_uncertainty():
    g,manifest=lifecycle_catalog()
    decisions=manifest['reference_price_review']['decisions']
    assert len(decisions)==20
    for decision in decisions:
        old,new=decision['original'],decision['replacement']
        assert old['conditions'] and new['reference_terms']['exclusions']
        assert old['amount']==new['amount'] and old['evidence']==new['evidence']
        assert old['valid_from']==new['valid_from'] and old['valid_until']==new['valid_until']
        assert decision['business_approved'] is False
    service=CatalogService(g,today=date(2026,12,5))
    yunnan=service.quote('yunnan_tw_8d','2027-07-15',2,0,'shared')
    assert not yunnan['offers']
    assert yunnan['references'][0]['amount']=='8980'
    assert yunnan['references'][0]['reference_total']=='17960'
    assert yunnan['references'][0]['validity_state']=='year_unconfirmed'
    assert service.quote('yunnan_tw_8d','',2,0,'shared')['references'][0]['unconfirmed_conditions']
    for party,children,group in [(1,0,'shared'),(3,1,'shared'),(7,0,'shared'),(2,0,'private')]:
        assert not service.quote('yunnan_tw_8d','2027-07-15',party,children,group)['references']
    beijing=service.quote('beijing_micro_5d','2027-03-15',2,0,'private')
    assert not beijing['offers'] and len(beijing['references'])==1
    assert beijing['references'][0]['amount']=='5780'
    assert beijing['references'][0]['date_applicability']=='not_confirmed'
    assert not service.quote('beijing_micro_5d','2028-03-15',2,0,'private')['references']
    ali=service.quote('tibet_ali_15d','2027-10-10',2,0,'shared')
    assert not ali['offers'] and not ali['references']
    assert ali['status']=='needs_customer_confirmation'
    assert not ali['missing']  # source is complete; the customer has not confirmed yet
    assert len(ali['customer_prerequisites'])==1
    assert ali['customer_prerequisites'][0]['product_id']=='tibet_ali_15d'


def fixture():
    g=graph();p=g.prices[0];p.kind='retail';p.reference_terms=None
    raw=p.model_dump(mode='json')
    entry={'price_id':p.id,'sha256':source_hash(raw),'reason':'review',
           'terms':{'description':'Standard adults','months':[],
                    'unconfirmed':['year'],'exclusions':[]}}
    return g,{'trial_only':True,'business_approved':False,'entries':[entry]}


def test_changed_source_and_ineligible_source_cannot_be_silently_converted():
    g,r=fixture();g.prices[0].amount+=1
    with pytest.raises(ValueError,match='source changed'):apply_reference_review(g,r)
    g,r=fixture();r['entries'][0]['party_min']=1
    with pytest.raises(ValueError,match='broaden'):apply_reference_review(g,r)
    g,r=fixture();r['business_approved']=True
    with pytest.raises(ValueError,match='rehearsal'):apply_reference_review(g,r)
    g,r=fixture();r['entries']*=2
    with pytest.raises(ValueError,match='Duplicate'):apply_reference_review(g,r)
    assert g.prices[0].kind=='retail'  # no partial mutation on rejected review


def test_review_manifest_is_in_the_replay_fingerprint():
    from scripts.run_lifecycle_population import runtime_fingerprint
    files=runtime_fingerprint()['files']
    assert 'scripts/lifecycle_reference_review.py' in files
    assert 'docs/flash-hardening-20261205/reference-price-review.json' in files
