"""Build an isolated draft and save check results. No credentials or provider calls."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from beta.catalog_release import compile_catalog_release
from beta.readiness import Probe, inspect_catalog
from beta.replay_timing import timing_audit
from scripts.restore_clean_dependencies_20261212 import MAPS

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'private/guest-focus-20261212/3/guest/D'
OUT=ROOT/'private/advisor-readiness-20261212'
FROZEN={
    'catalog.json':'5d43186eee145e2affba4ae5e7324562df17efce49a04402b01fa63aa703fb1c',
    'configuration.json':'fae03f9557611cfc08d57e362fe8cccc78ff242c11d88c9c9ca4b63352d24244',
    '870-B-1.json':'caddd82ecd94ca55310db3013324b20f28baeba9055f020f6129de32f7854f2d',
    '1535-B-1.json':'5bef5b9fd75422469186ee1a90841c1eaf5827fd493f20fb1beade0cdff6dd2c',
}


def read(name):
    raw=(SOURCE/name).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=FROZEN[name]:
        raise ValueError('Review changed source before reusing approvals')
    return json.loads(raw)


def candidate(data):
    updated=deepcopy(data)
    for rid,mid in MAPS.items():
        package,=[p for p in updated['introductions'] if p['product_id']==rid]
        if package['service_modes']!=['sales'] or package['items'][0]['reference_id']!=mid:
            raise ValueError('Package scope changed')
        package.update(service_modes=['sales','au_chinese'],version='reviewed-au-scope-20261212')
    return updated


def main():
    cfg=read('configuration.json')
    graph=read('catalog.json')
    draft=candidate(graph)
    report={'sources':FROZEN,'purpose':'isolated_draft','timing':{},'checks':{}}
    for name in ('870-B-1.json','1535-B-1.json'):
        tape=read(name)
        report['timing'][name]=timing_audit(tape['dialogue'],tape['case']['timeline'])
    for stage,body in [('baseline',graph),('candidate',draft)]:
        snapshot=compile_catalog_release(cfg,body,trial=True)
        stage_data=report['checks'][stage]={'digest':snapshot['digest'],'modes':{}}
        for mode in cfg['modes']:
            cases={}
            for lang in ('zh','en'):
                params=Probe(mode=mode,language=lang,as_of='2026-12-12',departure='2027-03-20')
                audit=inspect_catalog(snapshot,params,ROOT/'data/blobs')
                if len(audit['rows'])!=20:
                    raise ValueError('Expected 20 routes from frozen source')
                cases[lang]={r['id']:{k:r[k] for k in (
                    'intro','shown_images','coverage','quote_status','offer_count','fares','public_facts'
                )} for r in audit['rows']}
                for r in audit['rows']:
                    if r['missing']:
                        raise ValueError('Missing/corrupt presentation media')
                    if r['id'] in MAPS and r['intro']=='available':
                        keys=[i.get('fact_key') for i in r['items']]
                        if len(keys)!=7 or keys.count('included')!=1 or keys.count('excluded')!=1:
                            raise ValueError('Missing required expense context')
            stage_data['modes'][mode]=cases
    for mode in cfg['modes']:
        for lang in ('zh','en'):
            before=report['checks']['baseline']['modes'][mode][lang]
            after=report['checks']['candidate']['modes'][mode][lang]
            for rid,old in before.items():
                expected=old.copy()
                if mode=='au_chinese' and rid in MAPS:
                    expected.update(intro='available',shown_images=1)
                if after[rid]!=expected:
                    raise ValueError('Unexpected change in '+rid)
    OUT.mkdir(exist_ok=True)
    for name,value in [('catalog',draft),('configuration',cfg),('audit',report)]:
        (OUT/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2),'utf8')
    print('20 routes x 4 modes x 2 languages checked per version. Draft:',stage_data['digest'])


if __name__=='__main__':
    main()
