"""Frozen display resources. Translations never grant access to products or tools."""
from functools import cache
from string import Formatter
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model, field_validator

from beta.config import digest


Language = Annotated[str, Field(pattern=r'^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$', max_length=35)]
BUILTIN = ('zh', 'en')


class Audience(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: str
    market: str = ''
    products: list[str] = Field(default_factory=list)


class Translation(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=640)
    # An approved source answer may have changed even if its symbolic ID did not.
    source_digest: str = Field(pattern='^[0-9a-f]{64}$')


class LanguagePack(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    source: str = Field(min_length=1, max_length=300)
    status: Literal['candidate', 'approved'] = 'candidate'
    # An empty scope inherits existing permissions, never a grant. Market IDs
    # are relative to a service mode. An empty market is the general entry.
    scope: list[Audience] = Field(default_factory=list)
    messages: dict[str, str] = Field(default_factory=dict)
    # Exact source labels for locations and supplier guide language. Reusing the
    # source spelling is an explicit editorial decision, never an implicit fallback.
    terms: dict[str, Annotated[str, Field(min_length=1, max_length=160)]] = Field(default_factory=dict)
    answers: dict[str, Translation] = Field(default_factory=dict)

    @field_validator('messages')
    @classmethod
    def check_templates(cls, messages):
        from beta.locale_rendering import SLOTS
        for key, template in messages.items():
            fields = []
            for _, name, spec, conversion in Formatter().parse(template):
                if name is not None:
                    if not name.isidentifier() or spec or conversion:
                        raise ValueError('Use plain named slots only')
                    fields.append(name)
            if (not template or len(template) > 1000 or key not in SLOTS
                    or sorted(fields) != sorted(SLOTS[key].split())):
                raise ValueError(f'Check localized template and slots for {key}')
        return messages


def check_locales(snapshot):
    config = snapshot['config']
    packs = config.get('locale_resources', {})
    known = set(packs or BUILTIN)
    if len({key.casefold() for key in known}) != len(known):
        raise ValueError('Duplicate locale tags')
    catalog = snapshot['catalog']
    routes = {e['id'] for e in catalog['entities'] if e['kind']=='route' and e['status']=='approved'}
    for key, pack in packs.items():
        if not snapshot['trial_only'] and pack['status'] != 'approved':
            raise ValueError(f'Unreviewed locale {key}')
        if key in BUILTIN and (pack['messages'] or pack['answers']):
            raise ValueError('Built-in editions already use the existing reviewed wording')
        for scope in pack['scope']:
            mode = config['modes'].get(scope['mode'])
            if (not mode or scope['market'] and scope['market'] not in mode.get('markets', {})
                    or set(scope['products']) - routes):
                raise ValueError('Unknown locale audience')
        for answer, translation in pack['answers'].items():
            original = config.get('delivery_choices', {}).get('answers', {}).get(answer)
            if not original or translation['source_digest'] != digest(original):
                raise ValueError(f'Changed source for {key} answer {answer}')
            if original.get('promise_here') and len(translation['text'])>240:
                raise ValueError('A translated promise must fit in one commitment excerpt')
    for item in config.get('direct_text_approvals', []):
        if item['language'] not in known:
            raise ValueError('Unknown direct answer language')
    for product in catalog['entities']:
        for fact in product['facts']:
            if fact['key'] == 'introduction_copy':
                value = fact['value']
                if (set(value)-{'by_mode'}-known or
                        any(set(words)-known for words in value.get('by_mode', {}).values())):
                    raise ValueError('Undeclared introduction language')
    for package in catalog['introductions']:
        if any(set(item.get('material_by_language', {}))-known for item in package['items']):
            raise ValueError('Undeclared image language')


def available(config, language, mode, market='', products=()):
    packs = config.get('locale_resources')
    if not packs:
        return language in BUILTIN
    pack = packs.get(language)
    if not pack:
        return False
    scopes = pack['scope']
    return not scopes or any(row['mode']==mode and row['market']==market and
                             (not row['products'] or set(products)<=set(row['products']))
                             for row in scopes)


@cache
def localized_present(base):
    # The release, rather than a process-global enum, declares actual languages.
    # Keep validation of all non-language fields, including guided delivery.
    return create_model('Localized' + base.__name__, __base__=base, display_language=(str, ''))


def language_gap(language, resource):
    return {'status':'insufficient_data', 'reason':'locale_resource_unavailable',
            'display_language':language, 'missing':[resource],
            'correction':'Nothing displayed. Keep the same product, service and guest language. '
                         'Use the guest’s language to explain the gap or offer available help. '
                         'Do not substitute another language or product without a guest choice.'}


class MissingTranslation(ValueError):
    """A missing localized field must be reported before writing any receipt."""

    def __init__(self, key):
        super().__init__(key)
        self.key = key


def answer_text(config, locale, key, line):
    if locale in line['text']:
        return line['text'][locale]
    entry = config['locale_resources'][locale]['answers'].get(key)
    if not entry or entry['source_digest'] != digest(line):
        raise MissingTranslation('answer.'+key)
    return entry['text']


def language_contracts(contracts, config):
    for spec in contracts:
        if spec['function']['name']=='present':
            field = spec['function']['parameters']['properties']['display_language']
            field.pop('default', None)
            field['enum'] = sorted(config['locale_resources'])
            field['description'] = ('Specify the guest’s language for a rendered reply, introduction, '
                'quote, receipt or invitation. If unavailable keep speaking their language, '
                'explain the missing edition and do not silently swap the product or service.')
    return contracts
