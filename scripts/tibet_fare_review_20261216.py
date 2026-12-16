"""Import a reviewed subset of Chinese-guide fares into a trial catalogue only.

The output is uncompiled. Call the normal release compiler after applying it.
No old runtime messages, profile data, templates or old permit policies are copied.
"""
from copy import deepcopy
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path

from beta.catalog import Catalog

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'private/sales-acceptance-20261215/language/trial/candidate.json'
SOURCE = ROOT / 'private/input-comparison-20261211/production-runs-private.json'
SOURCE_HASH = '087343ecb76dc2b3e3b367c1e54b2da19849e8c98555ba414b0e91f39521cf6b'
EXTRACT = ROOT / 'private/business-html-20261206/4.txt'
EXTRACT_HASH = '5e233156e6cb8b621c209b2d7ebf649d2acc69b27cb9ca8d6c00a0ff97a3ce69'
HTML_HASH = 'f38969837b26f9a4bc44d261dad68d45c3c2d548be07f7de948057a7a96ace64'
SEASONAL = {'au-cn-l8': 'tibet_linzhi_8d', 'au-cn-a10': 'tibet_overview_10d', 'au-cn-b8': 'tibet_essence_8d'}
PEACH = {'au-cn-p9': 'peach_9d_2027', 'au-cn-p11': 'peach_11d_2027'}
# Reviewed product fields cover the itinerary, group size, guide service and inclusions.
SCOPE_HASH = {
    'au-cn-l8': 'bb6c666c915d5c3dcc59bf5f629c76ad4b3047e22d70a621d7e7667f7ab94284',
    'au-cn-b8': 'c9e8f4057ce28cba948b4d9d31ba70503a7332750be4d706210469a532f418be',
    'au-cn-a10': '68d3243e9a65e628002613094242282999555c5b816002cacef104b13f9e323c',
    'au-cn-p9': '3b9eae042e1c5dcc882f2a71f05b067ba342b0dfb29e01818faa3ad4b6c31a3c',
    'au-cn-p11': '3f42b21b9581bf678c6509aea7434cbc38ea8d84f777f1dcd769abb7620d3851',
}
REVIEWED_PEACH = {
    'au-cn-p9': '3bd0cb4311c98503750fda39e4ce15746437fc2c8f0f78a8217b84686642422e',
    'au-cn-p11': '9f50960fcb0eeece018f29cd841a31ef7dcf8097f8fb6c188644f7e32cf0ce9d',
}
NOTICE = 45
NOTICE_TEXT = '自动报价只覆盖提前至少45天的安排。更近日期需按实际证件另行核对，不代表所有旅客都须提前45天或不能出行。'


def _checked(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f'Unreviewed source: {path.name}')
    return data


