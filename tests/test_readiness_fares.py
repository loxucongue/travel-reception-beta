from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_service import CatalogService
from beta.config import digest
from beta.readiness import inspect_catalog, Probe, quote_preview
from test_introduction import catalog
from test_reference_prices import graph


def probe(cfg,data,root,**kw):
    body=Probe(**{'mode':'platform','as_of':'2026-12-12','language':'zh',**kw})
    return inspect_catalog(compile_catalog_release(cfg,data,trial=True),body,root)['rows'][0]


def test_direct_fee_checks_language_permission_and_current_text(tmp_path):
    cfg=default_configuration('demo')
    data=catalog()
    fact=data['entities'][0]['facts'][0]
    fact.update(key='included',value='酒店早餐')
    public=CatalogService(data,mode='platform').entities['r']['facts'][0]
    cfg['direct_text_approvals']=[dict(mode='platform',language='zh',product_id='r',fact_id='a',public_digest=digest(public))]
    result=probe(cfg,data,tmp_path)
    assert result['fee_preview']=={'included':'團費包含 酒店早餐'}
    for mode in ('sales','platform'):
        assert not probe(cfg,data,tmp_path,mode=mode,language='en')['fee_preview']
    assert not probe(cfg,data,tmp_path,mode='sales')['fee_preview']
    for tool in ('read_catalog','present'):
        cfg['tools'].remove(tool)
        blocked=probe(cfg,data,tmp_path)
        assert not blocked['coverage'] and not blocked['fee_preview']
        cfg['tools'].append(tool)
    fact['value']='新条件'
    assert not probe(cfg,data,tmp_path)['fee_preview']


def test_trial_card_never_promotes_reference_or_bypasses_display_permission(tmp_path):
    cfg=default_configuration('demo')
    data=graph().model_dump(mode='json')
    def check(**kw):
        return probe(cfg,data,tmp_path,departure='2027-03-10',**kw)
    assert probe(cfg,data,tmp_path)['quote_preview'] is None
    result=check()
    card=result['quote_preview']
    ref,=card['references']
    assert not card['offers'] and 'total' not in ref and ref['reference_total']=='15160'
    assert ref['validity_state']=='year_unconfirmed' and ref['unconfirmed_conditions']
    assert 'PRIVATE' not in str(result) and 'supplier-sheet' not in str(result)
    assert not check(children=1)['quote_preview']['references']
    cfg['tools'].remove('present')
    hidden=check()
    assert hidden['quote_preview'] is None and hidden['reference_count']==1
    cfg['tools'].append('present')
    cfg['tools'].remove('quote')
    assert check()['quote_preview'] is None and check()['quote_status'] is None


def test_card_limits_content_to_visible_fields_and_retains_unknown_coverage():
    card=quote_preview({'offers':[dict(amount='90',total='180',eligibility={'source':'PRIVATE'},
                                      calculation={'internal':'PRIVATE'})],
                        'financial_terms':[dict(description='Optional only',evidence=['PRIVATE'])],
                        'fare_coverage':{'included':{'state':'documented','facts':[
                           dict(value='PRIVATE',status='approved',audience='internal'),
                           dict(value='Meals',status='approved',audience='customer',qualifying_facts=['PRIVATE'])]}}})
    assert 'PRIVATE' not in str(card)
    assert card['offers'][0]['total']=='180' and card['financial_terms']==[{'description':'Optional only'}]
    missing,meals=card['fare_coverage']['included']['facts']
    assert missing=={} and meals['qualifying_facts']==[True]


def test_dated_quote_keeps_fare_unit_conditions_and_explains_gaps(tmp_path):
    cfg=default_configuration('demo')
    data=graph(kind='retail',reference_terms=None,valid_from='2027-03-01',valid_until='2027-04-01',
               eligibility={'weekdays':[5],'minimum_notice_days':30,'status':'approved',
                            'evidence':[{'source_id':'internal-note','source_kind':'business_document'}]}).model_dump(mode='json')
    def day(value='2027-03-20',**kw):
        return probe(cfg,data,tmp_path,departure=value,**kw)
    valid=day()
    offer,=valid['quote_preview']['offers']
    assert offer['total']=='15160' and offer['unit']=='person' and offer['party_size']==2
    assert offer['eligibility']['weekday_names']==['Saturday'] and offer['eligibility']['minimum_notice_days']==30
    assert valid['quote_gaps']==[] and 'internal-note' not in str(valid)
    for response,reason in [(day(children=1),'child_price'),(day('2027-03-25'),'departure_weekday'),
                            (day(as_of='2027-03-18'),'minimum_notice_days')]:
        assert not response['quote_preview']['offers'] and reason in response['quote_gaps']
        assert '15160' not in str(response)


def test_rehearsal_binds_profile_without_reinterpreting_catalogue(tmp_path,monkeypatch):
    import json
    from scripts import advisor_replay_check as script
    from beta.providers import public_profile
    import pytest
    cfg=default_configuration('demo')
    cfg['provider']='flash_quality'
    profiles={'flash_quality':{'model':'deepseek-flash','protocol':'openai','thinking':'enabled','reasoning_effort':'low'}}
    monkeypatch.setenv('MODEL_PROFILES','{}')
    graph_data=catalog()
    old=compile_catalog_release(cfg,graph_data,trial=True)
    report={'digest':old['digest'],'stats':{'issues':[]}}
    for file,data in [('configuration',cfg),('catalog',graph_data),('report',report),('profiles',profiles)]:
        (tmp_path/(file+'.json')).write_text(json.dumps(data),'utf8')
    monkeypatch.setenv('MODEL_PROFILES',json.dumps(profiles))
    case=dict(source_conversation_id=42,privacy_review='reviewed',semantic_replay_review='reviewed',
              timeline=[{}],turns=['sample'],turn_times=['2026-12-12'],mode='sales',incoming_attachment_count=0)
    spec=public_profile('flash_quality')
    monkeypatch.setattr(script.existing,'SOURCE',tmp_path)
    monkeypatch.setattr(script.existing,'check_source',lambda:dict(model_spec=spec,cases=[case]))
    monkeypatch.setattr(script,'CASES',['42-1'])
    snap,tapes=script.freeze_trial(tmp_path)
    assert snap['digest']!=old['digest'] and snap['catalog']==old['catalog'] and snap['model_spec']==spec
    case['privacy_review']='unreviewed'
    with pytest.raises(ValueError,match='unreviewed'):
        script.freeze_trial(tmp_path)
    case['privacy_review']='reviewed'
    spec['reasoning_effort']='high'
    with pytest.raises(ValueError,match='Model settings'):
        script.freeze_trial(tmp_path)
