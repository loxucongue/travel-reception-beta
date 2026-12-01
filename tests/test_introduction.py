from copy import deepcopy
import pytest
from beta.catalog import Catalog
from beta.catalog_service import CatalogService
from test_catalog_execution import context,execute
from beta.db import Record

E={'source_id':'test-business','source_kind':'business_document'}
def catalog():
 return {'entities':[{'id':'r','kind':'route','names':{'zh':'测试线路'},'status':'approved','source_version':'v1','evidence':[E],
 'facts':[{'id':'a','key':'intro','value':'先看行程','audience':'customer','status':'approved','evidence':[E]},
 {'id':'b','key':'intro','value':'再看亮点','audience':'customer','status':'approved','evidence':[E]}]}],
 'introductions':[{'id':'intro','product_id':'r','version':'1','status':'approved','evidence':[E],
 'service_modes':['platform'],'items':[{'id':'first','kind':'fact','reference_id':'b'},{'id':'second','kind':'fact','reference_id':'a'}]}]}

def test_order_and_no_invented_content():
 r=CatalogService(catalog(),mode='platform').present(['r'],{},'introduction')
 assert [i['value'] for i in r['items']]==['再看亮点','先看行程']
 assert r['rehearsal_only']

def test_scope_and_internal_facts_are_not_bypassed():
 assert CatalogService(catalog(),mode='sales').introduce(['r'])['status']=='insufficient_data'
 c=catalog();c['entities'][0]['facts'][0]['audience']='internal'
 r=CatalogService(c,mode='platform').introduce(['r'])
 assert r['status']=='insufficient_data' and 'items' not in r

def test_foreign_reference_rejected():
 c=catalog();c['introductions'][0]['items'][0]['reference_id']='other'
 with pytest.raises(ValueError):Catalog.model_validate(c)

def test_new_tool_ids_do_not_repeat_introduction(context):
 context[1]['catalog']=Catalog.model_validate(catalog()).model_dump(mode='json')
 a=execute(context,'present',{'ids':['r'],'kind':'introduction'},'first')
 b=execute(context,'present',{'ids':['r'],'kind':'introduction'},'second')
 assert a['delivery_confirmed'] is False
 assert b['already_presented'] and b['items']==[]
 with context[0]() as db:
  s=db.get(Record,'session');s.payload={**s.payload,'handoff':True};db.commit()
 assert execute(context,'present',{'ids':['r'],'kind':'introduction'},'third')['status']=='not_applicable'
