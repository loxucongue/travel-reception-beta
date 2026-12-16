"""Offline reachability review for the 142 historical advisor feedback items.

Run from the project root with python -m scripts.advisor_binding_review --batch {a,b,c,d,e}.
Prints counts and feedback IDs only. No model, network, database or production writes.
The optional --examples check reuses the existing local test fixtures and needs pytest.
"""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import sys

from beta.catalog_runtime import read_call, system_text, update_method_scope
from beta.catalog_service import CatalogService
from beta.followup_schedule import due_time
from scripts.advisor_feedback_audit import ROOT, audit, binding, read
from scripts.check_advisor_transfer import CHINESE, section

DAY = date(2026, 12, 16)
BATCH_ROOT = ROOT / 'private/advisor-integrity-20261216'


def check(condition, *detail):
    if not condition:
        raise ValueError(detail)


def walk_catalog(snapshot, refs):
    """Exercise catalog fields, introduction packages, referenced pictures and method scope."""
    cat, cfg = snapshot['catalog'], snapshot['config']
    products = {item['id']: item for item in cat['entities'] if item['status'] == 'approved'}
    images = {m['id']: m for m in cat['materials'] if m['status'] == 'approved'}
    svc = CatalogService(cat, today=DAY, mode='sales')
    counts = Counter()
    modes = defaultdict(set)
    for ref in refs:
        kind, *keys = ref.split('.')
        key = keys[0] if keys else ''
        if kind in ('f', 'x'):
            result = svc.read([key], dimensions=keys[1:] or None)
            check(result['status'] == 'success' and result['items'][0]['id'] == key, ref)
            if kind == 'f':
                visible = [f for f in result['items'][0]['facts'] if f['key'] == keys[1]]
                check(visible and all(f.get('evidence') and f.get('value') is not None for f in visible), ref)
            counts[kind] += 1
        if kind == 'i':
            result = svc.introduce([key], display_language='en' if key.startswith('en-') else 'zh')
            check(result['status'] == 'success' and result['items'], ref, result['status'])
            counts[kind] += 1
        if kind == 'u':
            image = images[key]
            path = (ROOT / image['blob_path']).resolve()
            check(path.is_relative_to((ROOT / 'data/blobs').resolve()), ref)
            check(sha256(path.read_bytes()).hexdigest() == image['sha256'], ref)
            for parent in image['entity_ids']:
                if parent not in products:
                    continue
                row = svc.read([parent], dimensions=['materials'])['items'][0]
                if not any(m['id'] == key for m in row['material_references']):
                    continue
                show = svc.present([parent], {parent: '演练图片'}, 'recommendation', material_ids=[key])
                if show['status'] == 'success' and show['cards'][0]['material_ids'] == [key]:
                    counts[kind] += 1
                    break
            else:
                raise ValueError(('No valid picture presentation', ref))
        if kind in ('d', 'j'):
            field = 'product_ids' if kind == 'j' else 'destination_ids'
            rule, = [r for r in snapshot['rules'] if key in r['scope'][field]
                     and r['kind'] == 'method' and r['status'] == 'approved']
            for mode in cfg['modes']:
                eligible = not rule['scope']['service_modes'] or mode in rule['scope']['service_modes']
                if kind == 'j':
                    ctx = {'method_entity_ids': []}
                    update_method_scope(ctx, 'read_catalog', {'ids': [key]}, svc.read([key]))
                else:
                    ctx = {'method_destination_ids': [key], 'method_entity_ids': []}
                    update_method_scope(ctx, 'search_catalog', {}, svc.search('', ['route'], [key], {}, {}))
                active = section(system_text(snapshot, mode, ctx), 'Active configured methods')
                found = any(r['method_id'] == rule['id'] and r['instructions'] == rule['value'] for r in active)
                check(eligible == found, ref, mode)
                if found:
                    modes[ref].add(mode)
            counts[kind] += 1
    return dict(counts), {ref: sorted(active) for ref, active in modes.items()}


def inspect_offers(snapshot, refs):
    cat = snapshot['catalog']
    svc = CatalogService(cat, today=DAY, mode='sales')
    linked = {r[2:] for r in refs if r.startswith('q.')}
    prices = [p for p in cat['prices'] if p['status'] == 'approved' and p['product_id'] in linked
              and p['audience'] == 'customer' and p['kind'] == 'retail']
    seen = set()
    for p in prices:
        if p['id'] in seen:
            continue
        start, end = (date.fromisoformat(p[field]) for field in ('valid_from', 'valid_until'))
        for offset in range((end - start).days + 1):
            result = svc.quote(p['product_id'], (start + timedelta(days=offset)).isoformat(),
                               p['party_min'], 0, p['group_type'])
            if result['status'] == 'success':
                seen.update(x['offer_id'] for x in result['offers'])
                if p['id'] in seen:
                    break
    fee_records = set()
    for ref in refs:
        if ref.startswith('b.'):
            _, pid, kind = ref.split('.')
            result = svc.quote(pid, CHINESE.get(pid, '2027-04-01'), 2, 0, 'shared')
            info = {x['id'] for x in result['financial_terms'] if x['kind'] == kind}
            check(info, ref)
            fee_records.update(info)
    missed = [p['id'] for p in prices if p['id'] not in seen]
    return {'linked_routes': sorted(linked), 'retail_records': len(prices),
            'missed_retail': missed, 'term_records': len(fee_records)}
