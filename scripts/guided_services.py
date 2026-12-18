"""Additional reviewed service wording for the isolated guided trial.

The age matrix is already explicitly shared by these products. Bind to the
public catalogue and reuse its release checks. Never infer a traveller's
age, health, documents, acceptance or booking choice from this wording.
"""
from beta.advisor_delivery import public_basis, valid_for_product
from beta.catalog_service import CatalogService
from beta.config import digest


ROUTES = ('au-cn-a10', 'au-cn-b8', 'au-cn-l8', 'au-cn-p9', 'au-cn-p11', 'au-cn-w8')
AGE_FACT = 'tibet-service-f2'
AGE_REVIEW = '177dcbb987e9268aab206447a13853e2ee06d6b6af7661b8ff65f51eed2fbeef'
GROUP_REVIEW = '481b6f9b85857d76c027dc02cfae04019bb2da04f4504323b6497b96e5874633'


def apply_services(config, catalog):
    """Extend reviewed product choices in place. Return the same configuration."""
    delivery = config['delivery_choices']
    if not delivery.get('combined_answers'):
        raise ValueError('Guided wording requires combined answers')
    people = next(e for e in catalog['entities'] if e['id']=='tibet-service')
    age = next(f for f in people['facts'] if f['id']==AGE_FACT)
    if digest(age)!=AGE_REVIEW or people['status']!='approved':
        raise ValueError('Recheck the age, document and source conditions before offering these answers')
    modes = {}
    answers = delivery['answers']
    additions = {}
    for pid in ROUTES:
        slug = pid.replace('-', '_')
        # Modes and the public basis can differ even for the same product.
        for index in (0, 1):
            basis = answers[f'{slug}_meals_{index}']
            for mode in basis['modes']:
                if mode not in modes:
                    modes[mode] = CatalogService(catalog, mode=mode).entities
                product = modes[mode][pid]
                facts = {fact['id']:fact for fact in product['facts']}
                if (not valid_for_product(basis, product) or product['supplier_id']!=people['supplier_id']
                        or not set(product['destination_ids']).intersection(people['destination_ids'])
                        or not any(origin['source_entity_id']==people['id'] and origin['fact_id']==AGE_FACT
                                   for origin in product.get('shared_fact_origins', []))
                        or AGE_FACT not in facts or facts[AGE_FACT]['value']!=age['value']):
                    raise ValueError(f'Recheck the approved shared service for {pid} in {mode}')
                if pid!='au-cn-a10' and digest(facts[f'{pid}-clean-group_terms']['value'])!=GROUP_REVIEW:
                    raise ValueError(f'Recheck group terms for {pid} in {mode}')

            def add(key, ids, dimensions, traditional, simplified, english, **actions):
                additions[f'{key}_{slug}_{index}'] = {
                    'product_id':pid, 'modes':list(basis['modes']), 'public_digest':public_basis(product),
                    'dimensions':dimensions, 'fact_ids':list(ids),
                    'text':dict(zh_hant=traditional, zh_hans=simplified, en=english), **actions}

            add('age_documents', [AGE_FACT], ['age', 'travel_document_type'],
                '這團 65 到 74 歲要先告知年齡和健康狀況。持台胞證要附健康證明，持外國護照或港澳回鄉證則沒有這項要求。',
                '这团 65 到 74 岁要先告知年龄和健康状况。持台胞证要附健康证明，持外国护照或港澳回乡证则没有这项要求。',
                'For this tour, please tell us in advance about age and health at ages 65–74. A health certificate is required with a Taiwan Compatriot Permit, but not with a foreign passport or a Hong Kong or Macao Home Return Permit.')
            add('age_review', [AGE_FACT], ['age', 'eligibility'],
                '75 歲這個年齡的資料說法不一。年滿 75 歲能否參加，需要按這一期的安排另外確認。',
                '75 岁这个年龄的资料说法不一。年满 75 岁能否参加，需要按这一期的安排另外确认。',
                'Our information differs at age 75. For travellers aged 75 and over, acceptance needs checking for that departure.')
            add('ask_document', [AGE_FACT], ['age', 'travel_document_type'],
                '方便說一下會用哪種證件嗎？只需要種類，不用提供號碼。',
                '方便说一下会用哪种证件吗？只需要种类，不用提供号码。',
                'Which travel document would you use? Just the type, no document number, please.',
                ask_for='travel_document_type')
            add('verify_meals', basis['fact_ids'], ['meal_arrangement', 'booking'],
                '我會另行確認午晚餐怎麼安排、需不需要自己訂位，再在這裡回覆您。',
                '我会另行确认午晚餐怎么安排、需不需要自己订位，再在这里回复您。',
                'I’ll check how lunch and dinner are arranged and whether you need to book a table, then reply here.',
                promise_here=True)
            add('verify_room', [f'{pid}-f4'], ['room_type', 'lodging'],
                '我會再確認實際房型，確認後在這裡回覆您。',
                '我会再确认实际房型，确认后在这里回复您。',
                'I’ll check the room type and get back to you here.', promise_here=True)
            if pid!='au-cn-a10':  # This product has a different six-person private-group rule.
                add('group_options', [f'{pid}-clean-group_terms'], ['group_terms'],
                    '這條線的拼團最多 6 位。4 位起也可以問自己一團、自己選日期，實際安排和包團費用要分開確認。',
                    '这条线的拼团最多 6 位。4 位起也可以问自己一团、自己选日期，实际安排和包团费用要分开确认。',
                    'Shared groups have up to six guests. From four guests you can also ask about a private departure on a date you choose. Arrangements and the private fare need a separate check.')

    for key,line in additions.items():
        if key in answers and answers[key]!=line:
            raise ValueError(f'Conflicting guided service answer {key}')
    answers.update(additions)
    delivery['guided_delivery'] = True
    return config
