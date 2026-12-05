from copy import deepcopy
from beta.evidence_projection import reference_configured_rules


def test_only_exact_configured_rules_are_referenced_without_touching_original():
    global_rule={'id':'brand','key':'identity','value':'Company','scope':{},'evidence':[{'source_id':'v1'}]}
    different_source={**global_rule,'evidence':[{'source_id':'v2'}]}
    product_override={**global_rule,'id':'product-brand','scope':{'product_ids':['r']},'replaces':['brand']}
    payload={'items':[{'applicable_rules':[global_rule,different_source,product_override]}]}
    original=deepcopy(payload)
    result=reference_configured_rules(payload,[global_rule])
    assert result['items'][0]['applicable_rules']==[{'configured_rule_id':'brand'},different_source,product_override]
    assert payload==original
    result['items'][0]['applicable_rules'][1]['evidence'][0]['source_id']='edited'
    assert payload==original


def test_empty_or_different_mode_rules_do_not_remove_content():
    rule={'id':'sales-only','scope':{'service_modes':['sales']},'value':'Invite when appropriate'}
    payload={'applicable_rules':[rule]}
    assert reference_configured_rules(payload,[])==payload
    assert reference_configured_rules({'facts':[{'key':'text','value':'configured_rule_id'}]},[rule])=={'facts':[{'key':'text','value':'configured_rule_id'}]}
