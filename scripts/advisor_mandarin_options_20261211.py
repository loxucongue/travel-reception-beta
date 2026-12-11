"""Restore a documented new-HTML service option through existing fact links.

This is a data migration candidate, not a customer-language/party-size router.
The option is distinct from a confirmed booking, fare or changed itinerary.
"""
from copy import deepcopy

from scripts.advisor_source_review_20261211 import PRODUCTS

SOURCE_ID = '英文澳洲2.0.html'
SECTION = '3-s3'
QUOTE = '四位以上有兩種選擇：自己一團、日期自己排，或參加我們固定團期的中文團（每團4～6人）。您比較喜歡哪一種？'
OBJECT_ID = 'tibet-mandarin-service-options'
FACT_ID = OBJECT_ID + '-four-or-more'


def restore_mandarin_options(graph, sections):
    section = next(s for s in sections if s['id'] == SECTION)
    if QUOTE not in section['text'] or '中文導遊，4位以上' not in section['text']:
        raise ValueError('Service option source changed; re-review the original HTML')
    sources = [ev for e in graph['entities'] for ev in e['evidence']
               if ev['source_id'] == SOURCE_ID and ev.get('sha256')]
    if not sources or len({ev['sha256'] for ev in sources}) != 1:
        raise ValueError('Missing or inconsistent source fingerprint')
    targets = [e for e in graph['entities'] if e['id'] in PRODUCTS]
    if len(targets) != len(PRODUCTS) or any(e['kind'] != 'route' or e.get('supplier_id') != 'china2go'
                                          or 'tibet' not in e['destination_ids'] for e in targets):
        raise ValueError('Review the Chinese Tibet product mapping')
    if any(e['id'] == OBJECT_ID for e in graph['entities']):
        raise ValueError('Candidate already migrated; preserve prior evidence')
    evidence = {**deepcopy(sources[0]), 'pointer': SECTION, 'quote': QUOTE}
    value = {
        'guide_language': 'Mandarin', 'party_min': 4,
        'options': [
            {'group_type': 'private', 'date_arrangement': 'customer-requested dates',
             'meaning': 'A documented service option, not confirmation of inventory or a particular departure.'},
            {'group_type': 'shared', 'date_arrangement': 'scheduled departures',
             'documented_group_size': {'min': 4, 'max': 6}},
        ],
        'unknown': ['applicable fare', 'actual available dates', 'individual itinerary changes'],
        'scope': 'Chinese-guide Tibet service options for four or more guests. The customer chat language does not choose the service. English-private-tour prices, tips and other benefits are not transferred by this option.',
    }
    result = deepcopy(graph)
    result['entities'].append({
        'schema_version': 2, 'id': OBJECT_ID, 'kind': 'knowledge',
        'names': {'zh': '西藏中文导游：四位以上的团型选择',
                  'en': 'Tibet Mandarin guide: group options for four or more'},
        'summary': '中文导游、四位以上可选择独立包团或固定团期拼团；日期库存、价格与具体改动另行核实。',
        'supplier_id': 'china2go', 'destination_ids': ['tibet'],
        'facts': [{'id': FACT_ID, 'key': 'service_options', 'value': value,
                   'evidence': [evidence], 'audience': 'customer', 'status': 'approved'}],
        'evidence': [evidence], 'source_version': 'business-html-20261206-v1', 'status': 'approved',
    })
    changes = []
    for entity in result['entities']:
        if entity['id'] not in PRODUCTS:
            continue
        entity.setdefault('shared_fact_refs', []).append({
            'entity_id': OBJECT_ID, 'fact_ids': [FACT_ID], 'evidence': [evidence], 'status': 'approved',
        })
        changes.append({'product_id': entity['id'], 'linked_fact': FACT_ID,
                        'source': evidence, 'review': 'Development rehearsal source review only; no production policy or fare change.'})
    return result, changes
