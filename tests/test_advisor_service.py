import pytest

from beta.advisor_service import groups
from beta.turn_brief import tool_menu, decode_action
from beta.advisor_delivery import visible_contracts
from beta.catalog_release import compile_catalog_release, release_tool_contracts
from test_advisor_delivery import agent
from test_advisor_execution_receipts import env
from test_guided_delivery import fixture_data, records


def trial():
    config,graph=fixture_data()
    d=config['delivery_choices']
    d['self_service']=True
    d['short_replies']={'party':{'topic':'party_size','text':{'zh_hant':'幾位？','zh_hans':'几位？','en':'How many?'}}}
    d['answers']={k:v for k,v in d['answers'].items() if not v.get('promise_here')}
    return compile_catalog_release(config,graph,trial=True)


def test_immediate_service_trial_does_not_offer_or_accept_deferred_work(env):
    snap=trial()
    cfg=snap['config']
    offered=tool_menu(visible_contracts(release_tool_contracts(snap),cfg,'sales',{}),cfg,{})
    menu={t['function']['name']:t['function']['parameters']['properties'] for t in offered}
    assert 'invitation' not in menu['present']
    assert not any('commitment' in menu[k] for k in ('present','consult_guest'))
    assert 'show_detail' in menu
    with env[0]() as db:
        e=agent(db,snap)
        result=e.execute('present',dict(kind='consultation',customer_message='I will check.',
            commitment=dict(channel='here',excerpt='I will check.')),'bad')
        assert result['status']=='not_applicable' and not records(db,'deliverable')
        _,args,error=decode_action('show_detail',dict(product_id='route',section='absent',display_language='en'),offered)
        assert not error
        assert e.execute('present',args,'unavailable')['status']=='insufficient_data'
        assert not records(db,'presentation')
        assert decode_action('show_detail',dict(product_id='route',section='stay',display_language='en',
                             text='my words'),offered)[2]


def test_no_guessing_a_caption_or_an_unsupported_claim():
    picture=dict(kind='material',material_id='a',image_role='scene',id='image')
    caption=dict(kind='text',fact_id='f',fact_key='introduction_copy',evidence=[{}],value='caption',id='copy')
    for bad in [dict(caption,evidence=[]),dict(caption,qualifying_facts=['condition']),dict(caption,fact_key='price')]:
        assert not groups(dict(status='success',items=[picture,bad,caption]))
    got=groups(dict(status='success',items=[picture,caption,dict(picture,material_id='b'),caption]))
    assert got['scene']['material_ids']==['a'] and got['scene_2']['material_ids']==['b']


def test_optional_question_is_localized_recorded_and_cannot_bypass_invitation(env):
    snap=trial()
    cfg=snap['config']
    offered=tool_menu(visible_contracts(release_tool_contracts(snap),cfg,'sales',{}),cfg,{})
    for locale,expected in [('en','How many?'),('zh_hans','几位？'),('zh_hant','幾位？')]:
        name,args,error=decode_action('quick_reply',dict(choice='party',locale=locale),offered,cfg)
        assert not error and name=='present' and args['asked_for']==['party_size']
        assert args['customer_message']==expected
    for bad in [dict(choice='party',locale='en',invitation='line'),dict(choice='unknown',locale='en'),
                dict(choice='party',locale='en',customer_message='Invented'),dict(choice='party',locale='unknown')]:
        assert decode_action('quick_reply',bad,offered,cfg)[2]['displayed'] is False
    with env[0]() as db:
        e=agent(db,snap)
        result=e.execute(name,args,'ask')
        assert result['status']=='success'


