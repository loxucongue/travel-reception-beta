"""Read-only, offline pre-model entry audit. Run python -B -m scripts.audit_entry_effect.

Historical cases use only the first guest event. No campaign or market is inferred
from the text, later turns, history, or outcomes. Synthetic pairs hold the first
question, mode and market fixed and vary only the configured rehearsal entry.
"""
import argparse
import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from beta.advisor_context import conversation_focus, product_references
from beta.business_clock import frozen_business_time
from beta.catalog_runtime import system_text
from beta.config import digest
from beta.reception_entry import entry_fields, validate_services, with_entry

ROOT = Path(__file__).resolve().parents[1] / 'private/field-guide-20261218'
RELEASE = 'e569e2af7ef750609945a675a29cd1cf98d7bf6d592cdbcb5be11c9b5201f6e1'
CASES = '88c89472112e9929ce6445c771e4d2b683d9a33c469952a7e1d10396c2d2bbfa'
NOW = '2026-12-18T12:00:00+08:00'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def context(snapshot, text, mode, market='', entry_id=''):
    event = SimpleNamespace(id='first', payload={'role': 'user', 'content': text})
    return dict(conversation_focus=conversation_focus([event]), trip={},
                **entry_fields(snapshot, mode, market, entry_id))


def inspect_prompt(snapshot, mode, ctx):
    """Read the serialized sections sent to the model, not just lookup results."""
    hinted = with_entry(snapshot, mode, ctx)
    ids = hinted.get('entry_candidates', {}).get('ids', [])
    require(product_references(snapshot, hinted) == {p: ['entry_reference_only'] for p in ids},
            'A candidate acquired non-entry evidence')
    header, runtime = system_text(snapshot, mode, ctx).split('\nRuntime context (data,', 1)
    methods = {item['method_id'] for item in json.loads(header.splitlines()[-1])}
    body = json.loads(runtime.splitlines()[1])
    body = body.get('data', body)
    focus = json.loads(runtime.split(
        '\nCurrent conversation focus (original speech, not policy):\n', 1)[1].splitlines()[0])
    products = body.get('current_product_evidence', {}).get('products', [])
    options = focus.get('available_introductions', {}).get('options', [])
    require(not any('selected_route' in obj.get('trip', {}) for obj in (ctx, hinted, body)),
            'An entry created a selection')
    require(body.get('entry_candidates', {}).get('ids', []) == ids,
            'Serialized entry differs from lookup')
    require({p['id'] for p in products} == set(ids), 'Prompt product scope mismatch')
    scopes = [rule['scope'] for rule in snapshot['rules']
              if rule['kind'] == 'method' and rule['id'] in methods]
    return dict(product=bool(ids), facts=bool(ids) and all(p.get('facts') for p in products),
                intro=bool(ids) and set(ids) <= {o['product_id'] for o in options},
                single_product_method=bool(ids) and all(
                    any(s['product_ids'] == [pid] for s in scopes) for pid in ids),
                shared_product_method=any(len(s['product_ids']) > 1 for s in scopes),
                destination_method=any(s['destination_ids'] for s in scopes))


def historical(snapshot, cases):
    counts = Counter()
    for case in cases:
        market = case.get('simulation_market', '')
        require(not case.get('simulation_entry_id'), 'Unexpected simulated attribution')
        result = inspect_prompt(snapshot, case['mode'],
                                context(snapshot, case['turns'][0], case['mode'], market))
        counts.update(result)
        counts['simulated_market_only'] += bool(market)
        counts['no_market_setting'] += not market
    return dict(first_guest_events=len(cases), verified_origin_available=0, verified_market_available=0,
                configured_entry_supplied=0, **counts,
                note='Frozen calibration inputs only. No verified page or real market attribution in these fixtures.')


def rejected(snapshot, mode, market, key):
    try:
        entry_fields(snapshot, mode, market, key)
    except ValueError:
        return True
    return False


