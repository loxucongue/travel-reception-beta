"""Reviewed data correction for trial use. No customer text or runtime routing here."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from beta.catalog_actions import read_call
from beta.business_clock import frozen_business_time
from beta.catalog_release import compile_catalog_release
from beta.presentation_context import model_tool_result
from beta.readiness import inspect_catalog, Probe
from scripts.advisor_results_20261213 import BASE, read

SOURCE_NAME = '英文澳洲2.0.html'
SHA = '9269fdfc10dc5b09981c52a9786f3916a0fe69b06e6a1ccc58374dd5cba3ba38'
# Same place, two distinct records. Neither is evidence for any other day.
NIGHTS = (
    ('en-b8', 4, '3-s5-q13', 'Day 4: Over the Gyatso La pass to Rongbuk Monastery and Everest Base Camp — night at Rongbuk'),
    ('en-p11', 8, '3-s5-q11', 'Day 8: Gawu La pass, Rongbuk Monastery, Everest Base Camp — night at Rongbuk'),
)


def reviewed_graph(graph, raw_html, groups):
    if sha256(raw_html).hexdigest() != SHA:
        raise ValueError('Re-review changed HTML before adding stays')
    from bs4 import BeautifulSoup
    text = ' '.join(BeautifulSoup(raw_html.decode('utf8'),'html.parser').stripped_strings)
    result = deepcopy(graph)
    entities = {e['id']:e for e in result['entities']}
    for rid,day,pointer,quote in NIGHTS:
        mid = f'{rid}-d{day}'
        route,unit = entities[rid],entities[mid]
        owners = [e['id'] for e in entities.values() if mid in e['module_ids']]
        if (owners != [rid] or route['kind']!='route' or unit['kind']!='module'
                or route['module_ids'][day-1:day] != [mid]
                or unit['overnight']['state'] != 'unknown' or unit['overnight'].get('evidence')
                or unit['overnight'].get('value') is not None):
            raise ValueError('Changed module ownership, day or prior stay')
        evidence = [e for e in unit['evidence'] if e['source_kind']=='business_document'
                    and e['source_id']==SOURCE_NAME and e['sha256']==SHA and e['pointer']==pointer]
        if (len(evidence)!=1 or groups.get(pointer,'').count(quote)!=1 or text.count(quote)!=1
                or not any(f['key']=='activities' and f['audience']=='customer' and f['status']=='approved'
                           and evidence[0] in f['evidence'] and '住绒布' in f['value'] for f in unit['facts'])):
            raise ValueError('Reconcile daily source and current activity evidence')
        unit['overnight'].update(state='known', value='Rongbuk（絨布）',
                                 evidence=[{**evidence[0],'quote':quote}])
    return result


def build_trial():
    from scripts.advisor_outcomes_20261213 import build
    from scripts.import_business_html_20261206 import OUT, SOURCE
    original=build()
    if original['digest'] != read(BASE/'validation/outcomes/D/manifest.json')['digest']:
        raise ValueError('Changed parent release')
    intake=read(OUT/'extracted.json')
    groups={g['id']:g['text'] for s in intake['sections'] if s['id']=='3-s5' for g in s['groups']}
    graph=reviewed_graph(original['catalog'],(SOURCE/SOURCE_NAME).read_bytes(),groups)
    trial=compile_catalog_release(original['config'],graph,trial=True)
    if (trial['model_spec']!=original['model_spec'] or trial['config']!=original['config']
            or trial['catalog']!=graph or trial['digest']==original['digest']):
        raise ValueError('Unexpected release changes')
    return original,trial


def verify_stays(original, trial, blob_root):
    checks = {}
    for mode in trial['config']['modes']:
        probe = Probe(mode=mode, language='zh', as_of='2026-12-13', inspect_linked_media=True)
        current = inspect_catalog(trial,probe,blob_root)
        before = inspect_catalog(original,probe,blob_root)
        stays = {r['id']:r['stays'] for r in current['rows']}
        diff = [r['id'] for r in before['rows'] if r['stays'] != stays[r['id']]]
        if set(diff) != {r for r,_,_,_ in NIGHTS} or current['invalid_blobs']:
            raise ValueError('Recheck changed scopes or media integrity')
        for rid,row in stays.items():
            args = {'ids':[rid], 'dimensions':['itinerary']}
            with frozen_business_time('2026-12-13T10:00:00+08:00'):
                result = read_call(trial,'read_catalog',args,mode=mode)
            if result['status']!='success':
                raise ValueError('Cannot verify readable schedule')
            item = model_tool_result('read_catalog',args,result)['items'][0]
            sequence = item['itinerary']['overnight_sequence']
            if (sequence['status']=='success') != (row['state']=='documented'):
                raise ValueError('Coverage differs from advisor evidence')
            if row['state']=='partial':
                known = [n['night'] for n in row['nights'] if n['location']]
                missing = [n['night'] for n in row['nights'] if not n['location']]
                if (known != item['itinerary_scope']['overnights']['reference_days']
                        or missing != sequence['unknown_overnight_after_days']
                        or sequence['reference_label_changes'] is not None):
                    raise ValueError('Unverified stay promoted or reference omitted')
        for rid,day,_,_ in NIGHTS:
            if stays[rid]['nights'][day-1]['location']!='Rongbuk（絨布）':
                raise ValueError('Missing reviewed overnight')
        checks[mode]=dict(coverage=dict(Counter(r['state'] for r in stays.values())),
                          changed=diff,checked=current['checked_blobs'],invalid=current['invalid_blobs'])
    return checks


def main():
    original,trial=build_trial()
    checks=verify_stays(original,trial,Path(__file__).resolve().parents[1]/'data/blobs')
    out=BASE/'stay-candidates'/trial['digest']
    out.mkdir(parents=True,exist_ok=True)
    record={'parent':original['digest'],'digest':trial['digest'],'model_spec':trial['model_spec'],
            'source_sha256':SHA,'changed':[(f'{r}-d{n}',p) for r,n,p,_ in NIGHTS],
            'scope':'isolated trial only; no runtime activation or model calls'}
    for name,data in [('catalog',trial['catalog']),('configuration',trial['config']),('review',record),('checks',checks)]:
        path=out/(name+'.json')
        body=json.dumps(data,ensure_ascii=False,indent=2)
        if path.exists() and path.read_text('utf8')!=body:
            raise ValueError('Resolve local snapshot difference')
        if not path.exists():
            path.write_text(body,'utf8')
    print(trial['digest'],len(trial['config']['modes']),'modes')


if __name__=='__main__':
    main()
