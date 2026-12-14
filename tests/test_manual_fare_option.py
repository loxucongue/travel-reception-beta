from beta.presentation_context import manual_fare_option, model_tool_result


def test_only_new_manual_quote_may_suggest_contact_in_a_sales_turn():
    payload={'mode':'a'}
    cfg={'modes':{'a':{'proactive_contact':True}},'tools':['present'],'policy':{}}
    result={'status':'insufficient_data','quote_kind':'unpriced',
            'missing':['applicable_recorded_price_band'],'financial_terms':[]}
    def option(row=result, state=payload, config=cfg, timed=False, invited=False):
        return manual_fare_option(row,config,state,timed=timed,invited=invited)
    suggestion=option()
    raw={k:v for k,v in result.items() if k!='financial_terms'}
    raw['query_party_bounds']={'min':3,'max':5}
    view=model_tool_result('quote',{},raw,fare_option=option(row=raw))
    assert view['optional_next_step']==suggestion
    assert view['party_scope']['final_count'] is None
    assert 'financial_terms' not in view and 'presentation_arguments' not in view
    assert 'optional_next_step' not in raw
    assert 'optional_next_step' not in model_tool_result('quote',{},raw,fare_option=suggestion,prior_display={'id':'old'})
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


def test_manual_quote_uses_only_authorized_guest_coverage():
    from test_advisor_context import snapshot
    snap=snapshot('Breakfast subject to hotel terms')
    product=snap['catalog']['entities'][0]
    fact=product['facts'][0]
    fact['key']='included'
    raw=dict(status='insufficient_data',quote_kind='unpriced',missing=['applicable_recorded_price_band'])
    def projection():
        return model_tool_result('quote',{'product_id':'route'},raw,snapshot=snap,mode='sales')
    view=projection()
    row=view['cost_items_to_explain']['facts'][0]
    assert row['id']==fact['id'] and row['value']==fact['value']
    assert 'optional_next_step' not in view and 'cost_items_to_explain' not in raw
    fact['audience']='internal'
    assert 'cost_items_to_explain' not in projection()
    fact['audience']='customer'
    snap['config']['tools'].remove('read_catalog')
    assert 'cost_items_to_explain' not in projection()
