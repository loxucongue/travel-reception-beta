"""Build a private search-only catalogue revision and replay saved tool arguments offline."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json

from beta.business_clock import business_date, frozen_business_time
from beta.catalog_actions import CONTRACTS, read_call
from beta.catalog_release import compile_catalog_release
from beta.catalog_service import CatalogService
from scripts.advisor_overnights_20261213 import BASE, SHA, SOURCE_NAME, build_trial, read

PARENT = 'b17d275e643a146a08d072063466b58345a10ade8be3bd5c2990b4dbfee86629'
FAQ = '3-s15-q12'
ALIASES = ['Flight / flights / airfare from Australia', '澳洲出發機票', '澳大利亚出发机票']


def build_search_trial():
    from bs4 import BeautifulSoup
    from scripts.import_business_html_20261206 import OUT, SOURCE
    _, parent = build_trial()
    raw = (SOURCE / SOURCE_NAME).read_bytes()
    if parent['digest'] != PARENT or sha256(raw).hexdigest() != SHA:
        raise ValueError('Review changed parent or source first')
    text = ' '.join(BeautifulSoup(raw.decode('utf8'), 'html.parser').stripped_strings)
    article, = [g for section in read(OUT / 'extracted.json')['sections']
                for g in section['groups'] if g['id'] == FAQ]
    quote = 'Flights aren’t included in the tour'
    graph = deepcopy(parent['catalog'])
    item, = [e for e in graph['entities'] if e['id'] == FAQ]
    facts = {f['key']: f for f in item['facts'] if f['audience']=='customer' and f['status']=='approved'}
    ref = facts['reviewed_reference']
    if (text.count(quote) != 1 or article['text'].count(quote) != 1
            or item['aliases'] or item['kind'] != 'knowledge' or item['status'] != 'approved'
            or not any(e['source_id']==SOURCE_NAME and e['pointer']==FAQ and e['sha256']==SHA
                       for e in item['evidence'])
            or facts['product_scope']['value'].get('origin_market') != 'Australia'
            or '机票不包含' not in ref['value']
            or set(ref['qualifier_fact_ids']) != {facts[k]['id'] for k in ('product_scope','source_service_scope')}):
        raise ValueError('Review flight evidence and linked qualifications before indexing')
    item['aliases'] = list(ALIASES)
    trial = compile_catalog_release(parent['config'], graph, trial=True)
    if (trial['config'] != parent['config'] or trial['catalog'] != graph
            or trial['model_spec'] != parent['model_spec'] or trial['digest'] == PARENT):
        raise ValueError('Unexpected changes outside the trial search metadata')
    return parent, trial


def ids(result):
    return [m['entity']['id'] for m in result['matches']]


def verify(trial):
    results = {}
    with frozen_business_time('2026-12-13T00:00:00+08:00'):
        for mode in trial['config']['modes']:
            def lookup(name, **kwargs):
                return read_call(trial, name, kwargs, mode=mode)
            details = lookup('read_catalog', ids=[FAQ], dimensions=['reviewed_reference'])
            if not details.get('items'):
                results[mode] = 'not visible'
                continue
            entry, = details['items']
            claim, = entry['facts']
            if {q['key'] for q in claim['qualifying_facts']} != {'product_scope','source_service_scope'}:
                raise ValueError('Focused read lost qualifications')
            ranks = []
            for query in ['Is airfare covered on departures from Melbourne?', 'Are flights included from Australia?',
                          '澳洲出發含機票嗎', '澳大利亚出发机票包含吗']:
                matches = lookup('search_catalog', query=query, kinds=['knowledge'], destination_ids=['tibet'])
                rank = ids(matches).index(FAQ)
                match = matches['matches'][rank]
                for key in ('product_scope','source_service_scope'):
                    condition, = match['planning_conditions'][key]
                    if condition['id'] not in {q['id'] for q in claim['qualifying_facts']}:
                        raise ValueError('Search scope does not match the source')
                # Other articles can publish source_answer with their own approval.
                # This one must expose only its reviewed copy and conditions.
                payload = json.dumps([details,match],ensure_ascii=False)
                if ('source_answer' in payload or 'Flights aren’t included in the tour' in payload
                        or '3-s15-q12-f1' in payload):
                    raise ValueError('Internal version of this article in customer results')
                ranks.append(rank+1)
            if FAQ in ids(lookup('search_catalog', query='airfare', kinds=['knowledge'],destination_ids=['beijing'])):
                raise ValueError('Destination filter failed')
            results[mode] = ranks
    if not isinstance(results.get('en_advisor'),list):
        raise ValueError('English verification missing')
    return results


def replay(parent, trial):
    counts = Counter()
    changes = []
    for group in ('delivery','outcomes'):
        cache = {}
        for path in sorted((BASE / 'validation' / group / 'D').glob('*-B-*.json')):
            record = read(path)
            counts['records'] += 1
            mode = record['case']['mode']
            for i, turn in enumerate(record['dialogue'], 1):
                for event in turn['tool_evidence']:
                    if event['name'] != 'search_catalog':
                        continue
                    args = CONTRACTS['search_catalog'][0].model_validate(event['arguments']).model_dump()
                    with frozen_business_time(turn['business_time']):
                        key = (mode,business_date())
                        if key not in cache:
                            cache[key] = [CatalogService(s['catalog'],mode=mode) for s in (parent,trial)]
                    before, after = [ids(service.search(**args)) for service in cache[key]]
                    counts['searches'] += 1
                    if before != after:
                        changes.append(dict(group=group, label=record['label'],turn=i,
                                            before=before,after=after))
    return dict(counts=dict(counts),changes=changes)


def main():
    parent, trial = build_search_trial()
    report = dict(parent=PARENT, digest=trial['digest'], source=SHA, entry=FAQ,
                  probes=verify(trial), replay=replay(parent, trial))
    # This check concerns the frozen test tapes only, never online ranking.
    changed = report['replay']['changes']
    if (report['replay']['counts'] != {'records':64,'searches':125}
            or [(c['group'],c['label'],c['turn']) for c in changed] !=
                [('delivery','900026-B-1',i) for i in (1,2)]
            or any(FAQ in c['before'] or c['after'] != [FAQ,*c['before'][:-1]] for c in changed)
            or any(ranks != [1,1,1,1] for ranks in report['probes'].values())):
        raise ValueError('Re-review the saved queries, service scope or rank changes')
    print(json.dumps(report,ensure_ascii=False))
    out = BASE / 'search-candidates' / trial['digest']
    for name, data in [('catalog',trial['catalog']),('configuration',trial['config']),('checks',report)]:
        path = out / (name+'.json')
        body = json.dumps(data,ensure_ascii=False,indent=2)
        out.mkdir(parents=True,exist_ok=True)
        if path.exists() and path.read_text('utf8') != body:
            raise ValueError('Review changed snapshot')
        if not path.exists():
            path.write_text(body,'utf8')


if __name__ == '__main__':
    main()
