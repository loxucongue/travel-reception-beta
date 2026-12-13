"""Exercise the frozen public catalogue rather than the import source alone."""
from collections import Counter
import os
from scripts.harbin_catalog_20261213 import PRODUCT, ROOT, WORK, BASE, read, write, sha256
from beta.catalog_service import CatalogService
from beta.catalog_runtime import system_context
from beta.catalog_release import compile_catalog_release


def verify(trial):
    os.environ['MODEL_PROFILES']=(BASE/'validation/delivery/profiles.json').read_text('utf8')
    assert trial==compile_catalog_release(trial['config'],trial['catalog'],trial=True)
    assert trial['trial_only'] and trial['model_spec']['model']=='deepseek-flash'
    media=read(WORK/'sources.json')['media']
    assert len(media)==len({r['sha256'] for r in media.values()})==66
    refs={e['sha256']:k for k,e in media.items()}
    graph=trial['catalog']
    assets={m['id']:m for m in graph['materials']}
    for entry in media.values():
        file=ROOT/'data/blobs'/entry['sha256']
        assert sha256(file.read_bytes()).hexdigest()==file.name
    routes={e['id']:e for e in graph['entities'] if e['kind']=='route' and e['status']=='approved'}
    assert len(routes)==21 and len(routes[PRODUCT]['module_ids'])==9
    assert len(routes[PRODUCT]['experience_ids'])==17
    assert not any(r['product_id']==PRODUCT for r in graph['prices']+graph['financial_terms'])
    assert trial['config']['modes']['au_chinese']['chinese_script']=='Hans'
    assert trial['config']['modes']['sales']['value_followup_minutes']==15
    winter=routes[PRODUCT]
    vehicles,=[f['value']['options'] for f in winter['facts'] if isinstance(f['value'],dict) and 'options' in f['value']]
    assert [refs[assets[v['material_id']]['sha256']] for v in vehicles]==['HB57','HB58','HB56','HB55','HB54']
    assert all(v['material_id'] in winter['material_ids'] for v in vehicles)
    assert [(v['min_guests'],v['max_guests'],v['vehicle']) for v in vehicles]==[
        (2,3,'5座SUV'),(4,5,'7座商务'),(6,6,'9座'),(7,8,'豪华大9座'),(9,14,'14座中巴')]
    public={refs[m['sha256']] for m in assets.values() if m['sha256'] in refs and m['status']=='approved'}
    assert public==set(media)-{'HB67'}
    report=Counter(vehicle_references=len(vehicles),available_assets=len(public))
    for mode in trial['config']['modes']:
        service=CatalogService(graph,mode=mode)
        for dims,needed in [
            (['itinerary','combination','transport','season'],{'planning_scope','arrival_departure'}),
            (['itinerary','lodging','route_outline'],{'accommodation_spec','planning_scope'}),
            (['lodging'],{'accommodation_spec'}),
        ]:
            item=service.read([PRODUCT],dims)['items'][0]
            facts=[q for f in item['facts'] for q in f.get('qualifying_facts',[])]
            nested=[q for f in facts for q in f.get('qualifying_facts',[])]
            facts.extend(nested)
            assert needed <= {f['key'] for f in facts}
            assert all(f['evidence'] for f in facts)
            report['focused_conditions']+=1
        for count in [2,4,15]:
            q=service.quote(PRODUCT,'2027-01-20',count,0,'private')
            assert not any(q.get(k) for k in ('offers','references','conditional_offers','conditional_references'))
            report['no_fare']+=1
        for query in ['哈尔滨','哈爾濱','J旅','Just Travel','JLv','J Travel','Snow Town','雪乡','Harbin']:
            item=service.search(query,['route'],[],{},{})['matches'][0]
            assert item['entity']['id']==PRODUCT and item['lexical_score']>0
            report['search']+=1
        for rid in routes:
            for language in ['zh','en']:
                package=service.introduce([rid],language)
                if rid.startswith('au-cn-') and mode in ('platform','en_advisor'):
                    assert package['status']=='insufficient_data'
                    report['out_of_scope']+=1
                    continue
                assert package['status']=='success',(mode,rid,language)
                report['packages']+=1
                items=package['items']
                photos=[item['material_id'] for item in items if item['kind']=='material']
                assert 3<=len(photos)==len(set(photos))<=4
                for mid in photos:
                    assert (ROOT/assets[mid]['blob_path']).is_file()
                if rid==PRODUCT:
                    assert [i['kind'] for i in items]==['text','material','material','text','material']
                    assert [refs[assets[mid]['sha256']] for mid in photos]==[('HB65' if language=='en' else 'HB66'),'HB01','HB38']
                    report['short_packages']+=1
                else:
                    assert items[0]['image_role']=='overview'
        for rid in [PRODUCT,'en-t5','beijing-5d']:
            names={x['name'] for x in system_context(trial,mode,{'method_entity_ids':[rid]})[0]}
            assert ('rule:winter-sales' in names)==(rid==PRODUCT)
            assert ('rule:reviewed-overnight-scope' in names)==(rid=='en-t5')
            report['scoped_methods']+=1
    return dict(report,release=trial['digest'],assets=len(media),approved_routes=len(routes))

if __name__=='__main__':
    result=verify(read(WORK/'trial.json'))
    print(result)
    write(WORK/('verified-'+result['release'][:12]+'.json'),result)
