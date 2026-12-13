from beta.presentation_context import manual_fare_option, model_tool_result


def test_only_new_manual_quote_may_suggest_contact_in_a_sales_turn():
    payload={'mode':'a'}
    cfg={'modes':{'a':{'proactive_contact':True}},'tools':['present'],'policy':{}}
    result={'status':'insufficient_data','quote_kind':'unpriced',
            'missing':['applicable_recorded_price_band'],'financial_terms':[]}
    def option(row=result, state=payload, config=cfg, timed=False, invited=False):
        return manual_fare_option(row,config,state,timed=timed,invited=invited)
    suggestion=option()
    assert suggestion['kind']=='contact_invitation'
    assert option(timed=True) is None
    assert option(invited=True) is None
    assert option(state=dict(payload,verified_contact={'status':'added'})) is None
    assert option(config=dict(cfg,tools=[])) is None
    assert option(config=dict(cfg,modes={'a':{'proactive_contact':False}})) is None
    assert option(row=dict(result,quote_kind='reference')) is None
    assert option(row=dict(result,missing=['actual_departure'])) is None
    view=model_tool_result('quote',{},result,fare_option=suggestion)
    assert view['optional_next_step']==suggestion and 'optional_next_step' not in result
    assert 'optional_next_step' not in model_tool_result('quote',{},result,fare_option=suggestion,prior_display={'id':'old'})
    assert 'optional_next_step' not in model_tool_result('quote',{},result,fare_option=suggestion,presentation_enabled=False)
