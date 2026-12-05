from test_boundaries import env, client
from test_reference_prices import graph


def test_reference_edit_requires_review_and_cannot_gain_calculation_authority(env):
    c=client(env,'reviewer')
    doc=c.post('/api/domain/catalog',json={'data':graph().model_dump(mode='json')}).json()
    path='/api/domain/catalog/'+doc['id']
    p=doc['data']['prices'][0]
    assert p['status']==p['reference_terms']['status']=='imported'
    body={'revision':doc['revision'],'decision':'approved','note':'Verified reference scope; year remains unknown'}
    response=c.post(path+'/prices/reference/review',json=body)
    assert response.status_code==200
    approved=response.json();p=approved['data']['prices'][0]
    assert p['status']==p['reference_terms']['status']=='approved'
    p['reference_terms']['description']='Revised standard itinerary scope'
    edited=c.put(path,json={'revision':approved['revision'],'data':approved['data']}).json()
    p=edited['data']['prices'][0]
    assert p['status']==p['reference_terms']['status']=='imported'
    assert c.post(path+'/prices/reference/review',json=body).status_code==409
    assert client(env,'annotator').post(path+'/prices/reference/review',json={**body,'revision':edited['revision']}).status_code==403
    assert c.put(path+'/prices/reference/terms',json={'revision':edited['revision'],
        'base_amount':'7580','adjustments':[],'weekdays':[],'minimum_notice_days':0,
        'excluded_dates':[],'note':'Cannot replace reference uncertainty with arithmetic'}).status_code==409
    assert c.post(path+'/prices/reference/review',json={**body,'revision':edited['revision']}).status_code==200
