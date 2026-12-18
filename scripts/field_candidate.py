"""Build a local-only sales candidate from the reviewed picture release."""
from copy import deepcopy
from pathlib import Path
from hashlib import sha256
import os
import json
from unittest.mock import patch
from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.catalog_service import CatalogService
from beta.advisor_service import section_basis, groups, show
from beta.config import digest

ROOT=Path(__file__).resolve().parents[1]
PARENT='89bb114f327b78e932d0fe50685bb527e019274269bb5225b67cd977a89c0c87'
TRIAL=ROOT/'private/field-guide-20261218'
SOURCE=ROOT/'seed/field-practice-20261218.json'
def read(path):
    return json.loads(path.read_text('utf8'))


def evidence(key):
    return dict(source_id=SOURCE.name, pointer=key,source_kind='operator_review',
                sha256=sha256(SOURCE.read_bytes()).hexdigest())


def room(cfg,graph):
    package=read(ROOT/'private/production-snapshots/20261205T061930Z/files/0/route-packages/peach-11d-2027/route-package.json')
    ids=package['content_groups']['rongbuk_reference']['asset_keys']
    records={x['id']:x for x in read(ROOT/'private/material-export-manifest.json') if x['id'] in ids}
    route='au-cn-p11'
    owner=next(e for e in graph['entities'] if e['id']==route)
    mids=[]
    for key,caption,expected in zip(ids,['絨布旅館歷史參考照 · 雙床客房','絨布旅館歷史參考照 · 衛浴'],
            ['647c1d2962263336c00ad477316837cb5abf4f2071b2c7f3ab385ecc0d2e4a4d','bd20dd87b98e28d718bb80f80ce6ab7d8ec04b2dcf4598fda78888b249911e97'],strict=True):
        meta=records[key]['metadata']
        data=(ROOT/'private/material-blobs'/expected).read_bytes()
        if (sha256(data).hexdigest()!=expected or meta['sha256']!=expected or
                package['route_variant'] not in meta['route_variants']):
            raise ValueError('Review source again')
        target=ROOT/'data/blobs'/expected
        if not target.exists():
            with target.open('xb') as f:f.write(data)
        if sha256(target.read_bytes()).hexdigest()!=expected:raise ValueError('Unexpected local blob')
        ev=[dict(source_id=key,source_kind='operator_review',pointer='trial-only:peach_11d_2027/rongbuk_reference',sha256=expected)]
        mid='m-'+expected[:24]
        graph['materials'].append(dict(id=mid,sha256=expected,blob_path='data/blobs/'+expected,
            mime_type='image/png' if data.startswith(b'\x89PNG') else 'image/jpeg',entity_ids=[route],caption=caption,
            usage_permission=dict(value=True,state='known',evidence=ev),evidence=ev,status='approved'))
        mids.append(mid)
        owner['material_ids'].append(mid)
    row=dict(product_id=route,modes=['sales','au_chinese'],material_ids=mids,
             fact_id='au-cn-p11-review-20261216-service_scope',
             text={'zh':'這兩張是絨布旅館之前的客房和衛浴照片，讓您先看看環境。實際房間、衛浴配置與房況要按日期確認喔。',
                   'en':'These earlier photos show a room and bathroom at Rongbuk. Room availability and bathroom facilities for your dates still need confirmation.'})
    row['basis']=section_basis(CatalogService(graph,mode='sales'),row)
    cfg['delivery_choices']['sections']={'extra_rongbuk':row}


def bundle_terms(answers):
    """Bind each adult document line to the matching upper boundary in the same release."""
    count = 0
    for key, documents in answers.items():
        if not key.startswith('age_documents_'):
            continue
        review = answers.get('age_review_' + key.removeprefix('age_documents_'))
        if (not review or not review.get('fields_only') or not documents.get('fields_only')
                or any(review[k] != documents[k] for k in ('product_id','modes','public_digest','fact_ids'))
                or review['text'].keys() != documents['text'].keys()
                or 'eligibility' not in review['dimensions']):
            raise ValueError('Recheck the source and scope of the adjoining terms')
        documents['text'] = {lang: text + '\n' + review['text'][lang]
                             for lang,text in documents['text'].items()}
        documents['dimensions'] = list(dict.fromkeys(documents['dimensions'] + review['dimensions']))
        count += 1
    return count


