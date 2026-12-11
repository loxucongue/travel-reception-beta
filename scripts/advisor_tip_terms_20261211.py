"""Store the supplied private-tour tips as product financial terms, not a general FAQ answer."""
from copy import deepcopy

PRIVATE_PRODUCTS = {'en-t5','en-t6','en-a8','en-b8','en-c9','en-d9','en-e10','en-f11','en-g13',
                    'en-p11','en-p9','en-w8'}
FAQ_ID = '3-s15-q22'
SOURCE_QUOTE = '英文線全部是包團（private tour），2 位就能出發'
TIP_QUOTE = 'Tips aren’t included and are up to you. As a guide, most guests give around ¥30 per person per day to the guide and ¥30 to the driver.'


def structure_tip_terms(graph, sections):
    parent = next(s for s in sections if s['id'] == '3-s1')
    answer = next(s for s in sections if s['id'] == '3-s15')
    if SOURCE_QUOTE not in parent['text'] or TIP_QUOTE not in answer['text']:
        raise ValueError('Tip source changed; review original business HTML')
    result = deepcopy(graph)
    entries = {e['id']: e for e in result['entities']}
    if not PRIVATE_PRODUCTS <= entries.keys() or any(entries[id]['kind'] != 'route' or
            entries[id]['supplier_id'] != 'china2go' or 'tibet' not in entries[id]['destination_ids']
            for id in PRIVATE_PRODUCTS):
        raise ValueError('Private Tibet product mapping changed')
    faq = entries[FAQ_ID]
    reviewed = next(f for f in faq['facts'] if f['key'] == 'reviewed_reference')
    if not isinstance(reviewed['value'], str):
        raise ValueError('Already transformed or changed answer; preserve previous evidence')
    ev = deepcopy(reviewed['evidence'][0])
    if ev['source_id'] != '英文澳洲2.0.html' or not ev.get('sha256'):
        raise ValueError('Missing source fingerprint')
    ev.update(pointer=FAQ_ID, quote=TIP_QUOTE)
    parent_ev = {**deepcopy(ev), 'pointer':'3-s1', 'quote':SOURCE_QUOTE}
    previous_ids = {t['id'] for t in graph.get('financial_terms', [])}
    added = []
    for product_id in sorted(PRIVATE_PRODUCTS):
        for role in ('guide', 'driver'):
            id = product_id+'-tip-'+role
            if id in previous_ids:
                raise ValueError('Existing tip term needs explicit conflict review')
            term = {'id':id, 'product_id':product_id, 'kind':'tip', 'amount':'30',
                    'currency':'CNY', 'unit':'person_day',
                    'description':f'英文／双语导游私人团：{role}小费建议参考，不包含在团费中，由客人自行决定。',
                    'conditions':['Only this documented private-tour service; not Chinese shared-tour policy.',
                                  'Suggested, not compulsory; no booking or payment has been made.'],
                    'evidence':[ev,parent_ev], 'status':'approved', 'audience':'customer'}
            result.setdefault('financial_terms', []).append(term)
            added.append(id)
    old = deepcopy(reviewed)
    reviewed['value'] = {
        'source_service': '英文／双语导游的西藏私人团',
        'answer_location': '各适用产品的financial_terms维度，分别记录导游与司机的小费性质、金额和计价单位。',
        'documented_product_ids': sorted(PRIVATE_PRODUCTS),
        'other_product_status': '本条来源没有确认中文拼团的小费金额、是否包含或是否自愿；这些是未知，不是免费、必收或不收。',
        'read': {'tool':'read_catalog', 'dimensions':['financial_terms']},
    }
    # Raw source answer and old input graphs stay preserved; only the reviewed
    # customer projection is relocated, and is no longer an unbound money claim.
    faq['summary'] = '英文／双语导游西藏私人团的小费资料索引；按具体产品读取financial_terms。中文拼团的小费条件未由此来源确认。'
    return result, {'previous_reviewed_fact':old, 'current_reviewed_fact':deepcopy(reviewed),
                    'added_terms':added, 'mapped_private_products':sorted(PRIVATE_PRODUCTS),
                    'review':'Development data restructuring from supplied Dec6 HTML, not production approval; no fare or Chinese shared-tour policy was added.'}
