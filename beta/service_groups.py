"""Scoped, source-bound conversation material. The advisor chooses the occasion."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from beta.config import digest
from beta.scoped_rules import permission_denied


class Passage(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    material_id: str = ''
    fact_ids: list[str] = Field(min_length=1, max_length=10)
    text: dict[Literal['zh_hans', 'zh_hant', 'en'], str] = Field(min_length=1)


class ServiceGroup(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    product_id: str = Field(min_length=1)
    scene: str = Field(min_length=1, max_length=180)
    source: str = Field(min_length=1)
    mode: str = Field(min_length=1)
    markets: list[str] = Field(min_length=1)  # '' means an unspecified market, never a wildcard
    passages: list[Passage] = Field(min_length=1, max_length=8)
    basis: str = Field(pattern='^[0-9a-f]{64}$')

    @model_validator(mode='after')
    def coherent(self):
        media = [row.material_id for row in self.passages if row.material_id]
        if not 1 <= len(media) <= 4 or len(set(media)) != len(media):
            raise ValueError('Expected one to four distinct approved photos')
        for row in self.passages:
            if (row.text.keys() != self.passages[0].text.keys()
                    or not all(0 < len(line) <= 500 for line in row.text.values())):
                raise ValueError('Incomplete service group translation')
        return self


def basis(service, group):
    """Pin public facts, qualifications, photos, scopes, scenario and ordered captions."""
    route = service.entities.get(group['product_id'], {})
    if route.get('kind') != 'route' or service.mode != group['mode']:
        raise ValueError('Unavailable service group product')
    facts = {i['id']: i for i in route['facts'] if i.get('evidence')}
    refs = {i['id']: i for i in route['material_references']}
    photos = {m.id: m.sha256 for m in service.catalog.materials}
    ids = {i for row in group['passages'] for i in row['fact_ids']}
    media = [r['material_id'] for r in group['passages'] if r.get('material_id')]
    if not ids <= facts.keys() or not set(media) <= refs.keys() & photos.keys():
        raise ValueError('Unapproved service group evidence or unlinked photos')
    return digest(dict(copy={k:v for k,v in group.items() if k!='basis'},
                       facts=[facts[i] for i in sorted(ids)],
                       photos=[(refs[i], photos[i]) for i in media]))


def validate(snapshot):
    from beta.catalog_service import CatalogService
    cfg = snapshot['config']
    choices = cfg.get('delivery_choices') or {}
    if not snapshot['trial_only'] or not choices.get('self_service') or not choices.get('guided_delivery'):
        raise ValueError('Business groups require a guided self-service trial')
    services = {}
    for key, row in cfg['service_groups'].items():
        if not key.startswith('service_') or not key.isidentifier() or len(key)>64:
            raise ValueError('Invalid service group name')
        mode, pid = row['mode'], row['product_id']
        if mode not in cfg['modes'] or set(row['markets']) - {'', *cfg['modes'][mode].get('markets', {})}:
            raise ValueError('Invalid service group market')
        if any(t not in cfg['tools'] or permission_denied(snapshot,t,[pid],mode)
               for t in ('read_catalog','present')):
            raise ValueError('Service group outside delivery scope')
        if mode not in services:
            services[mode] = CatalogService(snapshot['catalog'], mode=mode)
        if basis(services[mode], row) != row['basis']:
            raise ValueError('Service group changed. Review evidence and captions together')


def eligible(group, pid, mode, market):
    return group['product_id'] == pid and mode == group['mode'] and market in group['markets']


def menu(snapshot, pid, mode, market):
    groups = snapshot['config'].get('service_groups')
    if not groups or any(permission_denied(snapshot,t,[pid],mode) for t in ('read_catalog','present')):
        return {}
    return {key:dict(when=g['scene'], languages=list(g['passages'][0]['text']))
            for key,g in groups.items() if eligible(g,pid,mode,market)}


def advise_groups(snapshot, mode, runtime, data, focus):
    if not focus or focus.get('progress',{}).get('trigger') != 'guest_message':
        return
    products = data.get('current_product_evidence',{}).get('products',[])
    groups = {}
    for product in products:
        pid = product.get('id')
        if available := menu(snapshot, pid, mode, runtime.get('market','')):
            receipts = runtime.get('_display_receipts',{})
            if receipts.get('release_id') and receipts['release_id'] == runtime.get('active_release_id'):
                shown = receipts.get('products',{}).get(pid,{}).get('service_groups',set())
                for key in shown.intersection(available):
                    available[key]['already_displayed'] = 'Only repeat on a fresh explicit request.'
            # A short question may not warrant sending the whole sequence.
            # Expose the same reviewed source once, without treating it as sent.
            # Use a single edition for reference, not to set the reply language.
            profile = snapshot['config']['modes'][mode]
            style = profile.get('markets',{}).get(runtime.get('market',''),{})
            script = style.get('chinese_script') or profile.get('chinese_script') or 'Hant'
            for key, option in available.items():
                group = snapshot['config']['service_groups'][key]
                locale = 'zh_' + script.lower()
                if locale not in option['languages']:
                    locale = option['languages'][0]
                lines = [row['text'][locale] for row in group['passages']]
                # Long sequences stay behind the scoped tool. Never truncate a condition.
                if sum(map(len, lines)) <= 480 and len(available)==1:
                    option['reviewed_reference'] = dict(locale=locale, captions=lines)
            groups[pid] = available
    if not groups:
        return
    focus.setdefault('turn_task',{})['service_groups'] = {
        'by_product': groups,
        'scope': 'Reference captions belong only to this product. Use a relevant detail even when '
                 'the guest does not need photos. They are not a display receipt. Historical advisor '
                 'wording alone does not establish other services, charges or transport connections.',
        'action': 'For a matching request choose the tailored photo sequence via show_detail '
                  '(product_id, section, display_language, chinese_script) instead of the generic '
                  'introduction. It contains no fare or invitation. If a separate answer, quote or '
                  'useful next step is warranted set more_questions=true, check the receipt, then '
                  'continue once. Do not infer booking, party size or a request from the menu.'}


def show(service, pid, lang, key, group, market, script):
    if not eligible(group, pid, service.mode, market):
        return dict(status='not_applicable', reason='service_group_out_of_scope', displayed=False)
    languages = group['passages'][0]['text']
    locale = lang
    if lang == 'zh':
        # The caller supplies the requested or configured locale. Fall back to
        # the same Chinese default as the sales desk, never infer a new mode.
        locale = 'zh_'+(script or 'Hant').lower()
    if locale not in languages:
        return dict(status='insufficient_data', reason='service_group_language_unavailable',
                    available_locales=list(languages), displayed=False)
    try:
        verified = basis(service, group) == group['basis']
    except ValueError:
        verified = False
    if not verified:
        return dict(status='insufficient_data', reason='service_group_changed', displayed=False)
    order, material_ids, lines, facts = [], [], [], []
    for part in group['passages']:
        if mid := part['material_id']:
            order.append(dict(kind='material', material_id=mid))
            material_ids.append(mid)
        line = part['text'][locale]
        lines.append(line)
        facts.extend(part['fact_ids'])
        order.append(dict(kind='text',value=line))
    result = service.present(ids=[pid], kind='recommendation', dimensions=[], material_ids=material_ids,
                             reasons={pid:'\n\n'.join(lines)})
    if result.get('status') != 'success':
        return result
    receipt = dict(key=key, package_id=key, version=group['basis'], group_scene=group['scene'],
                   language=lang, locale=locale, material_ids=material_ids, fact_id=facts[0],
                   fact_ids=list(dict.fromkeys(facts)), item_ids=[], copy_digest=digest(order))
    card = result['cards'][0]
    card['display_items'] = order
    card['field_provenance']['reason'] = dict(origin='approved_section', verified=True, **receipt)
    result['detail'] = receipt
    return result
