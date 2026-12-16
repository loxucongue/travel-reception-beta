"""Offline rehearsal checks. Run python -m scripts.check_advisor_transfer from the repository root."""
import json
from collections import Counter
from copy import deepcopy
from datetime import date
from hashlib import sha256

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from beta.advisor_dialogue import service_visuals
from beta.catalog_runtime import system_text, update_method_scope
from beta.catalog_service import CatalogService
from beta.context import visible_product_receipts
from beta.db import Record
from scripts.advisor_transfer import FIELD, ROOT, TIBET, build, read


SALES_MODES = {'sales', 'au_chinese', 'en_advisor'}
REGIONS = {'jiangnan': 'advisor-jiangnan', 'beijing': 'advisor-beijing',
           'tibet': 'tibet-sales-advisor', 'northeast-cn': None}
CHINESE = {'au-cn-p11': '2027-03-21', 'au-cn-p9': '2027-03-21',
           'au-cn-b8': '2027-06-10', 'au-cn-a10': '2027-06-08',
           'au-cn-l8': '2027-06-08', 'au-cn-w8': '2027-01-15'}
OVERNIGHT = {'en-t5', 'en-t6', 'en-a8', 'en-c9', 'en-d9', 'en-e10', 'en-f11', 'en-g13'}


def require(condition, *detail):
    if not condition:
        raise AssertionError(detail)


def section(text, heading):
    """Read the actual serialized instruction block rather than trusting a config flag."""
    start = text.index('\n', text.index('\n' + heading) + 1) + 1
    return json.JSONDecoder().raw_decode(text[start:])[0]


def expected(mode, regions, ids):
    names = {REGIONS[d] for d in regions if REGIONS[d] and mode in SALES_MODES}
    if mode in ('sales', 'au_chinese'):
        names.update('advisor-' + pid for pid in ids if pid in CHINESE)
    if set(ids) & OVERNIGHT:
        names.add('reviewed-overnight-scope')
    if 'winter-harbin-9' in ids:
        names.add('winter-sales')
    return names


def prompt_checks(snapshot, counts):
    cfg = snapshot['config']
    routes = {e['id']: e['destination_ids'] for e in snapshot['catalog']['entities']
              if e['kind'] == 'route' and e['status'] == 'approved'}
    require(set(cfg['modes']) == SALES_MODES | {'platform'}, 'Review service modes')
    require(set().union(*routes.values()) == set(REGIONS), 'Review regional bindings')
    require(set(CHINESE) | OVERNIGHT | {'beijing-5d', 'jiangnan-5d', 'winter-harbin-9'} <= routes.keys(),
            'Missing core products')
    tibet, field = read(TIBET), read(FIELD)
    rules = {v['id']: v['value'] for v in snapshot['rules']
             if v['status'] == 'approved' and v['kind'] == 'method'}
    sources = {'tibet-sales-advisor': tibet['common'], 'advisor-jiangnan': field['jiangnan'],
               'advisor-beijing': field['beijing'], **{'advisor-' + pid: rule
                                                        for pid, rule in tibet['routes'].items()}}
    for key, text in sources.items():
        require(text.strip() and rules.get(key) == text, 'Candidate differs from reviewed method', key)

    def check(mode, context, regions, ids):
        raw = system_text(snapshot, mode, context)
        rows = section(raw, 'Active configured methods')
        active = [v for v in rows if v['name'].startswith('rule:')]
        got = [item['method_id'] for item in active]
        want = expected(mode, regions, ids)
        require(set(got) == want and len(got) == len(want), mode, regions, ids, got, want)
        for item in active:
            key = item['method_id']
            require(item['instructions'] == rules[key] and item['evidence'], 'Method text/source', key)
        for key, text in sources.items():
            require((json.dumps(text, ensure_ascii=False) in raw) == (key in want),
                    'Missing or leaked method', mode, ids, key)
        require((json.dumps(field['taiwan'], ensure_ascii=False) in raw) ==
                (context.get('market') == 'tw'), 'Unexpected market guidance', mode, ids)
        counts['serialized_inputs'] += 1

    for mode in cfg['modes']:
        svc = CatalogService(snapshot['catalog'], mode=mode)
        for region in REGIONS:
            result = svc.search('', ['route'], [region], {}, {})
            require(result['status'] == 'success' and result['matches'], 'No search results', region)
            state = {'method_entity_ids': []}
            update_method_scope(state, 'search_catalog', {}, result)
            check(mode, state, [region], [])
            require(state['method_entity_ids'] == [], 'Search inferred product', region)
            counts['searches'] += 1
        for pid, regions in routes.items():
            context = {'method_entity_ids': []}
            result = svc.read([pid], dimensions=['materials'])
            require(result['status'] == 'success', 'Read failed', pid)
            update_method_scope(context, 'read_catalog', {'ids': [pid]}, result)
            check(mode, context, regions, [pid])
            counts['route_mode_pairs'] += 1

    mode = 'sales'
    svc = CatalogService(snapshot['catalog'], mode=mode)
    state = {'market': 'tw', 'method_entity_ids': []}
    check(mode, state, [], [])
    for region in ('tibet', 'jiangnan', 'tibet'):
        update_method_scope(state, 'search_catalog', {}, svc.search('', ['route'], [region], {}, {}))
        check(mode, state, [region], [])
    ids = ['au-cn-p11', 'au-cn-p9']
    update_method_scope(state, 'read_catalog', {'ids': ids[:1]}, svc.read(ids[:1]))
    check(mode, state, ['tibet'], ids[:1])
    update_method_scope(state, 'compare_options', {'ids': ids}, svc.compare(ids, ['duration_days']))
    check(mode, state, ['tibet'], ids)
    for pid in ('au-cn-p9', 'beijing-5d', 'jiangnan-5d', 'winter-harbin-9', 'au-cn-a10'):
        choice = {'field': 'selected_route', 'state': 'known', 'value': pid}
        update_method_scope(state, 'update_trip', choice, {'status': 'success'})
        check(mode, state, routes[pid], [pid])
        counts['selection_changes'] += 1


