from pathlib import Path
import hashlib,json
import pytest
from scripts.convert_introductions import convert
from test_introduction import catalog,E
from beta.catalog_release import compile_catalog_release,default_configuration

def test_pending_introduction_blocks_nontrial_release():
 c=catalog();c['introductions'][0]['status']='imported'
 with pytest.raises(ValueError,match='Unreviewed catalogue'):
  compile_catalog_release(default_configuration('c'),c)
 assert compile_catalog_release(default_configuration('c'),c,trial=True)['trial_only']

def test_conversion_preserves_asset_order_and_undated_season(tmp_path):
 c=catalog();c.pop('introductions')
 source={'route_variant':'r','content_sequence':['stay','followup'],'content_groups':{
 'stay':{'initial_delivery':True,'approved_text':'Summer hotel','seasonal_override':{'undated_text':'Hotel depends on season'},'asset_keys':[]},
 'followup':{'initial_delivery':False,'approved_text':'Do not import followup as initial'}}}
 b=json.dumps(source).encode();p=tmp_path/'files/1/r/route-package.json';p.parent.mkdir(parents=True);p.write_bytes(b)
 (tmp_path/'manifest.json').write_text(json.dumps({'files':[{'path':'1/r/route-package.json','source':'source','sha256':hashlib.sha256(b).hexdigest()}]}))
 result,report=convert(c,tmp_path)
 assert len(result.introductions)==1 and len(result.introductions[0].items)==1
 assert result.entities[0].facts[-1].value=='Hotel depends on season'
 assert result.introductions[0].status=='imported'
 p.write_text('{}')
 with pytest.raises(AssertionError):convert(c,tmp_path)
