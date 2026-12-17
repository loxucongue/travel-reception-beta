from copy import deepcopy
import pytest
from sqlalchemy import select
from beta.business_clock import frozen_business_time
from beta.db import Record, put
from beta.catalog_actions import Present
from test_catalog_execution import context, execute
from test_reference_prices import graph


@pytest.fixture
def quoted(context):
    context[1]['catalog']=graph().model_dump(mode='json')
    context[1]['config']['tools'].append('quote')
    with frozen_business_time('2026-12-06T12:00:00+08:00'):
        yield context


def query(ctx, children=0, id='price'):
    return execute(ctx,'quote',{'product_id':'r','party_size':3,'children':children,'group_type':'shared','query_scope':'reference'},id)


def test_sourced_text_and_quote_are_atomic(quoted):
    entity=quoted[1]['catalog']['entities'][0]
    entity['start_place']={'value':'林芝 / Nyingchi','state':'known','evidence':entity['evidence']}
    query(quoted)
    args=dict(kind='reply',ids=['r'],reply_fields=['start_place','end_place'],quote_source_id='price')
    assert execute(quoted,'present',args,'missing')['reason']=='missing_route_fact'
    args.update(reply_fields=['start_place'], follow_up='您想哪個月出發呢？')
    result=execute(quoted,'present',args,'reply')
    assert result['turn_complete']
    assert execute(quoted,'present',args,'again')['already_presented']
    with quoted[0]() as db:
        msg=db.get(Record,result['message_id']).payload
        from beta.source_reply import fare_text
        assert msg['content'].splitlines()==[fare_text(db.get(Record,result['presentation_id']).payload['quotation'],False),'當地行程起點 林芝 / Nyingchi',args['follow_up']]
        assert msg['content'].endswith(args['follow_up'])
        assert msg['source_receipt']['presentation_id']==result['presentation_id']
        assert 'PRIVATE' not in str(msg)
        assert len(list(db.scalars(select(Record).where(Record.kind=='presentation'))))==1


def test_sourced_reply_does_not_bypass_permissions_or_own_price(quoted):
    query(quoted)
    args=dict(kind='reply',ids=['r'],quote_source_id='price')
    quoted[1]['config']['tools'].remove('quote')
    assert execute(quoted,'present',args,'blocked')['reason']=='tool_permission_denied'
    with pytest.raises(ValueError):
        Present.model_validate({**args,'reply_fields':['internal_price']})


def test_simple_fare_preserves_bands_and_guest_language():
    from beta.source_reply import fare_text
    row={'currency':'CNY','amount':'10780','unit':'person','party_min':2,'party_max':2,
         'group_type':'shared','applies_when':{'children':0}}
    quote={'conditional_offers':[row]}
    assert '2 位成人拼團，每位 CNY 10780' in fare_text(quote,False)
    assert '2 adults, shared tour' in fare_text(quote,True)
    row['applies_when']={}
    assert '10780' not in fare_text(quote,False)


def show(ctx, source='price', id='display', **more):
    return execute(ctx,'present',{'kind':'quote','ids':['r'],'quote_source_id':source,**more},id)


def test_same_day_utc_customer_and_local_timer_share_catalogue_date(quoted):
    with frozen_business_time('2026-12-05T23:55:00Z'):
        assert query(quoted)['source_as_of']=='2026-12-06'
    with frozen_business_time('2026-12-06T08:00:00+08:00'):
        assert show(quoted)['status']=='success'
    with frozen_business_time('2026-12-06T16:00:00Z'):
        assert show(quoted,id='next-day')['reason']=='quote_context_changed'


def test_new_calculation_does_not_replay_same_terms_or_hide_changed_terms(quoted):
    from beta.presentation_context import model_tool_result
    query(quoted)
    first=show(quoted)
    query(quoted,id='new')
    args=dict(kind='reply',ids=['r'],quote_source_id='new',follow_up='Again?')
    blocked=execute(quoted,'present',args,'again')
    assert blocked['already_presented'] and not blocked['turn_complete']
    assert blocked['presentation_id']==first['presentation_id']
    assert model_tool_result('present',args,blocked)['reason']=='same_quote_already_shown'
    with quoted[0]() as db:
        assert len(list(db.scalars(select(Record).where(Record.kind=='message'))))==1
    assert 'quotation' in show(quoted,'new','translation',display_language='en')
    query(quoted,children=1,id='family')
    assert 'quotation' in show(quoted,'family','change')


