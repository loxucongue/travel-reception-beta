from copy import deepcopy

import pytest

from beta.catalog import Catalog
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_runtime import system_text
from beta.chat_quality import CHAT_DELIVERY, chat_candidate
from beta.consultation_candidate import consultation_candidate
from beta.presentation_context import model_tool_result
from scripts.chat_message_metrics import describe, historic_stats
from scripts.chat_quality_20261212 import link_intake_guidance


def test_chat_style_applies_to_each_mode_without_changing_authority():
    source=consultation_candidate(default_configuration('catalog'))
    before=deepcopy(source)
    cfg=chat_candidate(source)
    assert source==before
    assert cfg['modes']==before['modes'] and cfg['policy']==before['policy']
    assert cfg['tools']==before['tools']
    original = deepcopy(cfg['skills'])
    assert original['planning']['activate_on'].pop()=={'tool':'update_trip','arguments':{'field':'dates'}}
    assert original==before['skills']
    snap=compile_catalog_release(cfg,Catalog(),trial=True)
    for mode in cfg['modes']:
        message=system_text(snap,mode,{'trip':{}})
        assert message.count(CHAT_DELIVERY)==1
        assert 'customer_message' in CHAT_DELIVERY
        assert 'Markdown' in CHAT_DELIVERY
        assert ('sales_consultation' in message)==(mode=='sales')
    with pytest.raises(ValueError,match='Unreviewed method'):
        compile_catalog_release(cfg,Catalog(),trial=False)


def test_date_edits_load_the_scoped_method_without_calendar_calls():
    cfg=chat_candidate(consultation_candidate(default_configuration('catalog')))
    snap=compile_catalog_release(cfg,Catalog(),trial=True)
    def text(mode, field):
        action={'tool':'update_trip','arguments':{'field':field}}
        return system_text(snap,mode,{'trip':{},'current_turn_actions':[action]})
    assert 'sales_planning' in text('sales','dates')
    assert 'sales_planning' not in text('sales','party_size')
    for mode in set(cfg['modes'])-{'sales'}:
        assert 'sales_planning' not in text(mode,'dates')


def test_wrong_scope_fails_before_modification():
    cfg=consultation_candidate(default_configuration('catalog'))
    cfg['scoped_methods']['sales_consultation']['service_modes']=['platform']
    with pytest.raises(ValueError,match='scope'):
        chat_candidate(cfg)


def test_offer_options_keep_conditions_and_reference_the_original():
    result={'status':'success','financial_terms':[],'quote_record_id':'source',
            'conditional_offers':[{'offer_id':'a','group_type':'shared',
                                   'applies_when':{'children':0},'unresolved_customer_inputs':['children']}],
            'references':[{'offer_id':'b','group_type':'private'}]}
    before=deepcopy(result)
    view=model_tool_result('quote',{'product_id':'r'},result)
    assert result==before
    assert view['presentation_arguments']=={'kind':'quote','quote_source_id':'source','ids':['r']}
    options={o['offer_id']:o for o in view['fare_options']}
    assert options['a']['group_type']=='shared' and options['a']['unresolved_inputs']==['children']
    assert options['b']['basis']=='references' and options['b']['group_type']=='private'
    view['fare_options'][-1]['applies_when']['children']=3
    assert result==before
    unavailable={'status':'insufficient_data','financial_terms':[],'quote_record_id':'no-price'}
    assert 'presentation_arguments' not in model_tool_result('quote',{'product_id':'r'},unavailable)


def test_calendar_result_never_confirms_transport_or_leave():
    result={'status':'success','inclusive_calendar_days':8}
    view=model_tool_result('calculate_dates',{},result)
    assert 'leave needed' in view['scope_of_result']['not_verified']
    assert 'scope_of_result' not in result and view['inclusive_calendar_days']==8


def test_completed_years_do_not_overlap_the_next_policy_band():
    rows=[{'age_years':{'minimum_inclusive':65,'maximum_exclusive':75},'document':['permit']},
          {'age_years':{'minimum_inclusive':75},'document':['any']}]
    source={'status':'success','items':[{'facts':[{'key':'age','value':{'conditions':rows}}]}]}
    view=model_tool_result('read_catalog',{},source)
    result=view['items'][0]['facts'][0]['value']['conditions']
    assert result[0]['completed_years_inclusive']==[65,74]
    assert result[0]['document']==['permit'] and result[1]==rows[1]
    assert 'completed_years_inclusive' not in rows[0]


