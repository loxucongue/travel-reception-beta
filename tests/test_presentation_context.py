from copy import deepcopy
import json
from beta.presentation_context import model_tool_result


def test_intro_receipt_retains_partial_progress_without_replaying_content():
    result={'status':'success','kind':'introduction','product_id':'route',
        'package_id':'package','package_version':'v2','start_item_index':2,
        'next_item_index':4,'total_items':8,'complete':False,
        'execution_state':'recorded_for_rehearsal','delivery_confirmed':False,
        'items':[{'id':'3','kind':'text','value':'Source text','evidence':[{'id':'source'}]},
                 {'id':'4','kind':'material','material_id':'m','reference':{'caption':'Reference'}}]}
    original=deepcopy(result);view=model_tool_result('present',{'ids':['route']},result)
    assert result==original and 'Source text' not in json.dumps(view)
    assert view['complete'] is False and view['next_item_index']==4
    assert view['shown_items']==[{'id':'3','kind':'text'},{'id':'4','kind':'material','material_id':'m'}]
    assert view['delivery_confirmed'] is False


def test_comparison_receipt_does_not_echo_generated_reasons_as_evidence():
    result={'status':'success','kind':'comparison','cards':[{'id':'r','names':{'en':'Route'},
        'reason':'Model-authored claim','summary':'A fact summary','details':{'hotel':{'state':'unknown'}},
        'material_ids':['m']}]}
    view=model_tool_result('present',{'ids':['r']},result)
    assert view['shown_cards']==[{'id':'r','names':{'en':'Route'},'dimensions':['hotel'],'material_ids':['m']}]
    assert 'Model-authored claim' not in json.dumps(view)
    assert 'not product facts' in view['meaning']


def test_quote_receipt_binds_original_record_and_keeps_delivery_boundary():
    result={'status':'success','kind':'quote','quote_source_id':'source-quote','presentation_id':'display',
        'display_language':'en','delivery_confirmed':False,
        'quotation':{'status':'insufficient_data','missing':['child_price'],'offers':[]}}
    before=deepcopy(result);view=model_tool_result('present',{'ids':['r']},result)
    assert result==before
    assert view['quote_source_id']=='source-quote' and view['presentation_id']=='display'
    assert 'quotation' not in view and view['delivery_confirmed'] is False
    assert 'conditions and gaps' in view['meaning']


def test_failed_present_and_source_queries_remain_complete():
    failure={'status':'insufficient_data','missing_items':['x'],'package_id':'p'}
    assert model_tool_result('present',{},failure)==failure
    source={'status':'success','facts':[{'value':'Evidence and conditions'}]}
    for name in ('read_catalog','compare_options','quote'):
        assert model_tool_result(name,{},source)==source


def test_already_presented_is_not_reported_as_new_items():
    result={'status':'success','kind':'introduction','already_presented':True,'complete':True,'items':[]}
    view=model_tool_result('present',{'ids':['r']},result)
    assert view['already_presented'] and view['complete'] and not view['shown_items']
    assert 'next_item_index' not in view  # Never invent a position or count.


def test_runtime_keeps_full_guest_content_but_returns_receipt_to_model(tmp_path):
    import asyncio
    from sqlalchemy import select
    from beta.db import Base,factory,Record,Job,put
    from beta.domain import TripNeeds
    from beta.catalog_release import compile_catalog_release,default_configuration
    from beta.catalog_runtime import reception
    from test_introduction import catalog
    engine,sessions=factory('sqlite:///'+str(tmp_path/'receipt.db'))
    Base.metadata.create_all(engine)
    snap=compile_catalog_release(default_configuration('test'),catalog(),trial=True)
    with sessions() as db:
        put(db,'release',snap,id='release')
        put(db,'trip',TripNeeds(customer_id='c').model_dump(mode='json'),id='trip')
        session=put(db,'session',{'release_id':'release','mode':'platform','trip_id':'trip'},id='session')
        put(db,'message',{'role':'user','content':'Please show the introduction'},owner='session')
        db.add(Job(id='job',kind='reply',owner='session',status='running',dedup_key='job',payload={'revision':session.revision}))
        db.commit()
    class Model:
        def __init__(self,_):self.round=0
        async def stream(self,system,messages,*args,**kwargs):
            self.round+=1
            if self.round==1:
                yield {'type':'tool','id':'show','name':'present','arguments':json.dumps({'ids':['r'],'kind':'introduction'})}
            else:
                receipt=json.loads(next(m['content'] for m in messages if m['role']=='tool'))
                assert receipt['view']=='committed_presentation_receipt'
                assert receipt['complete'] and receipt['total_items']==2
                assert '先看行程' not in json.dumps(receipt,ensure_ascii=False)
                yield {'type':'text','text':'The introduction is shown.'}
    asyncio.run(reception(sessions,'job',Model))
    with sessions() as db:
        assert db.get(Job,'job').status=='completed'
        shown=db.scalar(select(Record).where(Record.kind=='presentation'))
        trace=db.scalar(select(Record).where(Record.kind=='tool'))
        assert [i['value'] for i in shown.payload['items']]==['再看亮点','先看行程']
        assert trace.payload['result']['items']==shown.payload['items']
        from beta.context import source_context
        retained=source_context(db,'session',snap)
        assert retained['sources'][0]['result']['items']==shown.payload['items']