def test_redisplay_choice_identifies_new_guest_without_mutating_quote(quoted):
    from beta.presentation_context import model_tool_result
    fare=query(quoted)
    before=deepcopy(fare)
    args={'product_id':'r'}
    old=dict(presentation_id='original',language='zh')
    timer=model_tool_result('quote',args,fare,prior_display=old)
    assert 'redisplay_only_if_price_requested_again' not in timer
    view=model_tool_result('quote',args,fare,prior_display={**old,'latest_guest_event':'new-guest'})
    assert 'presentation_arguments' not in view
    choice=Present.model_validate(view['redisplay_only_if_price_requested_again'])
    assert choice.repeat_source_id=='new-guest' and choice.quote_source_id=='price'
    assert fare==before


def test_invitation_and_sourced_fare_share_one_message_and_two_receipts(quoted):
    from beta.communication import invitation_context
    quoted[1]['config']['provider']='flash'
    quoted[1]['config']['modes']['platform']['proactive_contact']=True
    query(quoted)
    args=dict(kind='reply',ids=['r'],quote_source_id='price',
              invitation='Would you like me to share a summary via WhatsApp?',display_language='en')
    sent=execute(quoted,'present',args,'together')
    assert sent['turn_complete'] and sent['kind']=='reply'
    assert execute(quoted,'present',args,'together')==sent
    with quoted[0]() as db:
        msg=db.get(Record,sent['message_id']).payload
        assert msg['action']=='contact_invitation' and msg['content'].endswith(args['invitation'])
        assert msg['source_receipt']['presentation_id']==sent['presentation_id']
        assert len(msg['content'])>len(args['invitation'])
        invitations=invitation_context(db,'session')['recorded_contact_invitations']
        assert len(invitations)==1 and invitations[0]['message_id']==sent['message_id']
        assert not db.get(Record,'session').payload.get('communication')
    assert execute(quoted,'present',args,'again')['reason']=='first_invitation_already_recorded'


@pytest.mark.parametrize('block',['mode','declined','provided','current_platform','customer_reports_added'])
def test_blocked_invitation_leaves_quote_available_for_standalone_answer(quoted,block):
    if block!='mode':
        quoted[1]['config']['modes']['platform']['proactive_contact']=True
        key={'declined':'proactive_permission','current_platform':'channel_preference'}.get(block,'contact_status')
        with quoted[0]() as db:
            s=db.get(Record,'session')
            s.payload={**s.payload,'communication':{key:{'value':block,'state':'known',
                'evidence':[{'source_id':'message','source_kind':'customer_event'}]}}}
            db.commit()
    query(quoted)
    args=dict(kind='reply',ids=['r'],quote_source_id='price')
    failed=execute(quoted,'present',dict(**args,invitation='WhatsApp?'),'blocked')
    assert failed['status']=='not_applicable'
    with quoted[0]() as db:
        assert not db.scalar(select(Record).where(Record.kind.in_(['presentation','contact_invitation'])))
    assert execute(quoted,'present',args,'alone')['turn_complete']


def test_invitation_is_not_a_generic_text_slot():
    for args in (dict(kind='introduction',ids=['r']),
                 dict(kind='reply',ids=['r'],quote_source_id='x',follow_up='When?')):
        with pytest.raises(ValueError):
            Present.model_validate({**args,'invitation':'WhatsApp?'})


