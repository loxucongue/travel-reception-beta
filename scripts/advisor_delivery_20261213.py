"""Freeze the direct overnight display candidate; no provider calls or new allocation."""
import json
import os
from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import system_text
from scripts.advisor_flash_20261213 import BASE, read, freeze


def build():
    src = BASE/'validation/service'
    os.environ['MODEL_PROFILES'] = json.dumps(read(src/'profiles.json'))
    cfg = read(src/'D/configuration.json')
    graph = read(src/'D/catalog.json')
    method = cfg['scoped_methods']['sales_consultation']
    method['instructions'] = method['instructions'].replace(
        '住宿次數用 itinerary 的 overnight_sequence 看相鄰晚參考名稱的變化；城市名稱不等於同一家酒店。',
        '問換飯店或收行李次數，直接用 present 的 reply_fields=[「stay_pattern」] 按逐晚記錄呈現。若比較兩條路線，分別核對有資料的每一晚。'
    ).replace('之間相差兩個日期','之間相差兩天')
    method['evidence'][0]['pointer']='overnight_reply'
    snap = compile_catalog_release(cfg,graph,trial=True)
    if snap['model_spec']!=read(src/'manifest.json')['model_spec'] or graph!=snap['catalog']:
        raise ValueError('Changed model or material')
    for mode in cfg['modes']:
        if ('stay_pattern' in system_text(snap,mode,{})) != (mode=='sales'):
            raise ValueError('Check method scope')
    return snap


if __name__=='__main__':
    freeze('validation','delivery',read(BASE/'validation/service/cases.json'),build())
