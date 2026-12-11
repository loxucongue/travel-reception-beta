"""Offline, source-pinned review of inherited business context. No DB or activation.

The mapping below is an explicit migration review, not a runtime language rule.
All new records remain imported; the customer projection must be unchanged.
"""
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal
import hashlib
from html import escape
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from beta.catalog import Catalog, CatalogPrice, customer_catalog
from scripts.prepare_inherited_products_20261211 import PRODUCTS

SOURCE = 'private/input-comparison-20261211/production-runs-private.json'
EXPECTED_SHA = '087343ecb76dc2b3e3b367c1e54b2da19849e8c98555ba414b0e91f39521cf6b'
BASE = 'private/advisor-scoped-faq-trial-20261211/catalog.json'
OUT = 'private/inherited-business-review-20261211-v3'

# Each category expresses a reviewed disposition, not automatic approval.
CATEGORIES = {
    'current_outline': ('保留新版', 'scope overview itinerary days landmarks peach_highlights'),
    'calendar': ('拆成日期记录', 'applicability departure'),
    'price': ('拆成价格或费用记录', 'price pricing_policy group_offer cny_departure tips'),
    'new_identity_policy': ('采用新身份条件，不继承旧全局门槛', 'booking'),
    'group': ('提取团型事实，去掉强制转人工指令', 'group departure_group_policy'),
    'inclusion': ('提取包含范围，费用和话术分开', 'included excluded fee_exclusions transport'),
    'equipment': ('保留设备事实，删除效果及浓度保证', 'accommodation hotel hotel_reference equipment vehicle_reference rongbuk'),
    'contract': ('合同约定与赔偿条件分开审核', 'shopping no_shopping followup_20261019_trust'),
    'culture': ('保留文化及参考信息，不承诺即时开放', 'basum_tsozong potala_culture barkhor_culture spring_weather altitude long_drive_rest'),
    'promotion': ('转成有适用范围的案例，不作为权益', 'private_introduction followup_20261019_stars brand_positioning zhaji'),
    'gift': ('逐产品核实赠送权益', 'followup_20261019_tea'),
}
SUFFIXES = {suffix: (category, label) for category, (label, names) in CATEGORIES.items()
            for suffix in names.split()}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def evidence(sha, old, pointer, raw):
    return [{'source_id': 'production-runs-private.json', 'sha256': sha,
             'pointer': f'run:15900/input_snapshot/skills/routes/{old}/{pointer}',
             'quote': raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False, sort_keys=True),
             'source_kind': 'business_document'}]


def in_md(day, ranges):
    md = day.strftime('%m-%d')
    return any(a <= md <= b if a <= b else md >= a or md <= b for a, b in ranges)


def intervals(days):
    result = []
    for day in sorted(set(days)):
        if result and result[-1][1] + timedelta(days=1) == day:
            result[-1][1] = day
        else:
            result.append([day, day])
    return result


def valid_band_intervals(config, ranges):
    """Intersect explicit source years, windows and exclusions, including winter wrap."""
    operating = [(date.fromisoformat(a), date.fromisoformat(b))
                 for a, b in config.get('operating_periods', [])]
    blocked_months = set(config.get('advisor_months', []) + config.get('review_months', []))
    excluded = config.get('holiday_ranges', []) + config.get('unavailable_ranges', [])
    days = []
    for year in config['years']:
        day = date(year, 1, 1)
        while day.year == year:
            if (in_md(day, ranges) and day.month not in blocked_months and
                    not in_md(day, excluded) and
                    (not operating or any(a <= day <= b for a, b in operating))):
                days.append(day)
            day += timedelta(days=1)
    return intervals(days)


