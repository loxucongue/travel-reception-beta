"""Trial-only advisor guidance. Reuse the existing skill/mode and example contracts."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'seed/advisor-guided-sales-20261218.json'


def guide_sales(config):
    """Apply to the aligned trial before the release is compiled. No writes or grants."""
    raw = SOURCE.read_bytes()
    changes = json.loads(raw)
    cfg = deepcopy(config)
    cfg['delivery_choices']['guided_delivery'] = True

    def evidence(key):
        return dict(source_id=SOURCE.name, pointer=key, source_kind='operator_review',
                    sha256=sha256(raw).hexdigest())

    cfg['modes']['sales']['goal'] = changes['goal']
    market = cfg['modes']['sales']['markets']['tw']
    # Keep Taiwan's style, flight, entry and fare scope. Move the example
    # out of the permanent profile to the stage-specific example store.
    sections = market['guidance'].splitlines()
    if len(sections) < 4 or not sections[2].startswith('客人說「朋友」'):
        raise ValueError('Review Taiwan profile before replacing the old sharing sample')
    sections[2] = changes['market']
    market.update(guidance='\n'.join(sections), source=SOURCE.name + '#market')

    sales = cfg['scoped_methods']['sales_contact']
    if sales['status'] != 'candidate' or sales['service_modes'] != ['sales']:
        raise ValueError('Review changed contact method scope')
    for method, key in ((sales, 'sales_contact'), (cfg['skills']['contact'], 'contact')):
        marker = 'Record actual channel choice'
        if method['instructions'].count(marker) != 1:
            raise ValueError('Reconcile channel receipt and handoff requirements')
        method.update(instructions=changes[key] + '\n' + changes['optional_example'] + '\n'
                      + method['instructions'][method['instructions'].index(marker):],
                      summary=changes['contact_summary'])
    sales['evidence'].insert(0, evidence('sales_contact'))
    cfg['skills']['reengagement']['instructions'] = changes['reengagement']

    examples = cfg['advisor_examples']

    def general(mode, stage):
        row, = [r for r in examples if r['mode'] == mode and r['occasion'] == stage
                and r['status'] == 'candidate' and not r.get('market') and not r.get('product_ids')]
        return row

    for stage, key, edit in (('introduced', 'introduced', changes['introduced']),
                             ('quote_only', 'quote_only.sales', changes['quote_only']['sales'])):
        row = general('sales', stage)
        row.update(edit)
        row['evidence'].insert(0, evidence(key))
    # In these modes a price after a full introduction should not make the
    # relevant service example disappear. Price alone gets distinct wording.
    for mode in ('au_chinese', 'en_advisor'):
        if mode not in cfg['delivery_choices']['channels']['whatsapp']['modes']:
            raise ValueError('Review communication examples for this mode')
        with_price = deepcopy(general(mode, 'introduced'))
        with_price['occasion'] = 'quoted'
        with_price['evidence'].insert(0, evidence('sources.decision'))
        examples.append(with_price)
        examples.append(dict(mode=mode, occasion='quote_only', status='candidate',
                             evidence=[evidence('quote_only.' + mode)], **changes['quote_only'][mode]))
    return cfg
