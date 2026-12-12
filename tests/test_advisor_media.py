import base64
from hashlib import sha256
import json

from test_boundaries import client, env

PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')


def test_archive_uses_png_bytes_even_if_named_jpeg(tmp_path,monkeypatch):
    from scripts import import_business_html_20261206 as intake
    monkeypatch.setattr(intake,'ROOT',tmp_path)
    monkeypatch.setattr(intake,'OUT',tmp_path/'out')
    monkeypatch.setattr(intake,'NAMES',[])
    (tmp_path/'data/blobs').mkdir(parents=True)
    manifest=tmp_path/'private/business-intake-20261206/manifest.json'
    manifest.parent.mkdir(parents=True)
    (tmp_path/'ZB1_park.jpg').write_bytes(PNG)
    item=dict(name='ZB1_park.jpg',path='ZB1_park.jpg',sha256=sha256(PNG).hexdigest())
    manifest.write_text(json.dumps({'archives':[dict(key='test',entries=[item])]}),'utf8')
    image,=intake.extract()['images']
    assert image['mime_type']=='image/png' and image['asset_code']=='ZB1'
    assert (tmp_path/image['blob_path']).read_bytes()==PNG


def test_preview_corrects_existing_image_headers_but_does_not_promote_unknown_file(env,tmp_path,monkeypatch):
    key=sha256(PNG).hexdigest()
    (tmp_path/key).write_bytes(PNG)
    monkeypatch.setenv('BETA_BLOB_ROOT',str(tmp_path))
    c=client(env)
    for mime,expected in [('image/jpeg','image/png'),('application/octet-stream','application/octet-stream')]:
        item={'id':'park','caption':'Example','mime_type':mime,'sha256':key,'blob_path':key,
              'evidence':[{'source_id':'business','source_kind':'business_document'}]}
        record=c.post('/api/domain/catalog',json={'data':{'materials':[item]}}).json()
        result=c.get('/api/domain/catalog/'+record['id']+'/materials/park/preview')
        assert result.content==PNG and result.headers['content-type']==expected
        assert result.headers['x-content-type-options']=='nosniff'
        if expected=='application/octet-stream':
            assert 'attachment' in result.headers['content-disposition']
