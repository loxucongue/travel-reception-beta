"""Rebuild the final isolated candidate and verify product scope with no external actions."""
import json
import os

from beta.catalog_release import compile_catalog_release
from beta.catalog_service import CatalogService
from beta.catalog_runtime import system_text
from scripts.advisor_evidence_20261213 import revise
from scripts.advisor_flash_20261213 import BASE, freeze, read


def build():
    path = BASE/'validation'
    src = path/'verifiedscope'
    os.environ['MODEL_PROFILES'] = json.dumps(read(src/'profiles.json'))
    cfg = read(src/'D/configuration.json')
    graph = read(src/'D/catalog.json')
    if (cfg != revise(read(path/'focused/D/configuration.json'))
            or graph != read(path/'focused/D/catalog.json')):
        raise ValueError('Unreviewed scope change')
    method = cfg['scoped_methods']['sales_consultation']
    method['instructions'] = method['instructions'].replace(
        '先按天看有幾晚或幾段有記載。', '先按天看有幾晚或幾段有記載。住宿次數用 itinerary 的 overnight_sequence 看相鄰晚參考名稱的變化；城市名稱不等於同一家酒店。')
    method['evidence'][0]['pointer']='sales_overnight'
    snap = compile_catalog_release(cfg,graph,trial=True)
    if (snap['model_spec'] != read(src/'manifest.json')['model_spec'] or snap['catalog'] != graph):
        raise ValueError('Model or source changed')
    for mode in cfg['modes']:
        body=system_text(snap,mode,{})
        if (json.dumps(method['instructions'],ensure_ascii=False) in body) != (mode=='sales'):
            raise ValueError('Unexpected effective method')
    service=CatalogService(graph,mode='sales')
    for rid,changes,missing in [('au-cn-p11',7,[]),('jiangnan-5d',None,[3,4])]:
        view=service.itinerary(rid)['overnight_sequence']
        if view['reference_label_changes']!=changes or view['unknown_overnight_after_days']!=missing:
            raise ValueError('Check source before evaluation')
    return snap


if __name__=='__main__':
    freeze('validation','service',read(BASE/'validation/focused/cases.json'),build())