def _digest(records):
    return sha256(json.dumps(records, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _verify_product(product):
    fields = {'service', 'product_scope', 'price_status', 'arrival_departure',
              'group_terms', 'route_outline', 'price_scope', 'included', 'excluded'}
    facts = [w for w in product['facts'] if w['key'] in fields]
    digest = _digest(facts)
    if (digest != SCOPE_HASH[product['id']] or product['kind'] != 'route'
            or product['source_version'] != 'business-html-20261206-v1'
            or product['supplier_id'] != 'china2go' or product['destination_ids'] != ['tibet']
            or product['status'] != 'approved' or product['evidence'][0]['sha256'] != HTML_HASH):
        raise ValueError(f"Unreviewed product scope: {product['id']}")


def _legacy(route, path):
    return dict(source_id=SOURCE.name, pointer=f'run:15900/input_snapshot/skills/routes/{route}/{path}',
                sha256=SOURCE_HASH, source_kind='legacy_release')


def _fact(product, key, value, evidence):
    return dict(id=f'{product}-review-20261216-{key}', key=key, value=value, scope={'product_ids': [product]},
                evidence=evidence, audience='customer', status='approved')


def _ranges(band, policy):
    # Each tier is an explicit closed interval. Do not price the intervening spring
    # closure, holiday overlaps, winter review months or undocumented departures.
    excluded = set(policy['advisor_months'] + policy.get('review_months', []))
    blocked = policy['unavailable_ranges'] + policy['holiday_ranges']
    for start, end in band['ranges']:
        day, last = date.fromisoformat('2027-' + start), date.fromisoformat('2027-' + end)
        first = None
        while day <= last:
            md = day.isoformat()[5:]
            active = day.month not in excluded and not any(a <= md <= b for a, b in blocked)
            if active and not first:
                first = day
            if first and (day == last or not active):
                yield first.isoformat(), (day if active else day - timedelta(days=1)).isoformat()
                first = None
            day += timedelta(days=1)


def _tiers(group):
    if not group:
        # Standard shared rate only. Never apply another product's discounts.
        yield 'shared', 1, 6, 0, 0
        return
    for kind, lo, hi in [('shared', 1, 3), ('shared', 4, 5), ('private', 4, 4), ('private', 6, 6)]:
        reductions = {group['discounts_per_person'][str(i)] for i in range(lo, hi + 1)}
        if len(reductions) != 1 or (kind == 'shared' and hi >= group['private_from']):
            raise ValueError('Tier boundaries changed')
        extra = group['private_supplements_per_person'][str(lo)] if kind == 'private' else 0
        yield kind, lo, hi, reductions.pop(), extra


def _seasonal(graph, product, source, business, notice):
    pid = product['id']
    route = SEASONAL[pid]
    policy = source['seasonal_pricing']
    group = policy.get('group_pricing')
    if policy['years'] != [2027] or product['offer_ids'] or any(p['product_id'] == pid for p in graph['prices']):
        raise ValueError(f'Unreviewed price collision: {pid}')
    calendar = _legacy(route, 'seasonal_pricing')
    approved = [business, calendar, notice]
    for i, band in enumerate(policy['bands']):
        script = next(t for t in source['scripts'] if t['id'] == band['script_id'])
        amount = band['price_cny']
        if script['status'] != 'active' or f'人民幣¥ {amount:,} /人（2人一間）' not in script['answer_text']:
            raise ValueError('Source tariff and active price text disagree')
        basis = _legacy(route, f'seasonal_pricing/bands/{i}')
        for start, end in _ranges(band, policy):
            for kind, lo, hi, discount, extra in _tiers(group):
                oid = f'{pid}-{start}-{kind}-{lo}-{hi}'
                row = dict(id=oid, product_id=pid, supplier_id=product['supplier_id'], audience='customer',
                           kind='retail', amount=amount+extra-discount, currency='CNY', unit='person',
                           valid_from=start, valid_until=end, party_min=lo, party_max=hi, group_type=kind,
                           children='unknown', status='approved', evidence=[basis, business],
                           eligibility=dict(weekdays=[policy['weekday']] if kind == 'shared' else [],
                                            minimum_notice_days=NOTICE, status='approved', evidence=[calendar, notice]))
                if group:
                    row['calculation'] = dict(base_amount=amount, status='approved',
                        adjustments=[dict(label='独团加价（已计入）', amount=extra), dict(label='人数优惠（已计入）', amount=-discount)],
                        evidence=[_legacy(route, 'seasonal_pricing/group_pricing'), basis])
                graph['prices'].append(row)
                product['offer_ids'].append(oid)

    for fact in product['facts']:
        if fact['key'] == 'price_status' or fact['id'] == pid + '-f1-import-audit':
            fact['status'] = 'retired'
        if fact['key'] == 'product_scope':
            fact['value']['unresolved_base_material'] = '团费限已核对的普通季节档，单住房差、特殊日期和活动需另核。'
    common = {key: policy[key] for key in ('years', 'holiday_ranges', 'unavailable_ranges')}
    common['advisor_months'] = sorted(set(policy['advisor_months'] + policy.get('review_months', [])))
    day = '周' + '一二三四五六日'[policy['weekday']]
    def label(value):
        month, dom = map(int, value.split('-'))
        return f'{month}月{dom}日'
    closure = ''.join(f'{label(a)}至{label(b)}此线路不开放。' for a, b in common['unavailable_ranges'])
    schedule = (f'2027年普通拼团参考{day}出发。{closure}1月、2月、12月及节假日须另核。'
                '3月上旬与中下旬的选择可能不同，不能把部分日期当整月。参考团期不保证成团或余位。')
    party = ('本全览10日的六位同行按独团核价，四位可比较拼团与独团，五位独团另核。人数调整已计入。'
             if group else '限拼团参考，独团与其他优惠另核。')
    scope = '仅中文导游产品，成人每人人民币，两人一房。' + party + '儿童、英文或双语导游、单住差额另核。' + NOTICE_TEXT
    if group:
        # The common 4–6-seat group describes tour capacity. The A10 tariff
        # specifies what happens when six people register together.
        link = next(ref for ref in product['shared_fact_refs']
                    if ref['fact_ids']==['tibet-mandarin-service-options-four-or-more'])
        link['status'] = 'retired'
        proof = [*link['evidence'], _legacy(route, 'seasonal_pricing/group_pricing')]
        specific = ('4位同行可比较拼团与独团，5位独团另核。拼团容量6位，'
                    '本线6位一起报名按独团核价，日期可另询，仍需确认实际接待。')
        product['facts'].append(_fact(pid, 'service_options', {
            'guide_language':'Mandarin', 'party_min':4,
            'options':[{'group_type':'shared','party_max':5,'date_arrangement':'scheduled departures'},
                       {'group_type':'private','date_arrangement':'customer-requested dates'}],
            'scope':specific}, proof))
        fact = next(f for f in product['facts'] if f['key']=='group_terms')
        fact['value'] += specific
        fact['evidence'].extend(proof)
    product['facts'].extend([
        _fact(pid, 'operating_conditions', {'documented_conditions': common}, [calendar]),
        _fact(pid, 'departure_reference', schedule, [calendar]),
        _fact(pid, 'price_scope', scope, approved),
        _fact(pid, 'price_status', '按2027年出发日、团型和人数读取适用价格。其他日期和未列组合另核。', approved),
    ])
    graph['financial_terms'].append(dict(id=pid+'-review-20261216-scope', product_id=pid, kind='pricing_condition',
        description=scope, evidence=approved, status='approved', audience='customer', valid_from='2027-01-01', valid_until='2027-12-31'))


def apply_fares(snapshot):
    """Return a separately compiled-by-caller rehearsal draft. Never edit a release."""
    if snapshot.get('trial_only') is not True:
        raise ValueError('Only rehearsal snapshots are eligible')
    data = json.loads(_checked(SOURCE, SOURCE_HASH))
    routes = json.loads(next(run['input_snapshot'] for run in data['runs'] if run['id'] == 15900))['skills']['routes']
    lines = _checked(EXTRACT, EXTRACT_HASH).decode('utf8').splitlines()

    def proof(first, last):
        return dict(source_id='中文 _ CITS中國國旅環球-China2Go.html', sha256=HTML_HASH,
                    pointer=f'4.txt:L{first}-L{last}', quote='\n'.join(lines[first-1:last]), source_kind='business_document')

    notice = proof(446, 446)
    business = proof(90, 99)
    draft = deepcopy(snapshot)
    graph = draft['catalog']
    products = {e['id']: e for e in graph['entities']}
    for pid in SCOPE_HASH:
        _verify_product(products[pid])
        products[pid]['facts'].append(_fact(pid,'fare_guide_language','Mandarin',[proof(225,230),business]))
    for pid, route in SEASONAL.items():
        _seasonal(graph, products[pid], routes[route], business, notice)
    for pid, route in PEACH.items():
        group = routes[route]['party_pricing']
        prices = [p for p in graph['prices'] if p['product_id'] == pid]
        if _digest(prices) != REVIEWED_PEACH[pid] or {p['id'] for p in prices} != set(products[pid]['offer_ids']):
            raise ValueError(f'Unexpected peach tariff: {pid}')
        for price in prices:
            qty = price['party_min']
            supplement = 0 if price['group_type'] == 'shared' else group['private_supplements_per_person'][str(qty)]
            amount = group['base_price_cny'] + supplement - 200 * max(0, (qty - 2) // 2)
            if int(price['amount']) != amount or price['eligibility']['minimum_notice_days'] != 0:
                raise ValueError('Unexpected original peach price or notice')
            price['eligibility'].update(minimum_notice_days=NOTICE)
            price['eligibility']['evidence'].append(notice)
        for fact in products[pid]['facts']:
            if fact['id'] == pid + '-f1-import-audit':
                fact['status'] = 'retired'
        products[pid]['facts'].append(_fact(pid, 'pricing_condition', NOTICE_TEXT, [notice]))
    draft['catalog'] = Catalog.model_validate(graph).model_dump(mode='json')
    return draft
