"""Explicit source-scoped candidate correction; no legacy fare restoration."""
import argparse
import asyncio
from copy import deepcopy
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_trial_20261211 as trial
from beta.catalog_release import compile_catalog_release
from beta.db import put

PARENT=trial.OUT;SOURCE=PARENT/'focus-v2';OUT=PARENT/'source-v3'
PRODUCTS={'au-cn-a10','au-cn-b8','au-cn-l8','au-cn-p11','au-cn-p9','au-cn-w8'}


def correct_scope(graph, source_section):
    if source_section['id']!='4-s3' or '跟台灣 1.0 一樣' not in source_section['title']:
        raise ValueError('Expected original business inheritance section')
    quotation='酒店、車輛、景點、每日行程 沿用台灣版 費用包含／不包含、拼團上限 6 人 沿用台灣版'
    if quotation not in source_section['text']:
        raise ValueError('Source quote changed; manual review required')
    result=deepcopy(graph);changes=[]
    for e in result['entities']:
        if e['id'] not in PRODUCTS:continue
        for f in e['facts']:
            if f['key']!='product_scope':continue
            before=deepcopy(f)
            f['value']={
                'source_market':'Australia Chinese-language adaptation of the Taiwan product',
                'base_product_relationship':'The supplied business document explicitly reuses Taiwan 1.0 itineraries, services, inclusions and fare tables. This is a shared product reference, not evidence that Taiwan travellers cannot use it.',
                'guest_origin':'Established by the guest, not by source market or language',
                'eligibility':'Apply actual document, age, guide and operating conditions; the market label is not an entry rule.',
                'unresolved_base_material':'Unresolved inherited prices and inclusion details are not supplied by this relationship. Query available evidence; never invent or silently restore legacy fares.'}
            for ev in f['evidence']:
                if ev['pointer']=='4-s3':ev['quote']=quotation
            changes.append({'product_id':e['id'],'before':before,'after':deepcopy(f),
                'review':'Development source correction from explicit supplied HTML; not a new eligibility or price approval'})
    if len(changes)!=6:raise ValueError('Unexpected source catalogue; review before migration')
    assert result['prices']==graph['prices'] and result['introductions']==graph['introductions']
    return result,changes


def freeze():
    if OUT.exists():raise ValueError('Preserve prior candidate')
    sections=trial.read(ROOT/'private/business-html-20261206/4-sections.json')
    section=next(s for s in sections if s['id']=='4-s3')
    graph,changes=correct_scope(trial.read(SOURCE/'catalog.json'),section)
    OUT.mkdir();(OUT/'D').mkdir()
    trial.write(OUT/'catalog.json',graph);trial.write(OUT/'source-review.json',changes)
    trial.write(OUT/'profiles.json',trial.read(SOURCE/'profiles.json'))
    cfg=trial.read(SOURCE/'D/configuration.json');trial.write(OUT/'D/configuration.json',cfg)
    sessions=trial.configure();snap=compile_catalog_release(cfg,graph,trial=True)
    with sessions() as db:r=put(db,'release',snap,owner='source-v3');db.commit();rid=r.id
    trial.write(OUT/'D/manifest.json',{'release_id':rid,'digest':snap['digest'],'model_spec':snap['model_spec'],'arm':'D'})
    manifest=trial.read(SOURCE/'manifest.json')
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/advisor_trial_20261211.py',
        OUT/'catalog.json',OUT/'profiles.json',OUT/'D/configuration.json']
    manifest.update(files={str(p.relative_to(ROOT)):trial.hash_file(p) for p in files},
        change='Only product_scope data changed from focus-v2 D; same methods/model/context; no legacy prices added.')
    trial.write(OUT/'manifest.json',manifest)
    print('Six product scope notes corrected in isolated candidate; prices and introduction packages unchanged.')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','node']);p.add_argument('--case',type=int);p.add_argument('--turn',type=int)
    args=p.parse_args()
    if args.action=='freeze':freeze()
    else:
        trial.OUT=OUT;args.arm='D';args.repeat=1;asyncio.run(trial.node(args))