def exclusion_checks(snapshot, counts):
    """A search, timer, old receipt or advisor takeover is not an invitation to show pictures."""
    product = dict(id='au-cn-p11', kind='route', relationships=['inspected_this_turn'])
    base = {'active_release_id': 'current', 'current_turn_actions': [{'tool': 'quote'}],
            'conversation_focus': {'progress': {'trigger': 'guest_message'}},
            'current_product_evidence': {'products': [product]}}
    receipts = {'release_id': 'current', 'products': {}}
    for change in ({'human_control': True}, {'advisor_collaboration': True},
                   {'current_turn_actions': [{'tool': 'search_catalog'}]},
                   {'conversation_focus': {'progress': {'trigger': 'timer'}}},
                   {'active_release_id': 'other'},
                   {'current_product_evidence': {'products': [product, dict(product, id='au-cn-p9')]}},
                   {'current_product_evidence': {'omitted': True, 'products': [product]}}):
        data = {**deepcopy(base), **change}
        service_visuals(snapshot, 'sales', data, receipts)
        require('service_pictures' not in data['conversation_focus'], 'Unexpected service suggestion', change)
        counts['excluded_visual_contexts'] += 1


def receipt_checks(snapshot, db, counts):
    catalog = snapshot['catalog']
    files = {m['id']: m for m in catalog['materials'] if m['status'] == 'approved'}
    checked = set()
    release = snapshot['digest']
    for mode in ('sales', 'au_chinese'):
        svc = CatalogService(catalog, today=date(2026, 12, 16), mode=mode)
        for pid, day in CHINESE.items():
            intro = svc.introduce([pid])
            require(intro['status'] == 'success', pid, 'introduction')
            pictures = [v for v in intro['items'] if v['kind'] == 'material']
            require(len(pictures) == 4 and len(intro['items']) == 10, pid, 'pack size')
            images = {i['image_role']: i['material_id'] for i in pictures}
            vehicle, stay = images['vehicle'], images['stay']
            lookup = svc.read([pid], dimensions=['materials'])['items'][0]
            usable = {v['id']: v for v in lookup['material_references']}
            require(set(images.values()) <= usable.keys(), pid, 'Missing material')
            for mid in usable.keys() - checked:
                record = files[mid]
                path = (ROOT / record['blob_path']).resolve()
                require(path.is_relative_to((ROOT/'data/blobs').resolve()), mid, 'Unexpected media path')
                require(sha256(path.read_bytes()).hexdigest() == record['sha256'], mid, 'Material hash')
                checked.add(mid)
            cards = {}
            for subset in ((vehicle, stay), (vehicle,), (stay,)):
                view = svc.present([pid], {pid: '参考安排'}, 'recommendation', material_ids=list(subset))
                require(view['status'] == 'success' and view['cards'][0]['material_ids'] == list(subset),
                        pid, 'Wrong order or missing image', subset)
                cards[subset] = view
                counts['card_orders'] += 1
            foreign = next(key for key, m in files.items() if key not in usable and '客房' in m['caption'])
            invalid = svc.present([pid], {pid: '未关联的素材'}, 'recommendation', material_ids=[foreign])
            require(invalid['status'] == 'insufficient_data', pid, 'Cross-product card')
            counts['foreign_rejections'] += 1
            args = dict(product_id=pid, departure=day, party_size=2, children=0, group_type='shared')
            quote = svc.quote(**args)
            require(quote['status'] == ('insufficient_data' if pid == 'au-cn-w8' else 'success'),
                    'Unexpected retail scope', mode, pid, day)
            counts['fare_' + quote['status']] += 1
            session = Record(kind='session', id=mode+pid, payload={'release_id': release})

            def add(payload, *, actor=session.id, kind='presentation', version=release):
                db.add(Record(kind=kind, owner=actor, payload={**payload, 'release_id': version}))

            def inspect(shown, quoted=False):
                db.commit()
                receipts = visible_product_receipts(db, session)
                data = {'active_release_id': release, 'current_turn_actions': [{'tool': 'quote', 'arguments': args}],
                        'conversation_focus': {'progress': {'trigger': 'guest_message'}}}
                focus = data['conversation_focus']
                data['current_product_evidence'] = {'products': [
                    dict(id=pid, kind='route', relationships=['inspected_this_turn'])]}
                service_visuals(snapshot, mode, data, receipts)
                visible = focus['service_pictures']
                require(visible['quoted_before'] == quoted and visible['product_id'] == pid, pid, 'Quote status')
                got = {i['topic']: (i['material_id'], i['picture_shown']) for i in visible['items']}
                require(got == {role: (images[role], role in shown) for role in ('vehicle', 'stay')},
                        'Wrong receipt', mode, pid, got, shown)
                counts['receipt_states'] += 1
                if pid == 'au-cn-p11':
                    data.pop('current_product_evidence')
                    focus.pop('service_pictures')
                    data.update(_display_receipts=receipts, method_entity_ids=[pid])
                    raw = system_text(snapshot, mode, data)
                    require('_display_receipts' not in raw and
                            section(raw, 'Current conversation focus')['service_pictures'] == visible,
                            mode, pid, 'Receipt missing from model input')
                    counts['serialized_receipts'] += 1

            add(intro, version='old-release')
            add(intro, actor='different-session')
            add(intro, kind='draft')
            sibling = 'au-cn-p9' if pid == 'au-cn-p11' else 'au-cn-p11'
            add(svc.introduce([sibling]))
            add({'kind': 'quote', 'product_id': sibling})
            inspect(set())
            if mode == 'sales':
                add(cards[(vehicle,)])
                inspect({'vehicle'})
            else:
                add({**intro, 'items': [i for i in pictures if i['material_id'] == stay]})
                inspect({'stay'})
            add(intro)
            inspect({'vehicle', 'stay'})
            if quote['status'] == 'success':
                add({'kind': 'quote', 'product_id': pid})
                inspect({'vehicle', 'stay'}, quoted=True)
    counts['unique_material_files'] = len(checked)


def main():
    snapshot = build()
    counts = Counter()
    exclusion_checks(snapshot, counts)
    engine = create_engine('sqlite://')
    try:
        Record.__table__.create(engine)
        with Session(engine) as db:
            receipt_checks(snapshot, db, counts)
    finally:
        engine.dispose()
    prompt_checks(snapshot, counts)
    print(json.dumps({'digest': snapshot['digest'], 'offline': True, 'checks': counts}, indent=2))


if __name__ == '__main__':
    main()
