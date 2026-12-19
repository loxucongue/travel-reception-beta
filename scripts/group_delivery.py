"""Add verified group explanations to the candidate, before compiling a release.

Review scope is explicit. The runtime never extracts numbers from guest terms
or transfers one supplier's group rules to a similarly named itinerary.
"""
from beta.advisor_delivery import valid_for_product
from beta.catalog_service import CatalogService
from beta.config import digest


# Each approval covers the entire source fact including evidence and links to
# qualifications. The normal public_digest check also covers qualified values.
REVIEWED = {
    'au-cn-a10': '31993dc7dbf9b6b999b509fb5c3b353320f88b473113b2059e9985e05b0a8f15',
    'au-cn-b8': 'b11620ef8a999e249e3f8c5c734f5997ab8c4430cab551fc24346cad2a66bb10',
    'au-cn-l8': '282ff94bdb9ea9e32530f5f20941957fd8058f20a8be42e6d41fcf15bcf0a666',
    'au-cn-p11': 'ac265906c2a35e514029afce36e8a2cf7b5c3f5444f8dc8a076239419fba31ae',
    'au-cn-p9': '01788832c71d80403408d1dbb1d7228093794ae85ee8b5e107d3235a0bb524ac',
    'au-cn-w8': '86b1cf756af5232950668b5dc5a5d1b0b7918aaa2b16fce0e0cff41e2fb2a801',
}
OLD_OPTIONS = '201ea34c227cc279a290365c4ccf7236ad17889e6e8a87e830d678ac36f0eceb'
# This route had no group_options approval. Its six-together exception needs
# its own review for each distinct public product view.
A10_VIEWS = (
    (['au_chinese'], '41e30509d366bea594c0c187d375b1edcb647be36ee163d718ac6be1d1d00ad0'),
    (['en_advisor', 'platform', 'sales'], 'fe83c78c87b1f85b18e79e59a60efdd50c4e310ae3e1db0c643a08ed9db01e32'),
)

FORMATION = {
    'zh_hant': '中文拼團 1 位也能報名，滿 2 位才達到成團人數，最多 6 位。您想去的那一團有沒有成團、還有沒有位子，要看實際日期再確認喔。',
    'zh_hans': '中文拼团 1 位也能报名，满 2 位才达到成团人数，最多 6 位。具体哪天能成团、还有没有空位，需要按日期再确认。',
    'en': 'You can sign up on your own for this Mandarin-guided group. The minimum is 2 guests and the limit is 6. We still need to check whether your departure is confirmed and has space.',
}
SIX_TOGETHER = {
    'zh_hant': '如果是 6 位一起報名，這條線按獨立團另外核價。',
    'zh_hans': '如果是 6 位一起报名，这条线按独立团另外核价。',
    'en': ' If all 6 of you are booking together, this route requires a separate private tour quote.',
}
PRIVATE = {
    'zh_hant': '4 位起可以問包團、自己選日期，實際安排和包團費用要另外確認喔。',
    'zh_hans': '4 位起可以咨询包团、自选日期，具体安排和包团费用要另外确认。',
    'en': 'From 4 guests you can ask about a private tour on your preferred date. Arrangements and the private fare need a separate check.',
}


def apply_group_delivery(config, catalog):
    delivery = config['delivery_choices']
    if not (delivery.get('single_delivery') and delivery.get('self_service')):
        raise ValueError('Group explanations belong to the single-delivery trial')
    answers = delivery['answers']
    entities = {e['id']: e for e in catalog['entities']}
    modes, additions = {}, {}
    for pid, fingerprint in REVIEWED.items():
        route = entities.get(pid, {})
        terms = [f for f in route.get('facts', []) if f['key'] == 'group_terms']
        if (route.get('supplier_id') != 'china2go' or len(terms) != 1
                or digest(terms[0]) != fingerprint):
            raise ValueError(f'Review changed group terms and sources for {pid}')
        fact_id = terms[0]['id']
        for index in (0, 1):
            suffix = f"{pid.replace('-', '_')}_{index}"
            if pid == 'au-cn-a10':
                scopes, version = A10_VIEWS[index]
            else:
                key = 'group_options_' + suffix
                option = answers.get(key, {})
                if (option.get('product_id') != pid or option.get('fact_ids') != [fact_id]
                        or option.get('dimensions') != ['group_terms'] or not option.get('modes')
                        or (option.get('text') != PRIVATE and digest(option.get('text')) != OLD_OPTIONS)):
                    raise ValueError(f'Review private enquiry conditions for {pid}')
                scopes, version = option['modes'], option['public_digest']
                # Preserve the approved uses (including helpful outreach) of
                # the existing option, without pitching capacity on its own.
                additions[key] = {**option, 'text': dict(PRIVATE)}
            binding = dict(product_id=pid, modes=list(scopes), public_digest=version,
                           fact_ids=[fact_id], fields_only=True)
            for mode in scopes:
                if mode not in modes:
                    modes[mode] = CatalogService(catalog, mode=mode).entities
                if not valid_for_product(binding, modes[mode].get(pid)):
                    raise ValueError(f'Review the current group scope for {pid} in {mode}')
            text = dict(FORMATION)
            if pid == 'au-cn-a10':
                text = {language: line + SIX_TOGETHER[language] for language, line in text.items()}
            formation = {**binding, 'dimensions': ['group_terms', 'joining_minimum', 'formation_threshold',
                                                   'capacity', 'departure_unconfirmed'], 'text': text}
            key = 'group_formation_' + suffix
            if key in answers and answers[key] != formation:
                raise ValueError(f'Existing reviewed group answer differs for {pid}')
            additions[key] = formation
    answers.update(additions)
    return config