def controls(snapshot, entries, probes):
    counts = Counter()
    cfg = snapshot['config']
    disabled = dict(snapshot, config=dict(cfg, tools=[t for t in cfg['tools'] if t != 'read_catalog']))
    for key, e in entries.items():
        mode, market = e['mode'], e['market']
        ctx = context(snapshot, probes[mode], mode, market, key)
        other_mode = next(m for m in probes if m != mode)
        require(rejected(snapshot, mode, market, 'unknown-entry') and
                rejected(snapshot, other_mode, '', key), 'Invalid entry accepted')
        counts['unknown_or_wrong_mode_rejected_pairs'] += 1
        for wrong in {'', *snapshot['config']['modes'][mode].get('markets', {})} - {market}:
            require(rejected(snapshot, mode, wrong, key), 'Wrong market accepted')
            counts['wrong_market_rejected'] += 1
        alternative = next((v for v in entries.values() if (v['mode'], v['market']) == (mode, market)
                            and set(v['products']).isdisjoint(e['products'])), None)
        if alternative:
            selected = dict(state='known', value=alternative['products'][0])
            known = dict(ctx, trip={'selected_route': dict(selected)})
            preserved = with_entry(snapshot, mode, known)
            require('entry_candidates' not in preserved and preserved['trip']['selected_route'] == selected,
                    'An entry took precedence over a known selection')
            counts['existing_selection_preserved'] += 1
        other = next((v for v in entries.values() if (v['mode'], v['market']) == (mode, market)
                      and v['labels'] and set(v['products']).isdisjoint(e['products'])), None)
        if other:
            label = other['labels'][0]
            bare = with_entry(snapshot, mode, context(snapshot, label, mode, market))
            conflict = with_entry(snapshot, mode, context(snapshot, label, mode, market, key))
            refs = conflict.get('entry_candidates', {})
            require(refs.get('different_entry_products') and refs['ids'] == bare['entry_candidates']['ids']
                    and not conflict['trip'], 'Label conflict silently overwritten')
            counts['different_label_flagged_not_selected'] += 1
        require('entry_candidates' not in with_entry(snapshot, mode, dict(ctx, human_control=True)),
                'Entry remained active under human control')
        counts['human_control_respected'] += 1
        require('entry_candidates' not in with_entry(disabled, mode, ctx), 'Disabled product access bypassed')
        counts['disabled_catalog_respected'] += 1
        as_message = context(snapshot, key, mode, market)
        require('entry_candidates' not in with_entry(snapshot, mode, as_message), 'Guest assigned entry ID')
        counts['guest_typing_id_ignored'] += 1
        ctx['conversation_focus']['progress']['first_group'] = False
        require('entry_candidates' not in with_entry(snapshot, mode, ctx), 'Stale entry reused')
        counts['later_unrelated_message_ignored'] += 1
    return dict(counts)


def synthetic(snapshot, sample):
    entries = snapshot['config']['entry_points']
    probes = {'sales': '請問可以了解一下嗎？', 'au_chinese': '可以介绍一下吗？',
              'en_advisor': 'Could you tell me more?', 'platform': 'Could you tell me more?'}
    baseline, observed, by_scope = {}, Counter(), Counter()
    for key, e in entries.items():
        mode, market = scope = (e['mode'], e['market'])
        if scope not in baseline:
            baseline[scope] = inspect_prompt(snapshot, mode, context(snapshot, probes[mode], mode, market))
            require(not baseline[scope]['product'], 'Probe inadvertently matches a label')
        ctx = context(snapshot, probes[mode], mode, market, key)
        hint = with_entry(snapshot, mode, ctx)
        require(hint.get('entry_candidates', {}).get('ids') == e['products'] and not hint['trip'],
                'Missing entry or inferred selection')
        if not sample or not by_scope[scope]:
            observed.update(inspect_prompt(snapshot, mode, ctx))
            by_scope[scope] += 1
    return dict(configured_entries_checked=len(entries), unique_no_entry_controls=len(baseline),
                matched_prompt_pairs=sum(by_scope.values()),
                without_entry_products=sum(n * baseline[scope]['product'] for scope, n in by_scope.items()),
                with_entry=dict(observed), by_mode_market={f'{m}/{k or "unset"}': n for (m, k), n in by_scope.items()},
                controls=controls(snapshot, entries, probes),
                note='Synthetic configured entries only. Baseline reused per scope. No live attribution or model calls.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sample', action='store_true', help='Inspect one synthetic prompt per mode/market')
    args = parser.parse_args()
    snapshot = json.loads((ROOT / RELEASE[:12] / 'candidate.json').read_text(encoding='utf8'))
    cases = json.loads((ROOT / 'cases.json').read_text(encoding='utf8'))
    require(snapshot['trial_only'] and snapshot['digest'] == RELEASE ==
            digest({k: v for k, v in snapshot.items() if k != 'digest'}), 'Unrecognized snapshot')
    require(digest(cases) == CASES and len(cases) == 15 and
            all(not c['held_out'] and c['privacy_review'] == 'reviewed' for c in cases),
            'Only the frozen 15 reviewed development cases are allowed')
    validate_services(snapshot)
    with frozen_business_time(NOW):
        report = dict(snapshot=RELEASE, cases=CASES, as_of=NOW,
                      historical=historical(snapshot, cases), synthetic=synthetic(snapshot, args.sample))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