def test_coverage_belongs_to_each_returned_scope_and_is_never_a_price():
    from beta.advisor_context import _product_view, _service_view
    data={'status':'success','items':[
        {'kind':'route','id':'one','financial_terms':[{'kind':'tip'}]},
        {'kind':'route','id':'two','financial_terms':[{'kind':'room_supplement'}]},
        {'kind':'route','id':'partial'}]}
    rows=model_tool_result('read_catalog',{},data)['items']
    assert 'tip' not in rows[0]['charge_coverage']['not_documented_in_returned_terms']
    scope=rows[1]['charge_coverage']
    assert 'tip' in scope['not_documented_in_returned_terms']
    assert 'mandatory_or_optional' in scope['unknown_for_these_categories']
    assert 'charge_coverage' not in rows[2]
    assert all('charge_coverage' not in r for r in data['items'])
    ctx=_product_view({**data['items'][1],'not_loaded':[]})
    assert ctx['charge_coverage']==scope
    assert 'charge_coverage' not in _service_view(ctx)
    quote=model_tool_result('quote',{}, {'status':'success','financial_terms':[]})
    assert 'tip' in quote['charge_coverage']['not_documented_in_returned_terms']
    assert 'amount' not in quote


def test_model_gets_product_arguments_not_package_id_and_no_display_when_disabled():
    result={'status':'success','items':[{'id':'route','kind':'route','available_introductions':[{'id':'package'}]}]}
    view=model_tool_result('read_catalog',{},result)['items'][0]
    assert view['introduction_arguments_if_requested']=={'ids':['route'],'kind':'introduction'}
    assert 'itinerary_scope' not in result['items'][0]
    disabled=model_tool_result('read_catalog',{},result,presentation_enabled=False)
    assert 'introduction_arguments_if_requested' not in disabled['items'][0]


def test_style_diagnostics_are_offline_and_do_not_change_source():
    texts=['#1234','3-4 人','https://example.com/?a=1','好呀～😊','**好**','- A','### 标题','[a](https://example.org)']
    event={'private':False,'direction':'outgoing','attribution':'ai','attachment_count':0}
    cases=[{'timeline':[{**event,'text':s} for s in texts]+[
        {**event,'text':'**secret**','private':True},
        {**event,'text':'image','attachment_count':1},
        {**event,'text':'**not AI**','attribution':'manual'}]}]
    before=deepcopy(cases)
    result=historic_stats(cases)
    assert result['plain_messages']==describe(texts)
    assert result['plain_messages']['markdown_candidates']==4
    assert result['consecutive_ai_text']['count']==1 and cases==before
    assert describe([])['median'] is None


def test_source_link_is_limited_to_reviewed_product_versions():
    source={'id':'tibet-service','supplier_id':'s','destination_ids':['d'],
            'facts':[{'id':'policy','key':'age','status':'approved','audience':'customer',
                      'evidence':[{'sha256':'hash','pointer':'4-s4'}]}]}
    route={'supplier_id':'s','destination_ids':['d'],'evidence':[{'sha256':'hash','pointer':'4-s3'}],
           'shared_fact_refs':[],'facts':[]}
    catalog={'entities':[source]+[{**deepcopy(route),'id':'au-cn-'+key}
              for key in ('a10','b8','l8','p11','p9','w8','other')]}
    new=link_intake_guidance(catalog)['entities']
    assert all(r['shared_fact_refs'][0]['fact_ids']==['policy'] for r in new[1:-1])
    assert new[-1]['shared_fact_refs']==[] and catalog['entities'][1]['shared_fact_refs']==[]
    catalog['entities'][1]['supplier_id']='other'
    with pytest.raises(ValueError,match='route linkage'):
        link_intake_guidance(catalog)


@pytest.mark.parametrize('owner,status,expected',[
    ('current','running','failed'), ('current','completed','completed'), ('other','running','running')])
def test_interrupted_replay_retains_attempt_and_only_closes_its_inflight_turn(owner,status,expected):
    from types import SimpleNamespace
    from scripts.causal_replay_20261209 import pause_replay
    parent=SimpleNamespace(owner='current',status='running')
    child=SimpleNamespace(owner=owner,status=status,kind='evaluation_turn',result={'id':3})
    jobs={'p':parent,'c':child}
    db=SimpleNamespace(get=lambda cls, key:jobs[key])
    data={'parent_id':'p','pending':{'stage':'turn','job_id':'c'},'session_id':'current','failure':'ConnectTimeout'}
    pause_replay(db,data)
    assert parent.status=='paused' and child.status==expected and data['pending']['job_id']=='c'
    assert child.result['id']==3
    if expected=='failed':
        assert child.error=='ConnectTimeout' and not child.result['sent']
