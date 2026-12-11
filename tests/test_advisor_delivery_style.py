from copy import deepcopy
from scripts.advisor_delivery_style_20261211 import delivery_style


def test_style_trial_cannot_change_tools_facts_contact_policy_or_skills():
    cfg = {'name': 'baseline', 'modes': {
        'platform': {'response_style': 'old', 'contact_capture': False, 'goal': 'consult'},
        'sales': {'response_style': 'old', 'contact_capture': True, 'goal': 'voluntary contact'}},
        'tools': ['read_catalog', 'present'], 'skills': {'contact': {'instructions': 'existing'}},
        'policy': {'limit': 3}}
    original = deepcopy(cfg)
    output = delivery_style(cfg)
    assert cfg == original
    for name in cfg['modes']:
        assert output['modes'][name]['response_style'] != cfg['modes'][name]['response_style']
        output['modes'][name]['response_style'] = cfg['modes'][name]['response_style']
    output['name'] = cfg['name']
    assert output == cfg