def test_only_new_guest_source_can_request_same_terms_again(quoted):
    from beta.catalog_execution import CatalogExecutor
    from beta.db import Job
    query(quoted)
    first=show(quoted)
    with quoted[0]() as db:
        session=db.get(Record,'session')
        session.revision+=1
        put(db,'message',{'role':'user','content':'Show me again'},owner='session',id='ask')
        db.add(Job(kind='followup',id='timer',dedup_key='timer',owner='session',payload={}))
        db.commit()
    query(quoted,id='reprice')
    request=dict(repeat_source_id='ask',repeat_reason='Guest requested price again')
    assert show(quoted,'reprice','old',repeat_source_id='message',repeat_reason='old')['already_presented']
    with quoted[0]() as db:
        s=db.get(Record,'session')
        result=CatalogExecutor(db,s,quoted[1],s.revision,'timer').execute('present',
            dict(kind='quote',quote_source_id='reprice',**request),'auto')
        assert result['already_presented']
    args=dict(kind='reply',ids=['r'],quote_source_id='reprice',**request)
    result=execute(quoted,'present',args,'repeat')
    assert result['turn_complete']
    with quoted[0]() as db:
        card=db.get(Record,result['presentation_id']).payload
        assert card['previous_presentation_id']==first['presentation_id']
        assert card['repeat_source_id']=='ask'
    query(quoted,id='recheck')
    assert show(quoted,'recheck','twice',**request)['already_presented']


def test_exact_source_numbers_conditions_and_unpriced_party(quoted):
    priced=query(quoted)
    assert priced['quote_record_id']=='price'
    shown=show(quoted)
    assert shown['quotation']==priced and shown['delivery_confirmed'] is False
    assert shown['quotation']['references'][0]['reference_total']=='22740'
    missing=query(quoted,children=1,id='family')
    shown=show(quoted,'family','family-display',display_language='en')
    assert shown['quotation']==missing
    assert shown['quotation']['quote_kind']=='unpriced'
    assert not shown['quotation']['references'] and not shown['quotation']['offers']
    assert shown['display_language']=='en' and 'child_price' in shown['quotation']['missing']


def test_new_call_ids_and_restart_do_not_repeat_quote(quoted):
    query(quoted);first=show(quoted)
    again=show(quoted,id='new-id')
    assert again['already_presented'] and 'quotation' not in again
    assert again['presentation_id']==first['presentation_id']
    with quoted[0]() as db:
        assert len(list(db.scalars(select(Record).where(Record.kind=='presentation'))))==1


def test_owned_quote_alone_binds_display_and_reuses_original_receipt(quoted):
    priced=query(quoted)
    args={'kind':'quote','quote_source_id':'price'}
    shown=execute(quoted,'present',args,'display')
    assert shown['product_id']=='r' and shown['quotation']==priced
    assert show(quoted,id='again')['presentation_id']==shown['presentation_id']
    with pytest.raises(ValueError):
        Present.model_validate({**args,'ids':['r','other']})
    with pytest.raises(ValueError):
        Present.model_validate({'kind':'introduction'})


def test_omitted_product_never_bypasses_source_or_trip_validation(quoted):
    query(quoted)
    with quoted[0]() as db:
        source=db.get(Record,'price')
        put(db,'tool',deepcopy(source.payload),owner='other',id='foreign')
        trip=db.get(Record,'trip')
        trip.payload={**trip.payload,'travel_party':{'state':'known','value':'friends'}}
        db.commit()
    for source,reason in [('foreign','quote_source_not_available'),('price','quote_context_changed')]:
        result=execute(quoted,'present',{'kind':'quote','quote_source_id':source},'check-'+source)
        assert result['reason']==reason and 'quotation' not in result
    with quoted[0]() as db:
        assert db.scalar(select(Record).where(Record.kind=='presentation')) is None


@pytest.mark.parametrize('change',['revision','needs','date','release','handoff'])
def test_changed_context_requires_new_quote(quoted,change):
    query(quoted)
    with quoted[0]() as db:
        session=db.get(Record,'session')
        if change=='revision':session.revision+=1
        if change=='handoff':session.payload={**session.payload,'handoff':'advisor'}
        if change=='needs':
            trip=db.get(Record,'trip');trip.payload={**trip.payload,'composition':{'state':'known','value':'2 adults and a child'}}
        db.commit()
    if change=='release':quoted[1]['digest']='new-release'
    if change=='date':
        with frozen_business_time('2026-12-07T12:00:00+08:00'):result=show(quoted)
    else:result=show(quoted)
    assert result['status']=='not_applicable' and 'quotation' not in result
    with quoted[0]() as db:
        assert not db.scalar(select(Record).where(Record.kind=='presentation'))


