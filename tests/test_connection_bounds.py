"""An earlier lower bound can motivate a question but cannot certify an arrival."""
from copy import deepcopy
import pytest
from sqlalchemy import select

from beta.connection_review import suggested_connection
from beta.db import Record, put
from test_catalog_execution import context, execute
from test_connection_review import event, request


def scenario(ctx):
    with ctx[0]() as db:
        put(db,'message',dict(role='user',content='I can get there between Jan 6 and 13, 2027.'),
            id='first',owner='session')
        db.get(Record,'session').revision=2
        db.commit()
    saved=execute(ctx,'update_trip',dict(field='dates',topic='arrival',state='known',source_id='first',
        quote='I can get there between Jan 6 and 13, 2027.',
        date_choices=dict(meaning='arrival',relation='window',alternatives=[
            dict(year=2027,month=1,day=n) for n in [6,13]])),'arrival-write')
    assert saved['status']=='success'
    event(ctx,'departure',5,5)
    return request(ctx)


@pytest.mark.parametrize('lang,hans,word',[('zh',False,'如果最早'),('zh',True,'如果最早'),('en',False,'If the earliest')])
def test_lower_bound_is_conditional_in_sourced_reply(context,lang,hans,word):
    if hans:
        context[1]['config']['modes']['platform']['chinese_script']='Hans'
    options,trip=scenario(context)
    offer=options['if_arrival_must_precede_departure']
    assert offer['previous_arrival']==dict(event_id='first',date='2027-01-06',earliest_only=True)
    response=execute(context,'present',dict(offer['presentation'],display_language=lang),'result')
    assert response['estimate_only']
    with context[0]() as db:
        reply,=[r.payload for r in db.scalars(select(Record).where(Record.kind=='message')) if r.payload['role']=='assistant']
        assert word in reply['content'] and '2027-01-13' not in reply['content']
        assert reply['source_receipt']['chronology_check']==suggested_connection(trip,'2027-01-05')


def test_mixed_dates_or_overlapping_window_cannot_prompt_a_conflict(context):
    _,trip=scenario(context)
    for change in ('mixed','overlap','reverse','missing'):
        revised=deepcopy(trip)
        date=revised['dates']['arrival']['value']
        if change=='overlap':
            date['alternatives'][0]['day']=4
        elif change=='mixed':
            date['relation']='alternatives'
        elif change=='missing':
            del date['alternatives'][1]['month']
        else:
            date['alternatives'].reverse()
        assert not suggested_connection(revised,'2027-01-05')
