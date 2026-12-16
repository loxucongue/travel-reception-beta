"""Compile customer-led consultation methods into a new rehearsal configuration."""
import json
from pathlib import Path

from scripts.tibet_advisor_20261216 import proof

SOURCE = Path(__file__).resolve().parents[1] / 'seed' / 'advisor-consult-20261216.json'


def apply(config):
    """Update a detached draft in place. Never edit its source release."""
    patch = json.loads(SOURCE.read_text('utf8'))
    scoped = config['scoped_methods']
    skills = config['skills']
    config['modes']['sales']['response_style'] = patch['sales_style']

    # Timers get reengagement, guest replies get the consulting methods.
    # On-demand skills and permission checks remain available for both.
    for key in ('consultation', 'contact'):
        skills[key]['auto_events'] = ['guest_message', 'advisor_supplement']
    skills['reengagement']['instructions'] = patch['follow']

    for key in ('sales_consultation', 'sales_contact', 'platform_contact'):
        method = scoped[key]
        source = key
        if key == 'sales_contact':
            source = 'sales_contact_opening'
            marker = 'For a message with a voluntary invitation'
            old = method['instructions']
            if old.count(marker) != 1:
                raise ValueError('Check the invitation and handoff contract')
            method['instructions'] = patch[source] + '\n' + old[old.index(marker):]
        else:
            method['instructions'] = patch[source]
        method['evidence'] = [proof(SOURCE, source)] + [
            e for e in method['evidence'] if e['source_id'] != SOURCE.name]

    for occasion in ('introduced', 'quoted', 'pending'):
        example, = [e for e in config['advisor_examples'] if e['mode']=='sales'
                    and e['occasion']==occasion and not e.get('market') and not e.get('product_ids')]
        key = occasion + '_service'
        example['service_line'] = patch[key]
        refs = [key]
        for field in ('help','contrast'):
            name = f'{occasion}_{field}'
            if name in patch:
                example[field] = patch[name]
                refs.append(name)
        example['evidence'] = [proof(SOURCE, k) for k in refs] + [
            e for e in example['evidence'] if e['source_id'] != SOURCE.name]
    return config