def test_irrelevant_preference_does_not_invalidate_price(quoted):
    query(quoted)
    with quoted[0]() as db:
        trip=db.get(Record,'trip');trip.payload={**trip.payload,'interests':{'food':{'value':'noodles'}}};trip.revision+=1;db.commit()
    assert show(quoted)['status']=='success'


def test_foreign_or_unknown_source_has_same_non_disclosing_response(quoted):
    query(quoted)
    with quoted[0]() as db:
        source=db.get(Record,'price')
        put(db,'tool',deepcopy(source.payload),owner='someone-else',id='foreign');db.commit()
    a=show(quoted,'foreign','bad-foreign');b=show(quoted,'nonexistent','bad-unknown')
    assert a==b and 'quotation' not in a
    with quoted[0]() as db:
        original=db.get(Record,'price');original.payload={**original.payload,'quote_binding':None};db.commit()
    assert show(quoted,id='unbound')==b


def test_wrong_product_or_disabled_presentation_rejected(quoted):
    query(quoted)
    assert show(quoted,ids=['other'])['status']=='not_applicable'
    quoted[1]['config']['tools'].remove('present')
    assert show(quoted,id='disabled')['reason']=='capability_disabled'


def test_model_cannot_submit_replacement_amounts_or_generated_price_reason():
    base={'kind':'quote','ids':['r'],'quote_source_id':'price'}
    for patch in ({'amount':1},{'reasons':{'r':'Guaranteed discount'}},{'material_ids':['image']},
                  {'dimensions':['price']},{'repeat_source_id':'message'},{'quote_source_id':''}):
        with pytest.raises(ValueError):Present.model_validate({**base,**patch})


def test_known_unknown_party_query_stays_conditional(quoted):
    result=execute(quoted,'quote',{'product_id':'r'},'conditional')
    shown=show(quoted,'conditional')
    assert shown['quotation']==result and result['conditional_references']
    assert all('scenario_total' not in o and 'total' not in o for o in result['conditional_references'])


def test_quotation_evidence_survives_context_without_representing(quoted):
    from beta.context import source_context
    query(quoted);shown=show(quoted)
    with quoted[0]() as db:
        data=source_context(db,'session',quoted[1])
    entry=next(e for e in data['sources'] if e['tool']=='present')
    assert entry['result']['quotation']==shown['quotation']


def test_old_quotes_and_cards_are_historical_not_current_price_evidence(quoted):
    from beta.context import source_context, read_history
    query(quoted);show(quoted)
    with quoted[0]() as db:
        put(db,'message',{'role':'assistant','content':'Earlier adult reference'},owner='session')
        session=db.get(Record,'session');session.revision+=1
        data=source_context(db,'session',quoted[1])
        assert not data['sources']
        assert len(data['omitted_reload_if_needed'])==2
        for old in data['omitted_reload_if_needed']:
            assert old['reload']['tool']=='quote'
            assert old['reload']['arguments']['product_id']=='r'
            assert 'reassess' in old['reload_scope']
            assert 'historical_quote_context' in old['reason']
        assert db.get(Record,'price').payload['result']['references'][0]['reference_total']=='22740'
        assert any(m['content']=='Earlier adult reference' for m in read_history(db,'session')['messages'])


def test_expired_quote_card_reload_uses_quote_not_product_details(quoted):
    from beta.context import source_context
    query(quoted);show(quoted)
    with quoted[0]() as db, frozen_business_time('2026-12-07T12:00:00+08:00'):
        data=source_context(db,'session',quoted[1])
        assert not data['sources']
        assert all(e['reload']['tool']=='quote' for e in data['omitted_reload_if_needed'])


def test_receipt_supplies_omitted_id_without_changing_price_grants(quoted):
    quoted[1]['config']['delivery_choices']={'channels':{},'answers':{}}
    query(quoted)
    args=dict(kind='reply',quote_source_id='price',display_language='zh',chinese_script='Hant')
    result=execute(quoted,'present',args,'reply')
    assert result['turn_complete'] and result['presentation_id']
    assert execute(quoted,'present',args,'reply')==result
    assert execute(quoted,'present',args,'again')['already_presented']
    assert 'ids' not in args
    with quoted[0]() as db:
        rec=db.get(Record,'price')
        rec.owner='unrelated'
        db.commit()
    with pytest.raises(ValueError):
        execute(quoted,'present',args,'unowned')
