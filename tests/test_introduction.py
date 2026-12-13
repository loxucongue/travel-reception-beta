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


def test_displayed_fact_sources_are_reusable_on_next_turn(context):
 from beta.context import source_context
 context[1]['catalog']=Catalog.model_validate(catalog()).model_dump(mode='json')
 shown=execute(context,'present',{'ids':['r'],'kind':'introduction'},'shown')
 with context[0]() as db:
  session=db.get(Record,'session');session.revision+=1;db.commit()
  retained=source_context(db,'session',context[1])
  entry=next(e for e in retained['sources'] if e['tool']=='present')
  assert entry['result']['items']==shown['items']
  assert entry['source_call_id']=='shown'
  assert shown['source_as_of']

def test_explicit_repeat_has_customer_source_and_is_idempotent(context):
 context[1]['catalog']=Catalog.model_validate(catalog()).model_dump(mode='json')
 execute(context,'present',{'ids':['r'],'kind':'introduction'},'original')
 args={'ids':['r'],'kind':'introduction','repeat_source_id':'message','repeat_reason':'Customer asks to review the introduction'}
 assert execute(context,'present',args,'repeat')['items']
 assert execute(context,'present',args,'repeat-again')['already_presented']
 args['repeat_source_id']='invented'
 with pytest.raises(ValueError,match='Repeat requires'):execute(context,'present',args,'invalid')

def test_partial_introduction_resumes_after_new_customer_turn(context):
 context[1]['catalog']=Catalog.model_validate(catalog()).model_dump(mode='json')
 args={'ids':['r'],'kind':'introduction','introduction_limit':1}
 first=execute(context,'present',args,'batch1')
 assert first['next_item_index']==1 and not first['complete']
 with context[0]() as db:
  session=db.get(Record,'session');session.revision+=1;db.commit()
 second=execute(context,'present',args,'batch2')
 assert second['start_item_index']==1 and second['complete']
 assert first['items'][0]['id']!=second['items'][0]['id']
 assert execute(context,'present',args,'batch3')['already_presented']


def test_default_introduction_completes_long_package_in_order_once(context):
 c=catalog();base=deepcopy(c['entities'][0]['facts'][0])
 c['entities'][0]['facts']=[{**base,'id':f'fact-{i}','value':f'item {i}'} for i in range(21)]
 c['introductions'][0]['items']=[{'id':f'item-{i}','kind':'fact','reference_id':f'fact-{i}'} for i in range(21)]
 context[1]['catalog']=Catalog.model_validate(c).model_dump(mode='json')
 result=execute(context,'present',{'ids':['r'],'kind':'introduction'},'all')
 assert result['complete'] and result['next_item_index']==result['total_items']==21
 assert [i['value'] for i in result['items']]==[f'item {i}' for i in range(21)]
 assert result['delivery_confirmed'] is False
 assert execute(context,'present',{'ids':['r'],'kind':'introduction'},'repeat')['already_presented']


def test_default_after_explicit_short_part_only_presents_remainder(context):
 context[1]['catalog']=Catalog.model_validate(catalog()).model_dump(mode='json')
 first=execute(context,'present',{'ids':['r'],'kind':'introduction','introduction_limit':1},'short')
 rest=execute(context,'present',{'ids':['r'],'kind':'introduction'},'remaining')
 assert rest['complete'] and rest['start_item_index']==1 and len(rest['items'])==1
 assert first['items'][0]['id']!=rest['items'][0]['id']


def bilingual():
    data=catalog()
    route=data['entities'][0]
    route['material_ids']=['map','translated']
    data['materials']=[dict(id=mid,sha256=i*64,blob_path='blobs/'+i*64,
        mime_type='image/jpeg',entity_ids=['r'],evidence=[E],status='approved',
        usage_permission=dict(state='known',value=True,evidence=[E]))
        for mid,i in zip(route['material_ids'],'ab')]
    route['facts'][0].update(key='introduction_copy',value={
        'zh':'行程總覽','en':'Trip overview','by_mode':{'sales':{'zh':'行程总览'}}})
    package=data['introductions'][0]
    package['service_modes']=[]
    package['items'][0]=dict(id='first',kind='material',reference_id='map',
        material_by_language={'en':'translated'},image_role='overview')
    return data


def test_localized_package_uses_display_language_without_resetting_progress(context):
    context[1]['catalog']=Catalog.model_validate(bilingual()).model_dump(mode='json')
    args=dict(kind='introduction',ids=['r'],display_language='en')
    first=execute(context,'present',{**args,'introduction_limit':1},'cover')
    assert first['items'][0]['material_id']=='translated'
    assert first['items'][0]['image_role']=='overview'
    rest=execute(context,'present',{**args,'display_language':'zh'},'change-language')
    assert rest['start_item_index']==1 and rest['items'][0]['value']=='行程總覽'
    assert execute(context,'present',args,'again')['already_presented']
    manual=execute(context,'present',{**args,'repeat_source_id':'message','repeat_reason':'Requested replay'},'manual')
    assert manual['items'][1]['value']=='Trip overview'
    assert manual['complete'] and manual['display_language']=='en'
    assert execute(context,'present',{**args,'repeat_source_id':'message','repeat_reason':'Requested replay'},'duplicate')['already_presented']


def test_copy_for_other_markets_not_in_read_and_unapproved_variants_never_used():
    data=bilingual()
    assert CatalogService(data,mode='sales').introduce(['r'])['items'][1]['value']=='行程总览'
    assert '行程总览' not in str(CatalogService(data,mode='platform').read(['r']))
    data['materials'][1]['status']='retired'
    service=CatalogService(data,mode='sales')
    assert service.introduce(['r'],'en')['status']=='insufficient_data'
    assert service.introduce(['r'],'zh')['items'][0]['material_id']=='map'
    data['materials'][1]['entity_ids']=[]
    with pytest.raises(ValueError,match='outside product'):
        Catalog.model_validate(data)


def test_missing_translation_does_not_claim_complete_delivery():
    data=bilingual()
    del data['entities'][0]['facts'][0]['value']['en']
    result=CatalogService(data,mode='platform').introduce(['r'],'en')
    assert result['status']=='insufficient_data' and 'items' not in result
    data['entities'][0]['facts'][0]['value']['en']='  '
    with pytest.raises(ValueError,match='Invalid introduction'):
        Catalog.model_validate(data)
