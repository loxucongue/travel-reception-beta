"""Reproducible local trial. No network, no production publication."""
import json
import os
from copy import deepcopy
from hashlib import sha256
from unittest.mock import patch

from beta.advisor_service import section_basis, show, picture_menu
from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.catalog_service import CatalogService
from beta.config import digest
from scripts.field_candidate import ROOT, TRIAL, SOURCE as METHODS, read

PARENT='e569e2af7ef750609945a675a29cd1cf98d7bf6d592cdbcb5be11c9b5201f6e1'
SOURCE=ROOT/'seed/reviewed-service-20261218.json'


def signed_section(service, product_id, modes, fact_id, material_ids, text):
    row=dict(product_id=product_id,modes=modes,fact_id=fact_id,material_ids=material_ids,text=text)
    return dict(row,basis=section_basis(service,row))


def gallery(choices, graph, modes, book):
    sections=choices['sections']
    svc=CatalogService(graph,mode='sales')
    old=sections['extra_rongbuk']
    if old['basis']!=section_basis(svc,old):
        raise ValueError('Room review no longer applies')
    for mode,tag in [('sales','zh'),('au_chinese','cn')]:
        key='extra_rongbuk' if tag=='zh' else 'extra_rongbuk_cn'
        sections[key]=signed_section(svc,old['product_id'],[mode],old['fact_id'],old['material_ids'],
            {'zh':old['text']['zh'] if tag=='zh' else book['rongbuk_hans'],'en':old['text']['en']})
        for pid,subject,photo in [('au-cn-p11','lake','m-91859d5a08d19044569ae743'),
                                  ('au-cn-p9','lake','m-91859d5a08d19044569ae743'),
                                  ('au-cn-p9','basong','m-dd18b0f4700c483fea52c431')]:
            sections['extra_'+subject+'_'+pid.split('-')[-1]+'_'+tag]=signed_section(
                svc,pid,[mode],pid+'-f4',[photo],{'zh':book[subject][tag],'en':book[subject]['en']})
    # This text-first gallery is not a caption-after-image package. Bind the
    # reviewed slots by ID; preserve each language's own route map.
    pid='winter-harbin-9'
    for lang in ('zh','en'):
        package=svc.introduce([pid],lang)
        first,route,night,room,bed=package['items']
        if ([i['id'] for i in package['items']]!=['winter-opening-'+str(i) for i in range(1,6)] or
                night['material_id']!='m-300c71bd671def87a6604549' or bed['material_id']!='m-e6d6b4c1754bb41f5f096804'):
            raise ValueError('Review winter grouping')
        sections['extra_winter_route_'+lang]=signed_section(svc,pid,list(modes),first['fact_id'],
            [route['material_id'],night['material_id']],{lang:first['value']})
        sections['extra_winter_room_'+lang]=signed_section(svc,pid,list(modes),room['fact_id'],
            [bed['material_id']],{lang:room['value']})


def build():
    base=read(TRIAL/PARENT[:12]/'candidate.json')
    if not base['trial_only'] or PARENT!=base['digest'] or digest({k:v for k,v in base.items() if k!='digest'})!=PARENT:
        raise ValueError('Unreviewed starting release')
    cfg,graph=deepcopy(base['config']),deepcopy(base['catalog'])
    cfg['name']='顾问演练 · 有依据的图文与当下服务'
    data=read(SOURCE)
    previous=read(METHODS)
    def replace(obj,name,field):
        old=obj[field]
        if not old.startswith(previous[name]):
            raise ValueError('Recheck method '+name)
        obj[field]=data[name]+old[len(previous[name]):]
        if 'evidence' in obj:
            obj['evidence'].append(dict(source_id=SOURCE.name,source_kind='operator_review',pointer='/'+name,
                                        sha256=sha256(SOURCE.read_bytes()).hexdigest()))
    for name in ('consultation','contact'):
        replace(cfg['scoped_methods']['sales_'+name],name,'instructions')
    replace(cfg['skills']['reengagement'],'reengagement','instructions')
    replace(next(v for v in graph['rules'] if v['id']=='tibet-sales-advisor'),'tibet','value')
    desk=cfg['delivery_choices']
    desk['reviewed_photos_only']=True
    gallery(desk,graph,cfg['modes'],data)
    # Give the advisor a precise band as well as both cases for a range.
    # The public claim stays conditional. Retain the source disagreement in the catalogue.
    lines=desk['answers']
    for key,doc in list(lines.items()):
        if not key.startswith('age_documents_'):
            continue
        suffix=key.removeprefix('age_documents_')
        boundary=lines['age_review_'+suffix]
        tail=boundary['text']
        band={lang:text.removesuffix('\n'+tail[lang]) for lang,text in doc['text'].items()}
        if any('\n' in text or text==doc['text'][lang] for lang,text in band.items()):
            raise ValueError('Unreviewed eligibility language')
        lines['age_65_74_'+suffix]=dict(doc,text=band,dimensions=['age','travel_document_type'])
        boundary['text']=data['age_check']
        doc['text']={lang:text+'\n'+boundary['text'][lang] for lang,text in band.items()}
    with patch.dict(os.environ,MODEL_PROFILES=json.dumps({cfg['provider']:base['model_spec']}),PAID_MODELS_ENABLED='false'):
        snap=compile_catalog_release(cfg,graph,trial=True)
    release_tool_contracts(snap)
    if snap['catalog']['prices']!=base['catalog']['prices'] or snap['model_spec']!=base['model_spec']:
        raise ValueError('Changed model or prices')
    return snap


