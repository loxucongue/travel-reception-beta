from beta.db import Record, put
from beta.domain import Customer, TripNeeds
from beta.context import consultation_state
from test_catalog_execution import context, execute


def test_origin_does_not_come_from_customer_language_or_operating_timezone():
    customer=Customer(language='zh-TW',timezone='Asia/Taipei')
    trip=TripNeeds(customer_id='customer')
    assert customer.language=='zh-TW' and trip.origin.state=='unknown'
    assert 'origin' not in consultation_state(trip.model_dump(mode='json'),{})['trip']


def test_sourced_origin_correction_is_independent_of_destination_and_plan(context):
    sessions,_=context
    with sessions() as db:
        put(db,'message',{'role':'user','content':'从新加坡出发'},owner='session',id='origin-a')
        put(db,'message',{'role':'user','content':'改成从吉隆坡出发'},owner='session',id='origin-b')
        db.commit()
    execute(context,'update_trip',{'field':'origin','value':'Singapore','state':'known',
        'source_id':'origin-a','quote':'从新加坡出发'},'first-origin')
    execute(context,'update_trip',{'field':'origin','value':'Kuala Lumpur','state':'known',
        'source_id':'origin-b','quote':'改成从吉隆坡出发'},'correct-origin')
    with sessions() as db:
        trip=db.get(Record,'trip').payload
        assert trip['origin']['value']=='Kuala Lumpur'
        assert trip['origin']['evidence'][0]['source_id']=='origin-b'
        assert trip['destination']['state']=='unknown'
        assert trip['selected_route']['state']=='unknown'
