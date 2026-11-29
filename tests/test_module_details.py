from sqlalchemy import select
from test_boundaries import env,client
from beta.db import Record


def test_module_revision_preserves_source_and_requires_review(env):
    c=client(env,'reviewer')
    source={'source_id':'image','source_kind':'business_document','quote':'Hotel A'}
    doc=c.post('/api/domain/catalog',json={'data':{'entities':[{'id':'day','kind':'module','names':{'zh':'Day'},
        'source_version':'1','evidence':[source],'overnight':{'state':'known','value':'Hotel A','evidence':[source]}}]}}).json()
    path='/api/domain/catalog/'+doc['id']
    doc=c.post(path+'/review',json={'revision':doc['revision'],'entity_id':'day','decision':'approved','note':'Checked source'}).json()
    old=doc['revision'];url=path+'/modules/day/details'
    body={'revision':old,'overnight':'Hotel A','transport':'Travel duration unconfirmed','note':'Supplier call, date noted'}
    assert client(env,'annotator').put(url,json=body).status_code==403
    assert c.put(url,json={**body,'note':' '}).status_code==422
    r=c.put(url,json=body);assert r.status_code==200
    changed=r.json();item=changed['data']['entities'][0]
    assert item['status']=='imported'
    assert item['overnight']['evidence'][0]['source_id']=='image'
    assert item['transport']['evidence'][0]['source_kind']=='operator_review'
    assert c.put(url,json=body).status_code==409
    cleared=c.put(url,json={**body,'revision':changed['revision'],'overnight':'','transport':''}).json()
    assert cleared['data']['entities'][0]['overnight']['state']=='unknown'
    with env[1]() as db:
        history=list(db.scalars(select(Record).where(Record.kind=='document_history')))
        assert any(h.payload['revision']==old and h.payload['data']['entities'][0]['status']=='approved' for h in history)
