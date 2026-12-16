from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path

import pytest
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_runtime import system_context, system_text, product_method_context
from beta.catalog_service import CatalogService
from beta.followup_schedule import due_time
from beta.catalog_actions import read_call


def miniature():
    proof=[dict(source_id='review',source_kind='operator_review')]
    ids={'first':'north','second':'north','other':'south'}
    rows=[dict(id=k,kind='destination',names={'en':k},source_version='v',evidence=proof,status='approved')
          for k in set(ids.values())]
    rows.extend(dict(id=k,kind='route',names={'en':k},source_version='v',evidence=proof,status='approved',
                     destination_ids=[v]) for k,v in ids.items())
    rule=dict(id='north-method',key='approach',kind='method',audience='customer',status='approved',
              value='NORTH_APPROACH',scope={'destination_ids':['north'],'service_modes':['sales']},evidence=proof)
    term=dict(id='solo',product_id='first',kind='room_supplement',description='Private timing example 8125',
              amount=8125,currency='CNY',unit='unknown',status='approved',audience='customer',evidence=proof)
    return compile_catalog_release(default_configuration('test'),
         dict(entities=rows,rules=[rule],financial_terms=[term]),trial=True)


def continued(*routes):
    return {'active_release_id':'r','last_text_discussion':{'release_id':'r','ids':list(routes),'message_id':'past'},
            'conversation_focus':{'progress':{'trigger':'guest_message'}}}


def test_unselected_but_discussed_route_loads_method_in_actual_system_input():
    snap=miniature()
    ctx=continued('first')
    initial=deepcopy(ctx)
    assert 'NORTH_APPROACH' in system_text(snap,'sales',ctx)
    assert 'NORTH_APPROACH' not in system_text(snap,'platform',ctx)
    assert initial==ctx
    methods,data=system_context(snap,'sales',ctx)
    assert methods[-1]['entity_ids']==['first']
    product=data['current_product_evidence']['products'][0]
    assert product['relationships']==['discussed_in_text_not_selected']
    assert 'financial_terms' not in product and '8125' not in str(product)
    assert read_call(snap,'read_catalog',product['charge_lookup'],mode='sales')['items'][0]['financial_terms'][0]['id']=='solo'


def test_product_method_survives_only_authorized_relevant_scope():
    s=miniature()
    def ids(ctx):
        return [m['entity_ids'] for m in product_method_context(s,'sales',ctx)]
    assert ids(continued('first','second'))==[['first','second']]
    assert ids(continued('other','first'))==[]
    assert ids({**continued('first'),'method_entity_ids':['other']})==[]
    assert ids({**continued('first'),'active_release_id':'stale'})==[]
    assert ids({'trip':{'recommended_routes':['first']}})==[]
    assert ids({'trip':{'discussing_routes':['first']}})==[['first']]
    shown={'last_single_product_display':{'product_id':'first','release_id':'r'},'active_release_id':'r'}
    assert ids(shown)==[['first']]
    assert ids({**shown,'active_release_id':'changed'})==[]
    assert ids({**continued('other'),'trip':{'selected_route':{'state':'known','value':'first'}}})==[]
    s['rules'].append({**s['rules'][0],'kind':'permission','id':'deny','key':'tool:read_catalog','value':False})
    assert ids(continued('first'))==[]


def test_new_selection_and_unpriced_variant_override_yesterdays_discussion():
    from beta.catalog_runtime import update_method_scope
    snap=miniature()
    ctx={**continued('other'),'method_entity_ids':[]}
    assert update_method_scope(ctx,'quote',{'product_id':'first'},{'status':'insufficient_data'})
    assert product_method_context(snap,'sales',ctx)[0]['entity_ids']==['first']
    assert update_method_scope(ctx,'update_trip',dict(field='selected_route',state='known',value='other'),{'status':'success'})
    assert product_method_context(snap,'sales',ctx)==[]
    assert not update_method_scope(ctx,'update_trip',dict(field='selected_route',state='known',value='first'),{'status':'conflict'})
    assert ctx['method_entity_ids']==['other']
    assert update_method_scope(ctx,'update_trip',dict(field='selected_route',state='known',value='first'),{'status':'success'})
    assert product_method_context(snap,'sales',ctx)[0]['entity_ids']==['first']


def test_permission_to_invite_and_timing_are_distinct():
    s=miniature()
    ctx={**continued('first'),'recorded_introductions':[{'product_id':'first','release_id':'r','complete':True}]}
    for mode, prior, can_invite in [('sales',[],True),('platform',[],False),('sales',[{'source_revision':5}],False)]:
        _, data=system_context(s,mode,{**ctx,'recorded_contact_invitations':prior})
        guest=data['conversation_focus']['current_guest']
        assert ('first_invitation' in guest['contact']) == can_invite
        assert guest['consultation_progress']['receipts'][0]['intro_seen']
    ctx['recorded_introductions'][0]['release_id']='archived'
    assert 'consultation_progress' not in system_context(s,'sales',ctx)[1]['conversation_focus']['current_guest']
    now=datetime(2026,12,16,12,tzinfo=timezone.utc)
    for purpose,delay in [('contact_invitation',180),('value_followup',15),('alternative_introduction',60)]:
        assert due_time(dict(timing='after_response',purpose=purpose),{},now,
                        mode=dict(contact_followup_minutes=180,value_followup_minutes=15))==now+timedelta(minutes=delay)


