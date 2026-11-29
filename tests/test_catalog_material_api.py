import hashlib
from test_boundaries import env, client
from beta.db import put


def test_frozen_catalog_asset_checks_approval_and_actual_bytes(env,tmp_path,monkeypatch):
    body=b'isolated image fixture';sha=hashlib.sha256(body).hexdigest()
    monkeypatch.setenv('BETA_BLOB_ROOT',str(tmp_path))
    (tmp_path/sha).write_bytes(body)
    with env[1]() as db:
        put(db,'release',{'schema_version':2,'catalog':{'materials':[{
            'id':'m','sha256':sha,'blob_path':'ignored-path','mime_type':'image/png',
            'evidence':[{'source_id':'source','source_kind':'business_document'}], 'status':'approved'}]}},id='r')
        db.commit()
    c=client(env)
    url='/api/releases/r/materials/m/content'
    response=c.get(url)
    assert response.status_code==200 and response.content==body
    assert response.headers['content-type']=='image/png'
    (tmp_path/sha).write_bytes(b'corrupt')
    assert c.get(url).status_code==409
