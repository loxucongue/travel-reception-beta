"""Compile field experience into an isolated rehearsal release. No publishing or model calls."""
from copy import deepcopy
import json
import os
from pathlib import Path

from beta.catalog_release import compile_catalog_release
from beta.config import digest
from scripts.advisor_dialogue_nodes import PAIRS, PAIRS_DIGEST
from scripts.tibet_advisor_20261216 import proof

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT/'private/advisor-transfer-20261216'
SOURCE = PAIRS.parent
TIBET = ROOT/'seed/advisor-tibet-practice-20261216.json'
FIELD = ROOT/'seed/advisor-field-practice-20261216.json'
GENERAL = ROOT/'seed/advisor-general-20261216.json'
LINKS = ROOT/'seed/advisor-service-links-20261216.json'
SALES = ['sales','au_chinese','en_advisor']


def read(path):
    return json.loads(path.read_text('utf8'))


def link_services(graph):
    # Apply reviewed associations to a pinned trial only. The original fare,
    # supplier scope, itinerary and entitlements remain immutable.
    for link in read(LINKS):
        route, = [e for e in graph['entities'] if e['id']==link['product'] and e['status']=='approved']
        facts = {f['id']:f for f in route['facts'] if f['status']=='approved' and f['audience']=='customer'}
        item, outline, intro = [facts[link[k]] for k in ('included','outline','copy')]
        if (item['key']!='included' or outline['key']!='route_outline' or intro['key']!='introduction_copy'
                or item['value'].count(link['fragment'])!=1 or link['return_leg'] not in intro['value']['zh']
                or link['travel_day'] not in outline['value']):
            raise ValueError('Check transport and fare sources')
        item['value'] = item['value'].replace(link['fragment'], link['qualified'])
        refs = [*outline['evidence'],*intro['evidence'],proof(LINKS,link['product'])]
        for target in [item]+[f for f in facts.values() if f['key']=='service_scope']:
            if target!=item:
                target['value'] = link['qualified']+'。'+target['value']
            for ref in refs:
                if ref not in target['evidence']:
                    target['evidence'].append(ref)


def configure(parent, tibet, field, general):
    if (not parent['trial_only'] or parent['digest'] != PAIRS_DIGEST or
            digest({k:v for k,v in parent.items() if k!='digest'}) != PAIRS_DIGEST):
        raise ValueError('Review the base candidate before merging methods')
    cfg = deepcopy(parent['config'])
    graph = deepcopy(parent['catalog'])
    cfg['name'] = '顾问经验复核 · 12月16日'
    cfg['modes']['sales']['markets'] = {
        'tw':dict(name='台湾市场', guidance=field['taiwan'], source=FIELD.name+'#taiwan')}
    cfg['modes']['sales']['response_style'] = general['sales_style']
    for key, content in general['methods'].items():
        method = cfg['scoped_methods'].get(key) or cfg['skills'][key]
        method['instructions'] = content
        if key in cfg['scoped_methods']:
            method['evidence'] = [proof(GENERAL, key), *method['evidence']]

    general_intro, = [e for e in cfg['advisor_examples']
                      if e['occasion']=='introduced' and e['mode']=='sales']
    general_intro.update(service_line=general['introduced_line'],
                         evidence=[proof(GENERAL, 'introduced_line'), *general_intro['evidence']])
    for ex in field['examples']:
        copy = dict(ex)
        source = copy.pop('source')
        if not source.strip():
            raise ValueError('Missing experience reference')
        copy.update(status='candidate', evidence=[proof(FIELD,source)])
        cfg['advisor_examples'].append(copy)
    if len({(x['mode'], x['situation']) for x in cfg['advisor_examples']}) != len(cfg['advisor_examples']):
        raise ValueError('Example labels must be unambiguous for provider evidence')

    rules = graph['rules']
    main, = [r for r in rules if r['id']=='tibet-sales-advisor']
    if main['scope']['service_modes'] != SALES or main['scope']['destination_ids'] != ['tibet']:
        raise ValueError('Verify method scope')
    main['value'] = tibet['common']
    main['evidence'] = [proof(TIBET, 'common')]
    expected = {'au-cn-'+suffix for suffix in ('p9','p11','a10','b8','l8','w8')}
    if set(tibet['routes']) != expected:
        raise ValueError('Unexpected product bindings')
    for pid, method in tibet['routes'].items():
        rules.append(dict(id='advisor-'+pid, key='route_advisor', kind='method', status='approved',
                          value=method, scope=dict(product_ids=[pid],service_modes=['sales','au_chinese']),
                          evidence=[proof(TIBET,'routes/'+pid)]))
    for region in ('beijing','jiangnan'):
        rules.append(dict(id='advisor-'+region, key='destination_advisor', kind='method', status='approved',
                          value=field[region], scope=dict(destination_ids=[region],service_modes=SALES),
                          evidence=[proof(FIELD,region)]))
    link_services(graph)
    return cfg, graph


def build():
    parent = read(SOURCE/'candidate.json')
    cfg, graph = configure(parent, read(TIBET), read(FIELD), read(GENERAL))
    previous = os.environ.get('MODEL_PROFILES')
    try:
        os.environ['MODEL_PROFILES'] = (SOURCE/'profiles.json').read_text('utf8')
        snapshot = compile_catalog_release(cfg,graph,trial=True)
    finally:
        if previous is None:
            os.environ.pop('MODEL_PROFILES',None)
        else:
            os.environ['MODEL_PROFILES'] = previous
    expected = deepcopy(parent['catalog'])
    link_services(expected)
    # Review metadata may be normalized by the release compiler.
    from beta.catalog import Catalog
    expected = Catalog.model_validate(expected).model_dump(mode='json')
    if (snapshot['model_spec']['model'] != 'deepseek-flash'
            or any(snapshot[k] != parent[k] for k in ('model_spec','tool_contracts','execution_contract'))
            or any(snapshot['config'][k] != parent['config'][k] for k in ('tools','policy','direct_text_approvals'))
            or any(snapshot['catalog'][k]!=v for k,v in expected.items() if k!='rules')
            or any(r['kind']!='method' for r in snapshot['rules'] if r not in parent['rules'])):
        raise ValueError('Check for catalogue, model or permission drift')
    return snapshot


def save():
    snap = build()
    WORK.mkdir(exist_ok=True,parents=True)
    target = WORK/'candidate.json'
    if not target.exists():
        with target.open('x',encoding='utf8') as out:
            json.dump(snap,out,ensure_ascii=False)
    if read(target)!=snap:
        raise ValueError('A different rehearsal snapshot already exists')
    print(snap['digest'], len(snap['config']['advisor_examples']), len(snap['rules']))


if __name__ == '__main__':
    save()