def build():
    prior=read(ROOT/'private/guided-20261218/photo-review-89bb114f327b/candidate.json')
    if not prior['trial_only'] or prior['digest']!=PARENT or digest({k:v for k,v in prior.items()if k!='digest'})!=PARENT:
        raise ValueError('Trial release changed')
    cfg,graph=deepcopy(prior['config']),deepcopy(prior['catalog'])
    cfg['name']='顾问演练 · 当下服务与分组交付'
    desk=cfg['delivery_choices']
    desk['self_service']=True
    desk['answers']={k:v for k,v in desk['answers'].items() if not v.get('promise_here')}
    book=read(SOURCE)
    # Keep the source, modes and version binding of each product's eligibility terms.
    # A boundary question is available only where an age review is actually required.
    for key, line in list(desk['answers'].items()):
        if 'age' not in line['dimensions']:
            continue
        line['fields_only']=True
        if 'eligibility' in line['dimensions'] and key.startswith('age_review_'):
            desk['answers']['clarify_'+key]=dict(line, ask_for='composition',
                                                   text=book['age_clarification'],clarify_with='boundary_'+key)
            desk['answers']['boundary_'+key]=dict(line, ask_for='composition',
                                                    text=book['age_boundary'])
    if bundle_terms(desk['answers']) != 12:
        raise ValueError('Review changed product coverage before reusing terms')
    desk['short_replies']=book['short_replies']
    desk['stay_locations']=book['stay_locations']
    labels={e.get('overnight',{}).get('value') for e in graph['entities'] if e['kind']=='module'}
    if not desk['stay_locations'].keys()<=labels:
        raise ValueError('Review changed nightly labels')
    for key in ('consultation','contact'):
        method=cfg['scoped_methods']['sales_'+key]
        original=method['instructions']
        method['instructions']=book[key]
        if key=='consultation':
            method['instructions']+='\n顧問經驗（看情況選，不必逐條做）\n'+'\n'.join(
                topic+'｜'+lesson+limit for _,topic,lesson,limit in book['cases'])
            method['evidence'].append(evidence('/cases'))
        if key=='contact':
            method['instructions']+='\nRecord actual channel choice'+original.split('Record actual channel choice',1)[1]
        method['evidence'].append(evidence('/'+key))
    cfg['skills']['reengagement']['instructions']=book['reengagement']
    cfg['skills']['contact']['instructions']=cfg['skills']['contact']['instructions'].replace(
        'Record any firm promise in commitment.', 'Help here now. Do not promise future checks without an assigned desk.')
    for rule in graph['rules']:
        if rule['id']=='tibet-sales-advisor':
            rule['value']=book['tibet']+'\n'+rule['value']
            rule['evidence'].append(evidence('/tibet'))
        elif rule['id'] in book['regional']:
            rule['value']=book['regional'][rule['id']]+'\n'+rule['value']
            rule['evidence'].append(evidence('/regional/'+rule['id']))
    room(cfg,graph)
    with patch.dict(os.environ,MODEL_PROFILES=json.dumps({cfg['provider']:prior['model_spec']}),PAID_MODELS_ENABLED='false'):
        snap=compile_catalog_release(cfg,graph,trial=True)
    release_tool_contracts(snap)
    if snap['catalog']['prices']!=prior['catalog']['prices'] or snap['model_spec']!=prior['model_spec']:
        raise ValueError('Drift')
    return snap


def verify(snap):
    result={}
    for mode in snap['config']['modes']:
        svc=CatalogService(snap['catalog'],mode=mode)
        for pid,entity in svc.entities.items():
            if entity['kind']!='route':continue
            for lang in ('zh','en'):
                intro=svc.introduce([pid],lang)
                keys=list(groups(intro))
                if pid=='au-cn-p11' and mode in ('sales','au_chinese'):
                    keys.append('extra_rongbuk')
                for key in keys:
                    card=show(svc,pid,lang,key,snap['config']['delivery_choices']['sections'])
                    if card['status']!='success' or not card['cards'][0]['reason']:raise ValueError((pid,lang,key))
                    for ref in card['cards'][0]['material_references']:
                        media=next(v for v in snap['catalog']['materials'] if v['id']==ref['id'])
                        if sha256((ROOT/media['blob_path']).read_bytes()).hexdigest()!=media['sha256']:
                            raise ValueError('Photo changed')
                result[(mode,pid,lang)]=keys
    return {'tested_sections':sum(map(len,result.values())), 'routes':len({k[1] for k,v in result.items() if v}),
            'scopes':{'/'.join(k):v for k,v in result.items()}}


if __name__=='__main__':
    snap=build()
    report=verify(snap)
    folder=TRIAL/snap['digest'][:12]
    folder.mkdir(parents=True,exist_ok=True)
    for name,obj in [('candidate',snap),('projection',report)]:
        file=folder/(name+'.json')
        if file.exists() and read(file)!=obj:raise ValueError('Evidence exists')
        if not file.exists():file.write_text(json.dumps(obj,ensure_ascii=False,indent=2),'utf8')
    print(snap['digest'],report['tested_sections'],report['routes'])