@pytest.fixture(scope='module')
def trial():
    # Real products remain private. Public tests above use isolated records.
    if not Path('private/sales-acceptance-20261215/language/trial/candidate.json').is_file():
        pytest.skip('Requires the pinned private rehearsal inputs')
    from scripts.tibet_advisor_20261216 import build
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv('MODEL_PROFILES','{}')
        yield build()


@pytest.mark.parametrize('mode,language',[('sales','zh'),('au_chinese','zh'),('sales','en'),('au_chinese','en')])
def test_all_tibet_packages_render_in_order_and_images_match_their_hash(trial,mode,language):
    service=CatalogService(trial['catalog'],mode=mode)
    mats={m['id']:m for m in trial['catalog']['materials']}
    routes=[e for e in trial['catalog']['entities'] if e['kind']=='route' and e['destination_ids']==['tibet']]
    assert len(routes)==18
    for route in routes:
        rid=route['id']
        reply=service.introduce([rid],display_language=language)
        assert reply['status']=='success'
        images=[m for m in reply['items'] if m['kind']=='material']
        assert all(t['value'].strip() and t['evidence'] for t in reply['items'] if t['kind']=='text')
        if rid.startswith('au-cn-'):
            assert [x['image_role'] for x in images]==['overview','scene','stay','vehicle']
            assert len(reply['items'])==10
            if language=='zh' and mode=='au_chinese':
                assert '车内座位' in reply['items'][-1]['value']
        else:
            assert not any(x.get('image_role') in ('stay','vehicle') for x in images)
        for item in images:
            m=mats[item['material_id']]
            assert rid in m['entity_ids'] and m['status']=='approved' and m['usage_permission']['value'] is True
            assert sha256(Path(m['blob_path']).read_bytes()).hexdigest()==m['sha256']


def test_guest_sees_date_for_each_rate_and_closure_is_not_an_unknown_price(trial):
    from datetime import date
    from beta.source_reply import fare_text
    s=CatalogService(trial['catalog'],today=date(2026,12,16),mode='sales')
    for children in (None,0):
        closed=s.quote('au-cn-l8','2027-03-23',4,children,'shared')
        assert '不開團' in fare_text(closed,False)
        assert '2027-03-23' in fare_text(closed,True)
        assert '不开团' in fare_text(closed,False,True)
        holiday=s.quote('au-cn-l8','2027-10-09',4,children,'shared')
        assert '不開團' not in fare_text(holiday,False)
        month=s.quote('au-cn-b8',None,2,children,'shared',{'start':'2027-03-01','end':'2027-03-31'})
        for en in (True,False):
            lines=fare_text(month,en).splitlines()
            assert any('03-04' in v and '7980' in v and '03-11' not in v for v in lines)
            assert any('03-11' in v and '9480' in v and '03-04' not in v for v in lines)


def test_expected_methods_and_sources_reach_context(trial):
    for pid in ('au-cn-p11','au-cn-p9','au-cn-l8','en-t6','jiangnan-5d','beijing-5d','winter-harbin-9'):
        ctx=continued(pid)
        methods,data=system_context(trial,'sales',ctx)
        assert any(m.get('method_id')=='tibet-sales-advisor' for m in methods)==(pid.startswith(('au-cn-','en-')))
        assert not any(m.get('method_id')=='tibet-sales-advisor' for m in system_context(trial,'platform',ctx)[0])
        if pid=='jiangnan-5d':
            assert '业务表' not in str(data) and '1100元' not in str(data)
        if pid=='au-cn-l8':
            assert 'departure_reference' in [f['key'] for f in data['current_product_evidence']['products'][0]['facts']]
    assert trial['config']['modes']['au_chinese']['contact_followup_minutes']==180
    assert 'contact_followup_minutes' not in trial['config']['modes']['sales']


