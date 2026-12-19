"""The offered quote-only option and the separate remaining-answer option."""
import asyncio
import json

import pytest
from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.db import Job, Record
from beta.turn_brief import comparison_choice
from test_advisor_execution_receipts import env
from test_advisor_delivery import messages
from test_guided_delivery import records
from test_service_decisions import candidate


@pytest.mark.parametrize('mixed', [True, False])
@pytest.mark.parametrize('lang', ['en', 'zh'])
def test_missing_comparison_can_show_gap_and_answer_separate_question(env, mixed, lang):
    sessions,_=env
    snap=candidate()
    rounds=[]
    advice='When is your flight?' if lang=='en' else '您的班機幾點到呢？'
    with sessions() as db:
        db.get(Record,'r').payload=snap
        db.get(Record,'u').payload=dict(role='user',content='Price for 3–5?' + (' Can I connect that day?' if mixed else ''))
        db.commit()

    def call(name, **args):
        return dict(type='tool',name=name,id=name+str(len(rounds)),arguments=json.dumps(args))

    class Replay:
        def __init__(self,_): pass
        async def stream(self,system,history,tools,*args,**kwargs):
            rounds.append(True)
            if len(rounds)==1:
                yield call('quote',product_id='route',query_scope='current_trip',
                           compare_party_sizes=[3,4,5],departure='2027-01-06')
            elif len(rounds)==2:
                view=json.loads(history[-1]['content'])
                assert view['quote_kind']=='unpriced'
                assert view['party_comparison']['status']=='insufficient_data'
                closed=view['gap_reply']
                assert closed['kind']=='reply' and closed['quote_source_id']==view['quote_record_id']
                assert 'related_advice' not in view['gap_scope']
                assert comparison_choice(view)==closed
                props=next(t['function']['parameters']['properties'] for t in tools if t['function']['name']=='present')
                assert {'related_advice','follow_up'}.isdisjoint(props)
                option=view['current_consultation']['mixed_question_option']
                assert option['covered_by_card']==['no confirmed fare']
                card=option['price_card']
                assert card==dict(closed,kind='quote')
                yield call('present',**(card if mixed else closed), display_language=lang)
            else:
                assert mixed and len(rounds)==3
                result=json.loads(history[-1]['content'])
                assert result['kind']=='quote' and result['presentation_id']
                yield call('consult_guest', customer_message=advice,display_language=lang)

    with frozen_business_time('2026-12-02T20:00:00+08:00'):
        asyncio.run(reception(sessions,'j',Replay))
    with sessions() as db:
        assert db.get(Job,'j').status=='completed'
        assert len(rounds)==(3 if mixed else 2)
        row,=records(db,'presentation')
        assert row.payload['quotation']['quote_kind']=='unpriced'
        response,=messages(db)
        assert (response.payload['content']==advice)==mixed
        assert 'latest_priced_display' not in db.get(Record,'s').payload
        assert not records(db,'contact_invitation')
        assert not records(db,'deliverable')