PRACTICE=ROOT/'seed/desk-practice-20261218.json'


def with_practice(*,reviewed_actions=False):
    prior=build()
    cfg=deepcopy(prior['config'])
    cfg['delivery_choices']['practice']=read(PRACTICE)
    if reviewed_actions:
        cfg['delivery_choices']['reviewed_service_actions']=True
    with patch.dict(os.environ,MODEL_PROFILES=json.dumps({cfg['provider']:prior['model_spec']}),PAID_MODELS_ENABLED='false'):
        snap=compile_catalog_release(cfg,prior['catalog'],trial=True)
    if snap['model_spec']!=prior['model_spec'] or snap['catalog']!=prior['catalog']:
        raise ValueError('Unexpected change in practice-only control')
    release_tool_contracts(snap)
    return snap


FOCUS=ROOT/'seed/service-focus-20261219.json'


def with_focus():
    previous=with_practice(reviewed_actions=True)
    cfg=deepcopy(previous['config'])
    choices=cfg['delivery_choices']
    patch_data=read(FOCUS)
    for row in choices['practice']:
        row.update(patch_data['practice'])
    for market in patch_data['writing_defaults']:
        cfg['modes'][market['mode']]['markets'][market['market']]['chinese_script']=market['script']
    # Without verified personal evidence a standalone lower-band answer
    # silently drops the upper boundary. Offer paired terms or a clarification.
    lines=choices['answers']
    for key in list(lines):
        if key.startswith('age_65_74_'):
            del lines[key]
        elif key.startswith('clarify_age_review_'):
            lines[key]['text']=patch_data['ask_age']
        elif key.startswith('boundary_age_review_'):
            # This is a directly selectable line as well as a follow-up.
            # No guest evidence is required to choose it, so cover both tails.
            lines[key]['text']=patch_data['age_boundary']
    with patch.dict(os.environ,MODEL_PROFILES=json.dumps({cfg['provider']:previous['model_spec']}),PAID_MODELS_ENABLED='false'):
        snap=compile_catalog_release(cfg,previous['catalog'],trial=True)
    if snap['model_spec']!=previous['model_spec'] or snap['catalog']!=previous['catalog']:
        raise ValueError('The exercise cannot change products or model')
    release_tool_contracts(snap)
    return snap


def verify(snap):
    routes=set()
    scopes={}
    media={m['id']:m for m in snap['catalog']['materials']}
    seen=set()
    sections=snap['config']['delivery_choices']['sections']
    for mode in snap['config']['modes']:
        service=CatalogService(snap['catalog'],mode=mode)
        for pid,item in service.entities.items():
            if item['kind']!='route':
                continue
            for key,variants in picture_menu(service,pid,sections).items():
                for lang,preview in variants.items():
                    res=show(service,pid,lang,key,sections)
                    if res['status']!='success' or not res['cards'][0]['reason'].startswith(preview):
                        raise ValueError((mode,pid,key,lang))
                    refs=res['cards'][0]['material_references']
                    if [r['id'] for r in refs]!=res['detail']['material_ids']:
                        raise ValueError('Mismatched display order')
                    for ref in refs:
                        src=media[ref['id']]
                        if src['id'] not in seen:
                            if sha256((ROOT/src['blob_path']).read_bytes()).hexdigest()!=src['sha256']:
                                raise ValueError('Changed photo')
                            seen.add(src['id'])
                    routes.add(pid)
                    scopes.setdefault('/'.join([mode,pid,lang]),[]).append(key)
    return dict(routes=len(routes),tested_sections=sum(map(len,scopes.values())),photos=len(seen),scopes=scopes)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--practice',action='store_true')
    parser.add_argument('--actions',action='store_true')
    parser.add_argument('--focus',action='store_true')
    args=parser.parse_args()
    snap=with_focus() if args.focus else with_practice(reviewed_actions=args.actions) if args.practice or args.actions else build()
    info=verify(snap)
    folder=TRIAL/snap['digest'][:12]
    folder.mkdir(exist_ok=True)
    for name,data in [('candidate',snap),('projection',info)]:
        path=folder/(name+'.json')
        if path.exists():
            if read(path)!=data:
                raise ValueError('Evidence already exists')
        else:
            path.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    print(snap['digest'],info['routes'],info['tested_sections'],info['photos'])
