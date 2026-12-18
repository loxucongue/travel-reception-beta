"""Prepare the reviewed sales methods and picture sequences for a local trial."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'seed/advisor-sales-alignment-20261218.json'


def _methods(cfg, source, proof):
    market = cfg['modes']['sales']['markets']['tw']
    market.update(guidance=source['taiwan'], source=SOURCE.name + '#taiwan')
    contact = cfg['scoped_methods']['sales_contact']
    boundary = 'Record actual channel choice'
    old = contact['instructions']
    if (contact['service_modes'] != ['sales'] or contact['status'] != 'candidate'
            or old.count(boundary) != 1):
        raise ValueError('Review sales contact scope and guest permission instructions')
    contact['instructions'] = source['contact'] + '\n' + old[old.index(boundary):]
    contact['evidence'].insert(0, proof('contact'))

    pricing = cfg['skills']['pricing']
    first, sep, conditions = pricing['instructions'].partition('\n')
    if not sep or not first.startswith('Use the guest’s actual product and quote.'):
        raise ValueError('Review pricing advice before replacing it')
    pricing['instructions'] = source['pricing'] + '\n' + conditions
    cfg['skills']['introduction']['instructions'] += '\n' + source['switch']

    for key, change in source['examples'].items():
        audience, occasion = key.split('/')
        expected_market = '' if audience == 'sales' else audience
        row, = [r for r in cfg['advisor_examples'] if r['mode'] == 'sales'
                and r['occasion'] == occasion and r.get('market', '') == expected_market
                and not r.get('product_ids') and r['status'] == 'candidate']
        row.update(change)
        row['evidence'].insert(0, proof('examples.' + key))


def _approved_facts(product):
    return {f['id']: f for f in product['facts']
            if f['status'] == 'approved' and f['audience'] == 'customer'}


def _check_opening(pack, assets, reviewed):
    """Use only the existing authorized overview. Do not transfer maps between markets."""
    slot, = [s for s in pack['items'] if s.get('image_role') == 'overview']
    ids = {'zh': slot['reference_id'], **slot.get('material_by_language', {})}
    for lang, record in reviewed.items():
        mid = ids.get(lang)
        if (mid != record['id'] or mid not in assets or assets[mid]['sha256'] != record['sha256']
                or pack['product_id'] not in assets[mid]['entity_ids']):
            raise ValueError(f"Review opening illustration {pack['product_id']} {lang}")


def _intro(product, pack, source, proof):
    pid = product['id']
    facts = _approved_facts(product)
    basis = {suffix: facts[pid + '-' + suffix] for suffix in source['source']['copy_fact_suffixes']}
    values = {f['id']: f['value'] for f in basis.values()}
    digest = sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    if digest != source['reviewed_products'][pid] or set(pack['service_modes']) != {'sales', 'au_chinese'}:
        raise ValueError(f'Review changed itinerary or service conditions for {pid}')
    refs = {i['reference_id'] for i in pack['items'] if i['kind'] == 'fact'}

    def replace(suffix, languages, pointer, *links):
        fid = pid + '-' + suffix
        if fid not in refs or facts[fid]['key'] != 'introduction_copy':
            raise ValueError(f'Unknown introduction slot {fid}')
        traditional, simplified, english = languages
        copy = facts[fid]
        copy['value'] = {'zh': traditional, 'en': english, 'by_mode': {'au_chinese': {'zh': simplified}}}
        copy['evidence'].insert(0, proof(pointer))
        for link in links:
            for ref in basis[link]['evidence']:
                if ref not in copy['evidence']:
                    copy['evidence'].append(ref)

    for suffix, languages in source['intro'].get(pid, {}).items():
        replace(suffix, languages, f'intro.{pid}.{suffix}', 'f4', 'clean-group_terms')
    first, last = source['nights'][pid]
    stay = [text.format(a=first, b=last) for text in source['stay']]
    replace('advisor-stay', stay, 'stay', 'f4')
    facts[pid + '-advisor-stay']['evidence'].insert(1, proof('nights.' + pid))
    replace('advisor-service', source['service'], 'service',
            'clean-included', 'clean-travel_pace', 'clean-shopping')
    stamp = proof('reviewed_products.' + pid)
    pack['evidence'].insert(0, stamp)
    pack['version'] = 'sales-20261218-' + stamp['sha256'][:12]


def _topics(product, assets, rows, media):
    pid = product['id']
    facts = _approved_facts(product)
    topics = []
    for key, when, angle, fact_names, *aliases in rows:
        fact_ids = [pid + '-' + suffix for suffix in fact_names]
        material_ids = [media[alias] for alias in aliases]
        if (not fact_ids or set(fact_ids) - facts.keys() or any(
                mid not in assets or mid not in product['material_ids']
                or pid not in assets[mid]['entity_ids'] for mid in material_ids)):
            raise ValueError(f'Review scoped follow-up references for {pid} {key}')
        topics.append(dict(topic_id=f'{pid}-{key}', when=when, angle=angle,
                           material_ids=material_ids, fact_ids=fact_ids))
    return topics


def align_sales(config, catalog):
    """Return fresh trial configuration and graph. Never activate a release or change approval flags."""
    cfg, graph = deepcopy(config), deepcopy(catalog)
    data = SOURCE.read_bytes()
    source = json.loads(data)
    digest = sha256(data).hexdigest()

    def proof(pointer):
        return dict(schema_version=1, source_kind='operator_review', source_id=SOURCE.name,
                    sha256=digest, pointer=pointer, quote='')

    _methods(cfg, source, proof)
    routes = {e['id']: e for e in graph['entities'] if e['kind'] == 'route' and e['status'] == 'approved'}
    assets = {m['id']: m for m in graph['materials'] if m['status'] == 'approved'
              and m['usage_permission']['state'] == 'known' and m['usage_permission']['value'] is True}
    packs = {p['product_id']: p for p in graph['introductions'] if p['status'] == 'approved'}
    for pid, reviewed in source['opening_assets'].items():
        _check_opening(packs[pid], assets, reviewed)
    destination, = [r for r in graph['rules'] if r['id'] == 'tibet-sales-advisor'
                    and r['kind'] == 'method' and r['key'] == 'destination_advisor'
                    and r['scope']['destination_ids'] == ['tibet'] and r['status'] == 'approved']
    # Single hypothetical price and current-trip, like-for-like comparison are different calls.
    prior = '試算其他人數用 query_scope=reference，不改客人資料。比較省多少看同團期適用價檔，日期彈性、獨團加價另看。'
    if destination['value'].count(prior) != 1:
        raise ValueError('Review changed Tibet price-comparison method')
    destination['value'] = destination['value'].replace(prior, source['group_comparison'])
    destination['evidence'].insert(0, proof('group_comparison'))
    for pid, guidance in source['routes'].items():
        rule, = [r for r in graph['rules'] if r['id'] == 'advisor-' + pid and r['kind'] == 'method'
                 and r['status'] == 'approved' and r['key'] == 'route_advisor'
                 and r['scope']['product_ids'] == [pid]
                 and set(r['scope']['service_modes']) == {'sales', 'au_chinese'}]
        rule['value'] = guidance
        rule['evidence'].insert(0, proof('routes.' + pid))
        _intro(routes[pid], packs[pid], source, proof)
    cfg['short_intro_slots'] = source['short_intro_slots']
    cfg['followup_topics'] = {pid: _topics(routes[pid], assets, rows, source['media'])
                              for pid, rows in source['topics'].items()}
    return cfg, graph
