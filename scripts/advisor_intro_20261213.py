"""Compile a reviewed, trial-only route introduction from a pinned catalogue."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from beta.catalog_release import compile_catalog_release
from unittest.mock import patch
import os
from beta.catalog_runtime import system_context
from beta.readiness import Probe, inspect_catalog
from scripts.advisor_results_20261213 import BASE, read

PARENT = '09a2f16469848f2ea10f18b7eeb141d3f85340e0d9023a66eef5ec0864a3d75c'
COPY = Path(__file__).with_name('advisor_intro_copy_20261213.json')
ROOT = Path(__file__).resolve().parents[1]
METHOD = """第一次接待時先判斷這位客人想看什麼。客人明確點選有可靠產品對應的選項、回答上輪選線，或想了解一條已確定的行程，就先讓他看到這個產品。廣告曝光、推薦或廣告上的人數本身不代表客人選擇。只有詢價、比較或局部疑問，先回答當前問題。若同時選線又提問，照顧兩件事。
讀 read_catalog 的 available_introductions，首次用 present(kind=introduction, ids=[產品], display_language=對話語言) 依序展示整份主圖、亮點和短說明。保留目前的產品、導遊和聯絡方式政策。沒有適用包時按已核實資料介紹，坦白未確認項。客人插話、改線或要簡版，優先回應新需求，按進度決定是否接續。已看過就往下聊，重看需有客人要求。
看展示回執再接話。先答還沒解決的問題；通常只留一個好回的問題，例如同行幾位或大概何時出發。已說過、未定或不想答的就換個有用的角度，或留空間。接下來回應顧慮，用有根據的細節幫客人決定，再依 contact 方法和服務模式考慮聯繫。"""


def build():
    with patch.dict(os.environ, MODEL_PROFILES=(BASE/'validation/delivery/profiles.json').read_text('utf8')):
        return compile_trial()


def compile_trial():
    source = BASE / 'search-candidates' / PARENT
    prior = compile_catalog_release(read(source/'configuration.json'), read(source/'catalog.json'), trial=True)
    if prior['digest'] != PARENT:
        raise ValueError('Re-review product, rights and date changes before compiling')
    graph, config = deepcopy(prior['catalog']), deepcopy(prior['config'])
    copy = read(COPY)
    routes = {e['id']:e for e in graph['entities'] if e['kind']=='route'}
    if set(routes) != set(copy):
        raise ValueError('Unreviewed route set')
    previous = {p['product_id']:p for p in graph['introductions'] if p['status']=='approved'}
    for old in previous.values():
        old['status']='retired'
    review = dict(source_id=COPY.name, sha256=sha256(COPY.read_bytes()).hexdigest(),
                  source_kind='operator_review',pointer='development rehearsal only')
    media = [m for m in graph['materials'] if m['status']=='approved']
    for rid, pairs in copy.items():
        route = routes[rid]
        old = previous.get(rid,{})
        base = list(route['evidence'])
        for f in route['facts']:
            if f['audience']=='customer' and f['status']=='approved' and f['key'] in (
                    'route_outline','season','introduction','service','service_scope','group_terms','included'):
                for ref in f['evidence']:
                    if ref not in base:
                        base.append(ref)
        if rid=='en-p11':
            # Daily source is separate from the spring programme overview.
            day=next(e for e in graph['entities'] if e['id']==route['module_ids'][7])
            base.extend(day['overnight']['evidence'])
        items = []
        for n,pair in enumerate(pairs,1):
            targets=[]
            for prefix in pair['photos']:
                m, = [m for m in media if m['sha256'].startswith(prefix)]
                if m['usage_permission']['value'] is not True or m['usage_permission']['state']!='known':
                    raise ValueError('Unapproved material')
                if m['id'] not in route['material_ids']:
                    route['material_ids'].append(m['id'])
                if rid not in m['entity_ids']:
                    m['entity_ids'].append(rid)
                targets.append(m['id'])
            fid = f'{rid}-opening-{n}'
            items.append(dict(id=fid+'-photo',kind='material',reference_id=targets[0],
                image_role='overview' if n==1 else 'scene',
                material_by_language={'en':targets[1]} if len(targets)==2 else {}))
            evidence = [*base,dict(review,pointer=f'{rid}/{n}')]
            route['facts'].append(dict(id=fid,key='introduction_copy',audience='customer',
                status='approved',evidence=evidence,value={'zh':pair['zh'],'en':pair['en'],
                    'by_mode':{'au_chinese':{'zh':pair['zh_cn']}}}))
            items.append(dict(id=fid+'-text',kind='fact',reference_id=fid))
        graph['introductions'].append(dict(id=rid+'-opening',version='intro-20261213-'+review['sha256'][:12],
            product_id=rid,service_modes=old.get('service_modes',[]),status='approved',items=items,
            evidence=[*base,dict(review,pointer=rid)]))
    intro = config['skills']['introduction']
    intro.update(summary='Introduce an unambiguous route with its ordered pictures and highlights, then continue the consultation.',
                 instructions=METHOD)
    # Make the decision method available BEFORE the first tool call.
    for spec in config['modes'].values():
        spec['core_skills'].append('introduction')
    candidate=compile_catalog_release(config,graph,trial=True)
    if not candidate['trial_only'] or candidate['model_spec']!=prior['model_spec']:
        raise ValueError('Unexpected execution mode')
    return prior,candidate


def verify(candidate):
    counts=Counter()
    media=set()
    packages={}
    for mode in candidate['config']['modes']:
        methods,_=system_context(candidate,mode,{})
        if sum(m['name']=='introduction' and m['instructions']==METHOD for m in methods)!=1:
            raise ValueError('Missing or duplicated first-turn method')
        for language in ('zh','en'):
            probe=Probe(mode=mode, language=language, as_of='2026-12-13')
            inspected=inspect_catalog(candidate,probe,ROOT/'data/blobs')
            for row in inspected['rows']:
                rid=row['id']
                counts[row['intro']]+=1
                if row['intro']=='scope' and rid.startswith('au-cn-') and mode in ('platform','en_advisor'):
                    continue
                if row['intro']!='available' or row['missing']:
                    raise ValueError((mode,language,rid,row['intro']))
                items=row['items']
                if ([i['kind'] for i in items] != ['material','text']*row['shown_images']
                        or row['shown_images'] not in (3,4) or items[0]['image_role']!='overview'
                        or not all(i['image_role']=='scene' for i in items[2::2])):
                    raise ValueError('Check order, missing images or duplicates')
                ids=[i['material_id'] for i in items[::2]]
                lines=[i['value'] for i in items[1::2]]
                if not all(isinstance(s,str) and s.strip() and i['evidence']
                           for s,i in zip(lines,items[1::2])):
                    raise ValueError('Missing copy or source')
                media.update(ids)
                packages.setdefault(rid,{})[mode+'/'+language]=list(zip(ids,lines))
    if len(packages)!=20 or counts!=Counter(available=136,scope=24):
        raise ValueError('Review release coverage')
    return packages,dict(counts=counts,images=len(media),routes=len(packages))


def main():
    _,trial=build()
    packages,report=verify(trial)
    out=BASE/'opening-candidates'/trial['digest']
    out.mkdir(parents=True,exist_ok=True)
    report.update(digest=trial['digest'],parent=PARENT,trial_only=True)
    for name,data in [('checks',report),('catalog',trial['catalog']),('configuration',trial['config']),
                      ('packages',packages)]:
        path=out/(name+'.json')
        body=json.dumps(data,ensure_ascii=False,indent=2)
        if path.exists() and path.read_text('utf8')!=body:
            raise ValueError('Snapshot drift')
        if not path.exists():
            path.write_text(body,'utf8')
    print(report)


if __name__=='__main__':
    main()
