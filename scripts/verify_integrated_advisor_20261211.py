"""Exercise the actual read tools against the integrated, current-source data.

No provider requests, database writes or release activation. This verifies data
availability and boundaries, not the quality of any generated reply.
"""
import hashlib
import json
import os
from collections import Counter
from datetime import date
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from beta.catalog_actions import read_call, schemas
from beta.catalog_release import compile_catalog_release
from scripts.advisor_mandarin_options_20261211 import PRODUCTS, FACT_ID
from scripts.advisor_tip_terms_20261211 import PRIVATE_PRODUCTS
from scripts.advisor_contact_completion_20261211 import CONTACT

OUT = ROOT / 'private/advisor-integrated-candidate-20261211'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def verify():
    manifest = read(OUT / 'manifest.json')
    for name, digest in manifest['sources_and_code'].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise ValueError('Frozen integration input changed: ' + name)
    cfg, graph = read(OUT / 'configuration.json'), read(OUT / 'catalog.json')
    previous = os.environ.get('MODEL_PROFILES')
    try:
        os.environ['MODEL_PROFILES'] = (ROOT / 'private/advisor-invitation-projection-20261211/profiles.json').read_text(encoding='utf-8')
        snapshot = compile_catalog_release(cfg, graph, trial=True)
    finally:
        if previous is None:
            os.environ.pop('MODEL_PROFILES', None)
        else:
            os.environ['MODEL_PROFILES'] = previous
    assert snapshot['digest'] == manifest['digest']
    assert cfg['skills']['contact']['instructions'] == CONTACT
    assert 'check_timing' in cfg['tools']
    assert len(schemas(cfg['tools'])) == len(cfg['tools'])
    modes = snapshot['config']['modes']
    assert modes['platform']['proactive_contact'] is False
    assert modes['sales']['proactive_contact'] is True
    routes = [e for e in graph['entities'] if e['kind'] == 'route']
    internal_facts = {f['id'] for e in graph['entities'] for f in e.get('facts', []) if f['audience'] != 'customer'}
    raw = []
    rows = []
    qualified = []
    reference_probes = []

    def call(mode, tool, args):
        result = read_call(snapshot, tool, args, mode=mode, today=date(2026, 12, 11))
        raw.append({'mode': mode, 'tool': tool, 'arguments': args, 'result': result})
        return result

    for mode in modes:
        assert call(mode, 'load_skill', {'name': 'contact'})['instructions'] == CONTACT
        for route in routes:
            rid = route['id']
            details = call(mode, 'read_catalog', {'ids': [rid], 'detail_level': 'complete'})
            assert details['status'] == 'success' and len(details['items']) == 1
            item = details['items'][0]
            assert item['id'] == rid
            assert not (internal_facts & {f['id'] for f in item['facts']})
            option = [f for f in item['facts'] if f['id'] == FACT_ID]
            assert bool(option) == (rid in PRODUCTS)
            if option:
                assert option[0]['value']['party_min'] == 4
                assert option[0]['value']['unknown'] == ['applicable fare', 'actual available dates', 'individual itinerary changes']
            tips = [t for t in item.get('financial_terms', []) if t['kind'] == 'tip']
            if rid in PRIVATE_PRODUCTS:
                assert len(tips) == 2
                assert all(t['currency'] == 'CNY' and t['amount'] == '30' and t['unit'] == 'person_day' for t in tips)
            elif rid in PRODUCTS:
                assert tips == []
            else:
                # Jiangnan has its own pre-existing tip, with unknown unit.
                # Preserve it; no English-private term may cross into it.
                assert all(t['id'] in {x['id'] for x in graph.get('financial_terms', [])
                                      if x['product_id'] == rid} for t in tips)
            quote = call(mode, 'quote', {'product_id': rid, 'departure': '2027-04-01',
                'party_size': 4, 'children': 0, 'group_type': 'private' if rid in PRIVATE_PRODUCTS else 'shared'})
            if 'tibet' in route['destination_ids']:
                assert quote['status'] == 'insufficient_data' and quote['offers'] == []
            rows.append({'mode': mode, 'product_id': rid, 'fact_count': len(item['facts']),
                         'source_option_present': bool(option), 'tip_terms': len(tips),
                         'introduction_count': len(item.get('available_introductions', [])),
                         'quote_status': quote['status'], 'quote_kind': quote.get('quote_kind'),
                         'priced_offers': len(quote.get('offers', [])),
                         'reference_offers': len(quote.get('references', []))})
        for entity in graph['entities']:
            scoped = [f for f in entity.get('facts', []) if f['key'] == 'source_service_scope']
            if not scoped:
                continue
            result = call(mode, 'read_catalog', {'ids': [entity['id']],
                          'dimensions': ['source_answer', 'reviewed_reference']})
            facts = result['items'][0]['facts']
            answers = [f for f in facts if f['key'] in ('source_answer', 'reviewed_reference')]
            assert answers
            for answer in answers:
                assert any(q['id'] == scoped[0]['id'] for q in answer.get('qualifying_facts', []))
            qualified.append({'mode': mode, 'id': entity['id'], 'answers_keep_qualifier': True})
        for price in graph.get('prices', []):
            if price['kind'] != 'reference' or price['audience'] != 'customer' or price['status'] != 'approved':
                continue
            result = call(mode, 'quote', {'product_id': price['product_id'],
                'departure': '2027-04-01', 'party_size': price['party_min'],
                'children': 0, 'group_type': price['group_type']})
            matching = [r for r in result.get('references', []) if r['offer_id'] == price['id']]
            assert result['status'] == 'success' and result['offers'] == [] and len(matching) == 1
            reference = matching[0]
            assert reference['amount'] == price['amount'] and reference['reference_only']
            assert reference['requires_confirmation'] and reference['date_applicability'] == 'not_confirmed'
            assert reference['validity_state'] == 'year_unconfirmed'
            reference_probes.append({'mode': mode, 'price_id': price['id'],
                'party_size': price['party_min'], 'group_type': price['group_type'],
                'amount': reference['amount'], 'currency': reference['currency'],
                'reference_only': reference['reference_only'],
                'validity_state': reference['validity_state'], 'status': result['status']})
    result = {
        'status': 'read_tools_passed_not_model_acceptance', 'digest': snapshot['digest'],
        'business_date': '2026-12-11', 'quote_probe_date': '2027-04-01',
        'counts': {'routes': len(routes), 'modes': len(modes), 'route_mode_pairs': len(rows),
                   'qualified_faq_mode_pairs': len(qualified),
                   'reference_price_mode_pairs': len(reference_probes), 'tool_calls': len(raw)},
        'rows': rows, 'qualified_faqs': qualified,
        'reference_price_probes': reference_probes,
        'quote_status_counts': dict(Counter(row['quote_status'] for row in rows)),
        'limits': ['No model call, dialogue-quality verdict, customer conversion or real sending.',
                   'An empty quote is correctly preserved uncertainty, not completed pricing coverage.',
                   'Mode availability is not language acceptance; the source has only one complete introduction package.',
                   'Original source and authority remain unchanged; legacy base material is not activated.'],
    }
    (OUT / 'read-tool-evidence.json').write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding='utf-8')
    (OUT / 'read-tool-review.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': result['status'], 'counts': result['counts'], 'quotes': result['quote_status_counts']}, ensure_ascii=False))
    return result


if __name__ == '__main__':
    verify()
