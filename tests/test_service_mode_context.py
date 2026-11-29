import json
from copy import deepcopy

from beta.catalog import Catalog
from beta.catalog_release import default_configuration, compile_catalog_release
from beta.catalog_runtime import prompt


def test_invitation_permission_is_precise_without_changing_mode_or_tools():
    cfg=default_configuration('test')
    snapshot=compile_catalog_release(cfg,Catalog().model_dump(mode='json'),trial=True)
    before=deepcopy(snapshot)
    for mode,allowed in [('sales',True),('platform',False)]:
        context=json.loads(prompt(snapshot,mode).splitlines()[-1])
        projected=context['service_mode']
        assert projected['may_invite_external_contact'] is allowed
        assert 'proactive_contact' not in projected
        assert 'name' not in projected
        assert projected['goal']==cfg['modes'][mode]['goal']
        assert projected['response_style']==cfg['modes'][mode]['response_style']
        assert context['enabled_tools']==cfg['tools']
    assert snapshot==before


def test_custom_business_mode_instructions_are_preserved():
    cfg=default_configuration('test')
    cfg['modes']['sales']['goal']='自定义业务目标，不应被英文默认配置覆盖'
    cfg['modes']['sales']['response_style']='客户需要详细解释时充分说明'
    snap=compile_catalog_release(cfg,Catalog().model_dump(mode='json'),trial=True)
    context=json.loads(prompt(snap,'sales').splitlines()[-1])
    assert context['service_mode']['goal']==cfg['modes']['sales']['goal']
    assert context['service_mode']['response_style']==cfg['modes']['sales']['response_style']