def party_options(route):
    """Read explicit price tiers. Unknown private size and 7+ are not extrapolated."""
    party = route.get('party_pricing')
    seasonal = route.get('seasonal_pricing') or {}
    if party:
        progression = party['discount_progression']
        if progression['party_size_step'] <= 0:
            raise ValueError('Invalid source discount step')
        for number in range(1, min(6, party['auto_quote_party_size_max']) + 1):
            discount = progression['amount_step_cny'] * max(
                0, (number - progression['starts_at']) // progression['party_size_step'] + 1)
            yield number, 'shared', 0, discount
            supplement = party['private_supplements_per_person'].get(str(number))
            if supplement is not None:
                yield number, 'private', supplement, discount
    else:
        group = seasonal.get('group_pricing')
        for number in range(1, 7):
            if group:
                discount = group['discounts_per_person'].get(str(number))
                if discount is None:
                    continue
                if number < group['private_from']:
                    yield number, 'shared', 0, discount
                supplement = group['private_supplements_per_person'].get(str(number))
                if supplement is not None:
                    yield number, 'private', supplement, discount
            else:
                # These three products' explicit reviewed group facts give 4:+400, 6:+0.
                # Assert those spans in prepare(); this is not a cross-product default.
                yield number, 'shared', 0, 0
                if number in (4, 6):
                    yield number, 'private', 400 if number == 4 else 0, 0


def price_records(product, entity, old, route, sha):
    party = route.get('party_pricing')
    config = route.get('departure_availability') if party else route['seasonal_pricing']
    source_key = 'party_pricing' if party else 'seasonal_pricing'
    proof = evidence(sha, old, source_key, route[source_key])
    if party:
        proof += evidence(sha, old, 'departure_availability', config)
        bands = [{'script_id': 'party', 'price_cny': party['base_price_cny'], 'ranges': config['ranges']}]
    else:
        bands = config['bands']
    if not party and not config.get('group_pricing'):
        group_fact = next(f for f in route['facts'] if f['id'].endswith('.group'))
        # Exact evidence requirements for the reviewed three source products.
        spans = {
            'tibet_essence_8d': ['4人独立成团原價每人加400', '6人独团原價'],
            'tibet_linzhi_8d': ['4位獨團每人加400元', '6位獨團原價'],
            'tibet_winter_8d': ['4人獨立成團每人加400', '6人原價'],
        }[old]
        if not all(s in group_fact['text'] for s in spans):
            raise ValueError('Reviewed group-price source changed: ' + old)
        proof += evidence(sha, old, f"facts/{route['facts'].index(group_fact)}", group_fact['text'])
    records, room_terms = [], []
    # New foreign-passport requirements differ from the inherited 30-day rule.
    # Keep this unresolved condition visible; never encode a universal 30-day gate.
    condition = {'id': product + '-dependency-price-scope', 'key': 'pending_scope_review',
        'value': {'customer_scope': '继承中文产品的适用客群尚待确认，英语/双语服务另核价',
                  'permit_notice': '按新版证件条件核对；不把旧30天条件扩为所有客人',
                  'inventory': '来源价格和参考班期不代表实时成团或库存'},
        'scope': {'product_ids': [product]}, 'audience': 'internal', 'status': 'conflict', 'evidence': proof}

    def make(id, amount, base, start, end, number, group, supplement=0, discount=0, fixed=False):
        weekdays = [] if fixed or group == 'private' else config.get('weekdays', [config['weekday']] if 'weekday' in config else [])
        return CatalogPrice.model_validate({'id': id, 'product_id': product,
            'supplier_id': entity['supplier_id'], 'audience': 'customer', 'kind': 'retail',
            'amount': amount, 'currency': 'CNY', 'unit': 'person', 'valid_from': start,
            'valid_until': end, 'party_min': number, 'party_max': number, 'group_type': group,
            'children': 'unknown', 'conditions': [condition], 'status': 'imported', 'evidence': proof,
            'eligibility': {'weekdays': weekdays, 'minimum_notice_days': 0, 'evidence': proof, 'status': 'imported'},
            'calculation': {'base_amount': base, 'adjustments': [
                {'label': '独团加价（已计入）', 'amount': supplement},
                {'label': '人数优惠（已计入，不另减早鸟）', 'amount': -discount}],
                'evidence': proof, 'status': 'imported'}}).model_dump(mode='json')

    for band in bands:
        for start, end in valid_band_intervals(config, band['ranges']):
            offers = []
            for number, group, supplement, discount in party_options(route):
                id = f'{product}-dependency-{band["script_id"]}-{start}-{group}-{number}'
                value = Decimal(str(band['price_cny'])) + supplement - discount
                records.append(make(id, value, band['price_cny'], start, end, number, group, supplement, discount))
                offers.append(id)
            if band.get('single_supplement_cny') is not None:
                room_terms.append({'id': f'{product}-dependency-room-{band["script_id"]}-{start}',
                    'product_id': product, 'kind': 'room_supplement', 'description': '该价格区间的单人房差；非自动加收',
                    'amount': band['single_supplement_cny'], 'currency': 'CNY', 'unit': 'person_trip',
                    'valid_from': start.isoformat(), 'valid_until': end.isoformat(),
                    'conditions': ['仅客户单住且该档价格适用时；不推定独行一定单住'],
                    'evidence': proof, 'audience': 'customer', 'status': 'imported',
                    'calculation': {'offer_ids': offers, 'evidence': proof, 'status': 'imported'}})
    for special in config.get('special_departures', []):
        special_proof = evidence(sha, old, f'{source_key}/special_departures/{config["special_departures"].index(special)}', special)
        for number in range(1, 7):
            id = f'{product}-dependency-special-{special["date"]}-shared-{number}'
            record = make(id, special['price_cny'], special['price_cny'], special['date'], special['date'], number, 'shared', fixed=True)
            record['evidence'] += special_proof
            record['calculation']['evidence'] += special_proof
            record['eligibility']['evidence'] += special_proof
            records.append(record)
    return records, room_terms


def fact_review(product, old, route, sha):
    rows = []
    for index, fact in enumerate(route['facts']):
        suffix = fact['id'].rsplit('.', 1)[-1]
        if suffix not in SUFFIXES:
            raise ValueError('Unreviewed fact category: ' + fact['id'])
        category, decision = SUFFIXES[suffix]
        proposal = None
        if category == 'gift':
            if old in ('peach_11d_2027', 'peach_9d_2027'):
                decision = '提取已纠正的影片赠送说明，限本产品'
                proposal = fact['text']
            else:
                decision = '隔离旧免费藏装承诺；不推定其他赠送替代权益'
        if category == 'equipment':
            decision += '；具体住宿优先采用新版行程'
        if category == 'price':
            decision += '；不直接展示旧活动价或重复折扣'
        rows.append({'product_id': product, 'legacy_fact_id': fact['id'], 'category': category,
            'original': fact['text'], 'original_source_ref': fact.get('source_ref'),
            'decision': decision, 'proposed_text': proposal,
            'status': 'offline_review_not_approved', 'evidence': evidence(sha, old, f'facts/{index}', fact['text'])})
    return rows


def clean_terms(product, old, route, sha):
    """Small explicit product proposals. Keep money outside prose fact records."""
    lookup = {f['id'].rsplit('.', 1)[-1]: (i, f) for i, f in enumerate(route['facts'])}

    def proof(suffix):
        i, f = lookup[suffix]
        return evidence(sha, old, f'facts/{i}', f['text'])

    group = {'shared': {'minimum_to_depart': 2, 'capacity': 6, 'solo_signup': True,
                       'confirmed_departure_or_inventory': 'unknown'},
             'private': {'minimum_party': 4, 'five_person_price': 'unknown',
                         'seven_plus_price': 'separate_confirmation'},
             'service_language': 'Chinese; bilingual or English service requires separate arrangement'}
    if old == 'tibet_overview_10d':
        group['six_people_booking'] = 'private_group_no_other_guests'
    group_proof = proof('departure_group_policy') + proof('group' if 'group' in lookup else 'group_offer')
    facts = [{'id': product + '-dependency-group', 'key': 'group_terms', 'value': group,
        'audience': 'customer', 'status': 'imported', 'scope': {'product_ids': [product]}, 'evidence': group_proof}]
    rest = {'shared_tour': '沿途在合适地点安排休息和洗手间；路线及景点停留按拼团安排',
            'private_tour': '调整停留与住宿需按独团条件另行确认',
            'duration': '依实际路段和路况，来源未给固定全程时长'}
    facts.append({'id': product + '-dependency-rest', 'key': 'travel_pace', 'value': rest,
        'audience': 'customer', 'status': 'imported', 'scope': {'product_ids': [product]},
        'evidence': proof('long_drive_rest') + proof('private_introduction')})
    terms = []
    if old in ('tibet_overview_10d', 'tibet_essence_8d', 'tibet_linzhi_8d'):
        terms.append({'id': product + '-dependency-tip', 'product_id': product, 'kind': 'tip',
            'description': '司机和导游建议小费分别每人每天30元，合计60元',
            'amount': 60, 'currency': 'CNY', 'unit': 'person_day',
            'conditions': ['仅本常规线路；费用不含在团费；建议金额非已经收取'],
            'evidence': proof('excluded'), 'audience': 'customer', 'status': 'imported'})
    elif old.startswith('peach_'):
        terms.append({'id': product + '-dependency-tip', 'product_id': product, 'kind': 'tip',
            'description': '原话建议导游司机每人每天30元；分别还是合计未明确',
            'amount': 30, 'currency': 'CNY', 'unit': 'unknown',
            'conditions': ['团费不包含；分别计费或合计尚不明确，无法计算整趟总额'],
            'evidence': proof('tips'), 'audience': 'customer', 'status': 'imported'})
        amount = 3200 if old == 'peach_11d_2027' else 2700
        expected = '3,200' if amount == 3200 else '2,700'
        if expected not in lookup['price'][1]['text']:
            raise ValueError('Reviewed peach room supplement changed')
        terms.append({'id': product + '-dependency-room', 'product_id': product,
            'kind': 'room_supplement', 'description': '桃花标准行程单人房差；只有实际单住时适用',
            'amount': amount, 'currency': 'CNY', 'unit': 'person_trip',
            'valid_from': '2027-03-20', 'valid_until': '2027-04-10',
            'conditions': ['2027桃花对应产品；不能因一人报名自动加收'],
            'evidence': proof('price') + proof('applicability'), 'audience': 'customer', 'status': 'imported'})
    return facts, terms


def prepare(graph, snapshot, sha, blob_root):
    draft = deepcopy(graph)
    entities = {e['id']: e for e in draft['entities']}
    routes = snapshot['skills']['routes']
    assets = {m['key']: m for m in snapshot['available_materials']}
    fact_rows, media, groups, summaries = [], {}, [], []
    for product, old in PRODUCTS.items():
        route = routes[old]; entity = entities[product]
        rows = fact_review(product, old, route, sha); fact_rows.extend(rows)
        prices, terms = price_records(product, entity, old, route, sha)
        clean_facts, other_terms = clean_terms(product, old, route, sha)
        draft['prices'].extend(prices); draft['financial_terms'].extend(terms + other_terms)
        entity['facts'].extend(clean_facts)
        entity['offer_ids'].extend(p['id'] for p in prices)
        # Store only isolated original excerpts. Clean proposals live in the review;
        # no old imperative can silently become current model instructions.
        for index, row in enumerate(rows):
            entity['facts'].append({'id': f'{product}-dependency-original-{index}',
                'key': 'archived_dependency_source', 'value': row['original'], 'audience': 'internal',
                'scope': {'product_ids': [product]}, 'status': 'imported', 'evidence': row['evidence']})
        current = [f for f in entity['facts'] if f['key'] in ('route_outline', 'service', 'reference_scope', 'translation_conflict')]
        summaries.append({'product': product, 'legacy': old, 'source_facts': len(rows),
            'proposed_prices': len(prices), 'source_groups': len(route['introduction_sequence']),
            'current_facts_preserved': [{'id': f['id'], 'key': f['key'], 'value': f['value']} for f in current],
            'old_minimum_notice_days': (route.get('seasonal_pricing') or route.get('departure_availability') or {}).get('minimum_notice_days'),
            'legacy_offer_not_migrated': (route.get('party_pricing') or {}).get('legacy_offer_price_cny'),
            'proposed_group_and_pace': clean_facts,
            'proposed_other_terms': other_terms,
            'proposed_price_matrix': [{k: p[k] for k in ('id', 'amount', 'currency', 'valid_from', 'valid_until',
                'party_min', 'group_type', 'eligibility', 'calculation')} for p in prices],
            'activation': 'pending_explicit_scope_decision'})
        for order, key in enumerate(route['introduction_sequence'], 1):
            original = deepcopy(route['groups'][key])
            for asset_key in original.get('assets', []):
                asset = assets[asset_key]
                path = blob_root / asset['media_hash']
                ok = path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == asset['media_hash']
                if asset_key not in media:
                    media[asset_key] = {'asset_key': asset_key, 'sha256': asset['media_hash'],
                        'name': asset['name'], 'local_hash_verified': ok, 'product_ids': [],
                        'new_library_exact_match': any(m['sha256'] == asset['media_hash'] for m in graph['materials']),
                        'visual_review': 'not_done_in_this_step', 'status': 'offline_dependency_only'}
                media[asset_key]['product_ids'].append(product)
            missing = set(original.get('evidence', [])) - {f['id'] for f in route['facts']}
            groups.append({'product': product, 'order': order, 'key': key, 'original': original,
                'missing_source_fact_ids': sorted(missing),
                'current_map_candidates': list(entity['material_ids']),
                'decision': '保留顺序供比较；新版海报优先，季节覆盖须完整保留；不发布原始销售句',
                'status': 'not_activated_or_claimed_renderable'})
    validated = Catalog.model_validate(draft)
    original = Catalog.model_validate(graph)
    for mode in (None, 'sales', 'consultation'):
        for day in (date(2026, 12, 11), date(2027, 3, 20), date(2027, 7, 1)):
            if customer_catalog(validated, day, mode) != customer_catalog(original, day, mode):
                raise ValueError('Offline review changed customer-visible knowledge')
    report = {'status': 'offline_source_review_not_effective_import', 'source_sha256': sha,
        'source_run': 15900, 'base_sha256': digest(graph), 'products': summaries, 'facts': fact_rows,
        'materials': list(media.values()), 'ordered_groups': groups,
        'database_written': False, 'customer_projection_unchanged': True,
        'introduction_source_gate_passed': not any(g['missing_source_fact_ids'] for g in groups),
        'unresolved_introduction_references': [
            {'product': g['product'], 'group': g['key'], 'missing': g['missing_source_fact_ids']}
            for g in groups if g['missing_source_fact_ids']],
        'new_model_cost': 0, 'pending': [
            '确认新中文产品是否允许继承已清空的旧基础数据，未批准前不激活',
            '费用适用客群与新版证件提前期核对；旧统一30天规则不恢复',
            '住宿/车辆照片逐张复核及介绍文案重组；哈希一致不等于权益已审核',
            '六处有序介绍引用 service.requirements；当前采集的公共/线路事实均无此ID，不能宣称依据完整',
            '北京基线单独处理：原网页年份缺失及长城景点新旧不一致',
            '生效后的同条件真实节点对照、完整生命周期、保留集及发布验收尚未完成']}
    return validated.model_dump(mode='json'), report


def render(report):
    esc = lambda x: escape(str(x))
    parts = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>基础业务资料继承审查</title>',
        '<style>body{font:16px/1.65 system-ui;max-width:1200px;margin:40px auto;padding:0 20px;color:#18283b;background:#fafbfc}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #ccd5dd;padding:10px;text-align:left;vertical-align:top}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#eef2f6;padding:14px}details{margin:16px 0}small{color:#596675}</style>',
        '<h1>基础业务资料继承审查 · 2026-12-11</h1>',
        '<p><b>离线候选，未恢复旧版有效知识、未修改默认版本、未调用付费模型。</b>本步将“缺少基础资料”变成逐项可核对的继承提案。模型选择如何交流；团型、价格、介绍顺序以有范围的记录提供。</p>',
        '<p>新资料与旧资料不是整包互换：保留新版海报、身份条件和已完成的 FAQ 适用范围修复。旧免费藏装、统一健康证明、统一30天办理及夸张供氧宣传不会随候选生效。</p>',
        '<h2>产品覆盖</h2><table><tr><th>产品</th><th>原始事实</th><th>价格候选</th><th>介绍组</th></tr>']
    for p in report['products']:
        parts.append(f'<tr><td>{esc(p["product"])}</td><td>{p["source_facts"]}</td><td>{p["proposed_prices"]}</td><td>{p["source_groups"]}</td></tr>')
    parts.append('</table><h2>每条来源的取舍</h2>')
    for p in report['products']:
        parts.append(f'<details><summary>{esc(p["product"])} · 原文、处理方式、新版优先依据</summary>')
        parts.append('<pre>' + esc(json.dumps(p['current_facts_preserved'], ensure_ascii=False, indent=2)) + '</pre>')
        for f in (x for x in report['facts'] if x['product_id'] == p['product']):
            parts.append(f'<h3>{esc(f["legacy_fact_id"])}</h3><p>{esc(f["decision"])}</p><pre>{esc(f["original"])}</pre>')
        parts.append('</details>')
    parts.append('<h2>团型、价格与计算候选</h2><p>以下金额仅为旧来源的隔离转换提案，不是现行报价。日期已与停售、节假日及明确经营期间相交；客群与证件条件尚未批准。冬游未扩成2026年初或2027年底，旧活动承诺未转为新客价格。</p>')
    for p in report['products']:
        parts.append(f'<details><summary>{esc(p["product"])} · {p["proposed_prices"]}条带条件价格及团型/费用</summary>')
        parts.append('<pre>' + esc(json.dumps({'group_and_pace': p['proposed_group_and_pace'], 'terms': p['proposed_other_terms']}, ensure_ascii=False, indent=2)) + '</pre>')
        parts.append('<table><tr><th>日期</th><th>团型/人数</th><th>每人CNY</th><th>计算</th></tr>')
        for price in p['proposed_price_matrix']:
            c = price['calculation']
            formula = str(c['base_amount']) + ''.join(' + (' + str(a['amount']) + ')' for a in c['adjustments'])
            parts.append(f'<tr><td>{esc(price["valid_from"])}～{esc(price["valid_until"])}</td><td>{esc(price["group_type"])} / {price["party_min"]}</td><td>{esc(price["amount"])}</td><td>{esc(formula)}</td></tr>')
        parts.append('</table></details>')
    parts.append('<h2>介绍与素材</h2><p>共%d个不同素材，%d个文件哈希已核验；逐张视觉审核本步未执行。介绍组保留完整原字段（含季节替代），不把只含文字的计划说成已展示。</p>' % (len(report['materials']), sum(m['local_hash_verified'] for m in report['materials'])))
    if report['unresolved_introduction_references']:
        parts.append('<p><b>介绍来源门槛未通过：</b>以下原始引用无法在已采集快照中找到。需重新绑定真实事实；欢迎语应归方法，不补造事实ID。</p><pre>' + esc(json.dumps(report['unresolved_introduction_references'], ensure_ascii=False, indent=2)) + '</pre>')
    for p in report['products']:
        parts.append(f'<details><summary>{esc(p["product"])} · 有序介绍原始记录</summary><pre>')
        parts.append(esc(json.dumps([g for g in report['ordered_groups'] if g['product'] == p['product']], ensure_ascii=False, indent=2)) + '</pre></details>')
    parts.append('<h2>下一步及当前限制</h2><ul>' + ''.join('<li>' + esc(x) + '</li>' for x in report['pending']) + '</ul>')
    parts.append('<p>程序检查：候选模型校验通过；三个日期、三个模式的对客知识投影与修改前完全一致。财务记录全部 imported，适用客群/提前期留有未解决条件，不能直接批准成当前报价。</p>')
    return '\n'.join(parts) + '</html>'