@pytest.mark.parametrize('bad',['product_id','modes','public_digest','fact_ids',None])
def test_adjacent_terms_keep_source_and_scope(bad):
    from scripts.field_candidate import bundle_terms
    common=dict(product_id='r', modes=['sales'], public_digest='sha', fact_ids=['a'], fields_only=True)
    docs=dict(common,text={'en':'Terms'}, dimensions=['age'])
    review=dict(common,text={'en':'Boundary'}, dimensions=['eligibility'])
    values={'age_documents_X':docs,'age_review_X':review}
    if bad:
        review[bad]='different'
        with pytest.raises(ValueError):
            bundle_terms(values)
        assert docs['text']['en']=='Terms'
    else:
        assert bundle_terms(values)==1
        assert docs['text']=={'en':'Terms\nBoundary'}
        assert docs['dimensions']==['age','eligibility']


def test_only_background_projection_changes():
    from beta.advisor_service import desk_projection
    info={'kind':'route','overnight_sequence':{'nights':[]},'facts':[{'key':'group_terms'},{'key':'scope'}]}
    data={'current_product_evidence':{'products':[info]},'retrieved_evidence':{'lookup':info.copy()}}
    view=desk_projection(data)
    assert view['retrieved_evidence']==data['retrieved_evidence']
    assert view['current_product_evidence']['products'][0]['facts']==[{'key':'scope'}]
    assert len(info['facts'])==2 and 'overnight_sequence' in info
    assert view['current_product_evidence']['products'][0]['overnight_sequence']==info['overnight_sequence']


def test_share_requires_two_separately_supported_photos_in_source_order():
    def pair(role):
        return [dict(kind='material',material_id=role,image_role=role,id=role),
                dict(kind='text',fact_id=role+'-text',fact_key='introduction_copy',
                     evidence=[{}],value=role+' caption',id=role+'-copy')]
    intro=dict(status='success',items=pair('overview')+pair('scene'))
    share=groups(intro)['share_overview']
    assert share['text']=='overview caption\n\nscene caption'
    assert share['fact_ids']==['overview-text','scene-text']
    assert share['material_ids']==['overview','scene']
    intro['items'][-1]['evidence']=[]
    assert 'share_overview' not in groups(intro)


def test_timer_only_offers_reviewed_benefits_and_keeps_channel_scope():
    from beta.advisor_service import scheduled_menu,short_menu
    cfg=trial()['config']
    opts=cfg['delivery_choices']['short_replies']
    opts['save']={'topic':'','after_quote':True,'text':{'en':'A short note'}}
    wait={'function':{'name':'wait'}}
    assert scheduled_menu([short_menu(cfg,{}),wait],cfg)==[wait]
    menu=scheduled_menu([short_menu(cfg,{'invitation':{'enum':['line']}},price_seen=True),wait],cfg)
    assert menu[0]['function']['parameters']['properties']['choice']['enum']==['save']
    choice=dict(choice='save',locale='en')
    assert decode_action('quick_reply',choice,menu,cfg)[2]
    assert decode_action('quick_reply',dict(choice,invitation='wechat'),menu,cfg)[2]
    _,args,error=decode_action('quick_reply',dict(choice,invitation='line'),menu,cfg)
    assert not error and args['customer_message']=='A short note' and args['invitation']=='line'


def test_stay_locations_merge_only_adjacent_nights_and_fail_closed():
    from beta.advisor_service import overnight_text
    city={'hotel-A':{'en':'A'},'hotel-B':{'en':'B'}}
    days=[dict(day=i,overnight=dict(value=v,state='known')) for i,v in enumerate(
        ('hotel-A','hotel-B','hotel-B','hotel-A',None),1)]
    itinerary={'days':days,'overnight_sequence':{'status':'success'}}
    assert overnight_text(itinerary,city,'en').startswith('Night 1 in A, Nights 2–3 in B, Night 4 in A.')
    assert overnight_text(itinerary,city,'zh_hans') is None
    days[2]['overnight']['value']='new label'
    assert overnight_text(itinerary,city,'en') is None
    days[2]['overnight'].update(state='unknown',value='hotel-B')
    assert overnight_text(itinerary,city,'en') is None


def test_catalogue_rejects_unstaffed_promises():
    config,graph=fixture_data()
    config['delivery_choices']['self_service']=True
    with pytest.raises(ValueError):
        compile_catalog_release(config,graph,trial=True)