def methods(snapshot, refs):
    cfg = snapshot['config']
    tools = {spec['function']['name'] for spec in snapshot['tool_contracts']}
    check(tools == set(cfg['tools']), 'tool contract drift')
    check({r[2:] for r in refs if r.startswith('t.')} <= tools, 'unlisted tool')
    ids = defaultdict(set)
    for mode, info in cfg['modes'].items():
        main = system_text(snapshot, mode, {})
        check(cfg['identity'] in main and info['goal'] in main, mode, 'missing identity or goal')
        for name in cfg['skills']:
            result = read_call(snapshot, 'load_skill', {'name': name}, mode=mode)
            check(result['status'] == 'success' and result['instructions'], mode, name)
            ids[result['method_id']].add(mode)
    for ref in refs:
        if ref.startswith(('s.', 'r.')):
            check(ids[ref[2:]], ref)
    tw = cfg['modes']['sales']['markets']['tw']['guidance']
    needle = json.dumps(tw, ensure_ascii=False)
    check(needle in system_text(snapshot, 'sales', {'market': 'tw'}), 'missing Taiwan market')
    check(needle not in system_text(snapshot, 'sales', {}), 'unexpected Taiwan market')
    return {k: sorted(v) for k, v in sorted(ids.items())}


def schedules(cfg):
    """Timing probes for explicitly scheduled purposes, not a promise to schedule or send."""
    at = datetime(2026, 12, 16, 2, 0, tzinfo=timezone.utc)
    rows = {}
    for mode, info in cfg['modes'].items():
        out = {}
        for purpose in ('value_followup', 'contact_invitation', 'alternative_introduction'):
            if purpose == 'contact_invitation' and not info['proactive_contact']:
                out[purpose] = 'prohibited'
                continue
            due = due_time({'timing': 'after_response', 'purpose': purpose}, cfg['policy'], at, mode=info)
            out[purpose] = int((due - at).total_seconds() / 60)
        rows[mode] = out
    return rows


def binding_delta(baseline, current):
    """Compare reviewed positions separately from changes to source metadata."""
    def omit_evidence(obj):
        if isinstance(obj, dict):
            return {key: omit_evidence(value) for key, value in obj.items() if key != 'evidence'}
        if isinstance(obj, list):
            return [omit_evidence(value) for value in obj]
        return obj

    old, new = audit(baseline), audit(current)
    changed = Counter()
    affected = {}
    for a, b in zip(old, new, strict=True):
        check(a['id'] == b['id'] and a['bindings'] == b['bindings'], 'feedback index drift')
        check(not a['missing'] and not b['missing'], 'unresolved binding')
        diffs = {key for key in a['bindings'] if a['trace'][key] != b['trace'][key]}
        if diffs:
            changed.update(diffs)
            affected[a['id']] = diffs
    left, right = omit_evidence(baseline), omit_evidence(current)
    content = {ref for ref in changed if binding(left, ref) != binding(right, ref)}
    return {
        'from': baseline['digest'], 'to': current['digest'],
        'changed_by_reference': dict(sorted(changed.items())),
        'changed_occurrences': sum(changed.values()), 'affected_rows': len(affected),
        'content_occurrences': sum(changed[key] for key in content),
        'content_rows': sum(bool(refs & content) for refs in affected.values()),
        'evidence_only_references': sorted(set(changed) - content),
    }


def review(snapshot, examples=False):
    rows = audit(snapshot)
    check(not any(r['missing'] for r in rows), 'missing static bindings')
    refs = sorted({ref for row in rows for ref in row['bindings']})
    general = [r for r in rows if all(ref.split('.')[0] in {'m', 'p', 's', 'r', 't', 'w', 'identity'}
                                      for ref in r['bindings'])]
    cfg = snapshot['config']
    counts, modes = walk_catalog(snapshot, refs)
    result = {
        'snapshot': snapshot['digest'], 'reference_counts': dict(Counter(ref.split('.')[0] for ref in refs)),
        'feedback': len(rows), 'binding_count': sum(len(r['bindings']) for r in rows),
        'general_only': dict(Counter(r['state'] for r in general)),
        'direct_general_ids': [r['id'] for r in general if r['state'] == 'KEEP'],
        'general_skill_overridden_sales': [r['id'] for r in rows if any(
            ref.startswith('s.') and any(method['replaces_skill'] == ref[2:] and
                                         'sales' in method['service_modes']
                                         for method in cfg['scoped_methods'].values())
            for ref in r['bindings'])],
        'catalog_probed': counts, 'loaded_methods': modes,
        'price': inspect_offers(snapshot, refs), 'manual_load': methods(snapshot, refs),
        'minutes_after_response': schedules(cfg),
        'sample_count_by_mode': dict(Counter(e['mode'] for e in cfg['advisor_examples'])),
        'examples_checked': 0,
    }
    if examples:
        if not __debug__:
            raise RuntimeError('Run without optimization to enable assertions')
        sys.path.insert(0, str(ROOT / 'tests'))
        try:
            from test_advisor_transfer import test_every_example_survives_automatic_and_explicit_serialization
            for i in range(len(cfg['advisor_examples'])):
                test_every_example_survives_automatic_and_explicit_serialization(snapshot, i)
                result['examples_checked'] += 1
        finally:
            sys.path.pop(0)
    return result


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('--examples', action='store_true')
    parser.add_argument('--batch', choices=('a', 'b', 'c', 'd', 'e'), default='a')
    args = parser.parse_args()
    source = BATCH_ROOT / args.batch / 'candidate.json'
    current = read(source)
    results = review(current, args.examples)
    previous = {'b': 'a', 'c': 'b', 'd':'c', 'e':'d'}.get(args.batch)
    if previous:
        results['binding_delta'] = binding_delta(read(BATCH_ROOT / previous / 'candidate.json'), current)
    print(json.dumps(results, ensure_ascii=False, indent=2))
