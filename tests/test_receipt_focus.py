from copy import deepcopy
import pytest
from beta.advisor_service import practice_for_turn,desk_projection
from beta.catalog_release import compile_catalog_release
from test_advisor_service import trial


def rule():
    return dict(modes=['sales'],products=['route'],after_intro='Listen',after_question='Follow their answer',
                after_quote='Help with the next step')


def test_practice_requires_one_active_product_and_real_receipts():
    data=dict(active_release_id='r',recorded_introductions=[dict(product_id='route',release_id='r',complete=True)])
    progress=dict(trigger='guest_message')
    def advice(routes=('route',),mode='sales'):
        return practice_for_turn([rule()],mode,data,dict(progress=progress),[dict(id=k) for k in routes])
    assert advice()['method']=='Listen'
    assert not advice(('route','other')) and not advice(('unknown',)) and not advice(mode='platform')
    progress['advisor_side']=dict(recent_replies=[dict(questions=['party_size'])])
    assert advice()['method']=='Follow their answer'
    data['recent_quote_displays']=[dict(product_id='route',release_id='r',has_price=False)]
    assert advice()['stage']=='after_question'
    data['recent_quote_displays'][0].update(has_price=True,release_id='stale')
    assert advice()['stage']=='after_question'
    data['recent_quote_displays'][0]['release_id']='r'
    assert advice()['stage']=='after_question' and advice()['price_seen_before']
    progress['advisor_side']['recent_replies'][0]['questions']=['composition']
    assert advice()['stage']=='after_question'
    progress['advisor_side']['recent_replies'][0]['questions']=[]
    assert advice()['stage']=='after_quote'
    progress['trigger']='scheduled_review'
    assert not advice()
    progress['trigger']='guest_message'
    data['recorded_introductions'][0]['complete']=False
    assert not advice()


def test_conflicting_or_misscoped_guidance_is_rejected_at_build():
    src=trial()
    cfg=src['config']
    cfg['delivery_choices']['practice']=[rule()]
    assert compile_catalog_release(cfg,src['catalog'],trial=True)['trial_only']
    for bad in [rule(),dict(rule(),products=['missing']),dict(rule(),modes=['other'])]:
        cfg['delivery_choices']['practice']=[rule(),bad]
        with pytest.raises(ValueError):
            compile_catalog_release(cfg,src['catalog'],trial=True)


def test_old_complete_intro_only_loses_duplicate_metadata_in_projection():
    picture=dict(id='i',kind='material',material_id='image',reference={'caption':'file name'})
    text=dict(id='v',kind='text',fact_id='f',value='Full approved wording',evidence=['source'])
    result=dict(kind='introduction',complete=True,items=[picture,text],presentation_id='p',
                product_id='route',shown_indices=[0,1])
    src=dict(tool='present',result=result)
    data=dict(active_release_id='r',recorded_introductions=[dict(id='p',complete=True,release_id='r',product_id='route')],
              retrieved_evidence=dict(sources=[src]))
    saved=deepcopy(data)
    view=desk_projection(data)
    items=view['retrieved_evidence']['sources'][0]['result']['items']
    assert items==[dict(id='i',kind='material',material_id='image'),
                   dict(id='v',kind='text',fact_id='f',value='Full approved wording')]
    assert saved==data
    src['requested_now']=True
    assert desk_projection(data)==data
    src['requested_now']=False
    data['active_release_id']='new'
    assert desk_projection(data)==data
    data['active_release_id']='r'
    result['shown_indices']=[0]
    assert desk_projection(data)==data