def test_scheduled_picture_options_use_visible_references_only(trial):
    from beta.advisor_context import advisor_context
    route='au-cn-p11'
    ctx={**continued(route),'recorded_introductions':[{'product_id':route,'release_id':'r','complete':True}]}
    def get_options():
        product=advisor_context(trial,'sales',ctx)['products'][0]
        return [m['id'] for m in product.get('additional_pictures',{}).get('options',[])]
    assert get_options()==[]
    ctx['conversation_focus']['progress']['trigger']='scheduled_review'
    extras=get_options()
    service=CatalogService(trial['catalog'],mode='sales')
    all_media=set(service.entities[route]['material_ids'])
    package={item['material_id'] for lang in ('zh','en')
             for item in service.introduce([route],display_language=lang)['items'] if item['kind']=='material'}
    assert set(extras)==all_media-package and len(extras)==2
    ctx['recent_visible_topics']=[dict(product=route,media=[extras[0]])]
    assert get_options()==extras[1:]
    ctx['human_control']={'owner':'advisor'}
    assert get_options()==[]
    del ctx['human_control']
    ctx['recorded_introductions'][0]['complete']=False
    assert get_options()==[]
    ctx['recorded_introductions'][0].update(complete=True,release_id='archived')
    assert get_options()==[]


def test_concerns_keep_the_guest_words_visible_separately():
    snap=miniature()
    question=dict(topic='companion_review',status='open',source_id='message',quote='同行兩人')
    ctx={**continued('first'),'trip':{'pending_questions':[question]}}
    _,data=system_context(snap,'sales',ctx)
    assert data['conversation_focus']['current_guest']['concerns_to_review']==[question]


def test_tibet_advice_does_not_spill_into_the_other_three_regions_or_platform(trial):
    routes=[e for e in trial['catalog']['entities'] if e['kind']=='route' and e['status']=='approved']
    assert {d for e in routes for d in e['destination_ids']}=={'tibet','jiangnan','beijing','northeast-cn'}
    for route in routes:
        for mode in trial['config']['modes']:
            methods=product_method_context(trial,mode,continued(route['id']))
            matched=[m for m in methods if m['method_id']=='tibet-sales-advisor']
            expected=route['destination_ids']==['tibet'] and mode in ('sales','au_chinese','en_advisor')
            assert len(matched)==int(expected),(mode,route['id'])
    for route in ('jiangnan-5d','beijing-5d','winter-harbin-9'):
        assert not any(m['method_id']=='tibet-sales-advisor'
                       for m in product_method_context(trial,'sales',continued(route,'au-cn-p11')))


def test_search_hits_cannot_inject_an_unselected_destination_method(trial):
    from beta.evidence_projection import reference_configured_rules
    from beta.presentation_context import model_tool_result
    import json
    args={'query':'微包團 私人團 服務方式 導遊 司機','kinds':['knowledge'],'limit':5}
    raw=read_call(trial,'search_catalog',args,mode='sales')
    source=deepcopy(raw)
    method=next(r for r in trial['rules'] if r['id']=='tibet-sales-advisor')
    encoded=json.dumps(method['value'],ensure_ascii=False)
    assert encoded in json.dumps(raw,ensure_ascii=False)
    view=reference_configured_rules(model_tool_result('search_catalog',args,raw),[])
    assert encoded not in json.dumps(view,ensure_ascii=False)
    assert 'tibet-sales-advisor' in str(view) and raw==source
    previous=continued('jiangnan-5d')
    previous['retrieved_evidence']={'release_digest':trial['digest'],'sources':[
        {'tool':'search_catalog','arguments':args,'result':raw}]}
    def active(context):
        text=system_text(trial,'sales',context)
        return text.count(json.dumps(method['value'],ensure_ascii=False))
    assert active(previous)==0
    assert active({**previous,'method_entity_ids':['au-cn-p11']})==1
    assert active(continued('au-cn-p11'))==1
    assert active(continued('au-cn-p11','jiangnan-5d'))==0


def test_followup_review_changes_only_evidenced_route_facts(trial,tmp_path):
    from scripts.tibet_reviewed_catalog_20261216 import reviewed, ROOT
    from beta.advisor_context import advisor_context
    path=ROOT/'private/business-html-20261206/1.txt'
    after=reviewed(trial,path)
    assert after['digest']!=trial['digest'] and after['trial_only']
    assert {k:v for k,v in after['catalog'].items() if k!='entities'}=={
        k:v for k,v in trial['catalog'].items() if k!='entities'}
    expected={'jiangnan-5d':'單人團費和車輛座位數要另核','au-cn-p11':'這段有往返',
              'au-cn-w8':'逐日團期','au-cn-l8':'成本分攤明細'}
    pairs=zip(trial['catalog']['entities'],after['catalog']['entities'],strict=True)
    changes={new['id']:(old,new) for old,new in pairs if old!=new}
    assert changes.keys()==expected.keys()
    for rid,(old,new) in changes.items():
        assert new['facts'][:-1]==old['facts']
        fact=new['facts'][-1]
        assert expected[rid] in fact['value'] and fact['evidence'] and fact['scope']['product_ids']==[rid]
        for mode in ('sales','au_chinese'):
            product=advisor_context(after,mode,continued(rid))['products'][0]
            assert expected[rid] in str(product['facts'])
    changed=tmp_path/'different.txt'
    changed.write_text('edited')
    with pytest.raises(ValueError,match='changed'):
        reviewed(trial,changed)
