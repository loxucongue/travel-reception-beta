from sqlalchemy import select

from beta.advisor_context import service_evidence
from beta.db import Record
from beta.presentation_context import model_tool_result
from test_catalog_execution import context,execute
from test_quote_presentation import quoted,query


def test_missing_fare_receipt_cannot_carry_free_question_or_write_half_a_reply(quoted):
    price=query(quoted,children=1)
    assert price['quote_kind']=='unpriced'
    view=model_tool_result('quote',{'product_id':'r'},price)
    args=view['gap_reply']
    blocked=execute(quoted,'present',dict(**args,follow_up='Any dates?',asked_for=['dates']),'extra')
    assert blocked['reason']=='unpriced_question_outside_receipt'
    with quoted[0]() as db:
        assert db.scalar(select(Record).where(Record.kind=='presentation')) is None
    shown=execute(quoted,'present',dict(**args,display_language='en'),'clean')
    assert shown['turn_complete']
    with quoted[0]() as db:
        assert db.get(Record,shown['message_id']).payload['content']==view['gap_preview']['en']


def test_trip_estimate_is_bound_to_own_calculation(context):
    context[1]['config']['tools'].append('calculate_dates')
    args=dict(start='2027-01-05',transit_hours=40)
    row=execute(context,'calculate_dates',args,'estimate')
    view=model_tool_result('calculate_dates',args,row)
    show=dict(**view['presentation_arguments'],display_language='en')
    assert execute(context,'present',dict(**show,follow_up='Any plans?'),'extra')['reason']=='estimate_only'
    answer=execute(context,'present',show,'plain')
    with context[0]() as db:
        msg=db.get(Record,answer['message_id']).payload
        assert msg['source_receipt']['estimate_only']
        assert msg['content']==view['automatic_text_preview']['en']
        assert '2027-01-06 or 2027-01-07' in msg['content']
    assert 'presentation_arguments' not in model_tool_result('calculate_dates',args,row,presentation_enabled=False)
    assert execute(context,'present',dict(show,calendar_source_id='foreign'),'bad')['reason']=='calendar_context_changed'


def test_service_projection_uses_task_receipt_and_review_trigger():
    for state in ['pending','needs_review','claimed','checking']:
        result=dict(status='success',desk_request={'status':state})
        hint=service_evidence('update_trip',{'field':'concerns'},result,{}, {})
        assert ('desk_note' in hint)==(state!='checking')
        assert 'desk_note' not in result
    for trigger in ('guest_message','scheduled_review'):
        hint=service_evidence('read_catalog',{},dict(status='success'),{}, {'progress':{'trigger':trigger}})
        assert ('review_scope' in hint)==(trigger=='scheduled_review')


def test_market_dimensions_distinguish_omitted_from_unconfirmed_terms():
    from beta.presentation_context import charge_options
    narrow={'kind':'route','facts':[],'available_dimensions':['financial_terms','materials','service_scope']}
    charge_options(narrow,None,'platform','demo')
    assert narrow['package_coverage']['published_inclusions_and_exclusions'] is None
    assert narrow['read_package_terms']==dict(ids=['demo'],dimensions=['service_scope'])
    priced={'kind':'route','facts':[{'key':'excluded'}],'available_dimensions':['included','excluded']}
    charge_options(priced,None,'platform','demo')
    assert 'package_coverage' not in priced
    assert priced['read_package_terms']['dimensions']==['included']
    unscoped={'kind':'route','facts':[]}
    charge_options(unscoped,None,'platform','demo')
    assert 'package_coverage' not in unscoped


def test_single_image_is_optional_and_only_offered_after_a_scoped_material_read():
    item=dict(id='demo',kind='route',material_references=[dict(id='m',caption='map')])
    raw=dict(status='success',items=[item])
    def current(dimensions,enabled=True):
        return model_tool_result('read_catalog',{'dimensions':dimensions},raw,presentation_enabled=enabled)['items'][0]
    choice=current(['materials'])['single_image_option']
    assert choice['ids']==['demo'] and choice['kind']=='recommendation'
    assert 'single_image_option' not in current(['materials'],False)
    assert 'single_image_option' not in current(['itinerary'])
    assert 'single_image_option' not in item
