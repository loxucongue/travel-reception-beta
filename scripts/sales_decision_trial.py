"""Build isolated, additive sales trials. No delivery, publication or model calls."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from unittest.mock import patch

from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.config import digest
from scripts.field_candidate import ROOT, TRIAL, read

CONTROL = 'a0d320db8226bc05c128e71a6a90af86a22cc797a3cfe53df254d7e4e4903fb6'
SOURCE = ROOT / 'seed' / 'sales-decisions-20261219.json'
ADVISOR_SOURCE = ROOT / 'seed' / 'advisor-decisions-20261220.json'
STAGES = ('one', 'two', 'three')


def method_text():
    return '\n'.join(x['method'] for x in read(SOURCE)['rules'])


def apply_sales_method(cfg):
    source = read(SOURCE)
    method = cfg['scoped_methods'][source['method']]
    body, separator, tail = method['instructions'].partition('\nRecord actual channel choice')
    original = read(ROOT / 'seed/decision-support-20261219.json')['contact']
    if (body != original or not separator or method['service_modes'] != ['sales']
            or method['replaces_skill'] != 'contact' or method['status'] != 'candidate'):
        raise ValueError('Reconcile the source method before building a candidate')
    method['instructions'] = method_text() + separator + tail
    method['at_contact_decision'] = True
    method['evidence'].append(dict(source_id=SOURCE.name, source_kind='operator_review',
                                   pointer='/rules', sha256=sha256(SOURCE.read_bytes()).hexdigest()))


def compile_trial(control, cfg):
    profiles = {cfg['provider']:control['model_spec']}
    with patch.dict(os.environ, MODEL_PROFILES=json.dumps(profiles), PAID_MODELS_ENABLED='false'):
        return compile_catalog_release(cfg, deepcopy(control['catalog']), trial=True)


def build(stage, control=None):
    if stage not in STAGES:
        raise ValueError('Unknown experiment')
    if control is None:
        control = read(TRIAL / CONTROL[:12] / 'candidate.json')
    if (not control['trial_only'] or control['digest'] != CONTROL or
            digest({k:v for k,v in control.items() if k!='digest'}) != CONTROL or
            control['model_spec']['model'] != 'deepseek-flash'):
        raise ValueError('Use only the frozen, reviewed trial')
    cfg = deepcopy(control['config'])
    apply_sales_method(cfg)
    if stage in ('two', 'three'):
        cfg['delivery_choices']['single_delivery'] = True
    candidate = compile_trial(control, cfg)
    if stage == 'three':
        from scripts.service_groups import with_service_groups
        candidate = with_service_groups(candidate)
    if (not candidate['trial_only'] or any(candidate[k] != control[k] for k in
                                            ('model_spec', 'catalog', 'rules'))):
        raise ValueError('Unexpected release, fact, model or policy change')
    release_tool_contracts(candidate)
    return candidate


def build_advisor_trial(control=None):
    """Keep the original three stages intact and freeze a new offline candidate."""
    from scripts.group_delivery import apply_group_delivery
    base = build('three', control)
    cfg = deepcopy(base['config'])
    source = read(ADVISOR_SOURCE)
    method = cfg['scoped_methods'][source['method']]
    body, separator, tail = method['instructions'].partition('\nRecord actual channel choice')
    if body != method_text() or not separator or not method.get('at_contact_decision'):
        raise ValueError('Review the current sales method before replacing it')
    method['instructions'] = '\n'.join(source['rules']) + separator + tail
    method['evidence'].append(dict(source_id=ADVISOR_SOURCE.name, source_kind='operator_review',
                                   pointer='/rules', sha256=sha256(ADVISOR_SOURCE.read_bytes()).hexdigest()))
    desk = cfg['delivery_choices']
    desk['advisor_decision'] = True
    desk['closings'] = source['closings']
    if 'share_for_discussion' in desk['short_replies']:
        raise ValueError('Review the existing discussion offer before replacing it')
    desk['short_replies']['share_for_discussion'] = dict(text=source['share_for_discussion'], topic='')
    apply_group_delivery(cfg, base['catalog'])
    candidate = compile_trial(base, cfg)
    if not candidate['trial_only'] or any(candidate[k] != base[k] for k in
            ('model_spec', 'catalog', 'rules', 'tool_contracts')):
        raise ValueError('Unexpected trial, model, fact, policy or stored contract change')
    release_tool_contracts(candidate)
    return candidate