def main():
    raw = (ROOT / SOURCE).read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA:
        raise ValueError('Reviewed production snapshot changed')
    snapshot = json.loads(next(r for r in json.loads(raw)['runs'] if r['id'] == 15900)['input_snapshot'])
    graph = json.loads((ROOT / BASE).read_text(encoding='utf8'))
    draft, report = prepare(graph, snapshot, EXPECTED_SHA, ROOT / 'private/material-blobs')
    out = ROOT / OUT
    out.mkdir(exist_ok=True)
    for name, value in [('draft-catalog.json', draft), ('review.json', report)]:
        path = out / name
        content = json.dumps(value, ensure_ascii=False, indent=2)
        if path.exists() and path.read_text(encoding='utf8') != content:
            raise ValueError('Preserve prior review; use a new version')
        path.write_text(content, encoding='utf8')
    (ROOT / 'docs/inherited-business-review-20261211.html').write_text(render(report), encoding='utf8')
    summary = deepcopy({k: report[k] for k in ('status', 'source_sha256', 'source_run', 'base_sha256', 'products', 'pending', 'database_written', 'customer_projection_unchanged', 'introduction_source_gate_passed', 'unresolved_introduction_references', 'new_model_cost')})
    # Keep the full source trail in the protected draft; the report need not
    # duplicate the same source configuration in every party/date calculation.
    for product in summary['products']:
        for fact in product['proposed_group_and_pace']:
            fact.pop('evidence')
        for term in product['proposed_other_terms']:
            term.pop('evidence')
        for price in product['proposed_price_matrix']:
            price['eligibility'].pop('evidence')
            price['calculation'].pop('evidence')
    summary.update(fact_count=len(report['facts']), material_count=len(report['materials']),
                   verified_material_count=sum(x['local_hash_verified'] for x in report['materials']),
                   ordered_group_count=len(report['ordered_groups']), draft_sha256=digest(draft))
    (ROOT / 'docs/inherited-business-review-20261211.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps({k: summary[k] for k in ('status', 'fact_count', 'material_count', 'verified_material_count', 'ordered_group_count', 'customer_projection_unchanged')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
