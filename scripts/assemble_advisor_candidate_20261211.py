"""Reproducible offline integration; never reserves budget or activates a release."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from beta.catalog_release import compile_catalog_release
from scripts.advisor_contact_completion_20261211 import contact_completion
from scripts.advisor_mandarin_options_20261211 import restore_mandarin_options
from scripts.advisor_tip_terms_20261211 import structure_tip_terms

SOURCE = ROOT / 'private/advisor-invitation-projection-20261211'
OUT = ROOT / 'private/advisor-integrated-candidate-20261211'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def assemble(configuration, catalogue, sections):
    """Keep the date-tool config, apply independently reviewed methods/data."""
    original_configuration = deepcopy(configuration)
    original_catalogue = deepcopy(catalogue)
    cfg = contact_completion(configuration)
    graph, mandarin_review = restore_mandarin_options(catalogue, sections)
    graph, tip_review = structure_tip_terms(graph, sections)
    # Integration must not bring back old fares or silently activate packages.
    for key in ('prices', 'introductions', 'materials'):
        if graph.get(key) != catalogue.get(key):
            raise ValueError('Unexpected integration change: ' + key)
    if cfg['tools'] != configuration['tools'] or cfg['policy'] != configuration['policy']:
        raise ValueError('Integration cannot change permissions or budgets')
    if configuration != original_configuration or catalogue != original_catalogue:
        raise ValueError('Input baseline was mutated')
    return cfg, graph, {'mandarin': mandarin_review, 'tips': tip_review}


def generate():
    paths = [SOURCE / 'configuration.json', SOURCE / 'catalog.json', SOURCE / 'profiles.json',
             ROOT / 'private/business-html-20261206/3-sections.json']
    cfg, graph, review = assemble(read(paths[0]), read(paths[1]), read(paths[3]))
    profiles = read(paths[2])
    if profiles[cfg['provider']]['model'] != 'deepseek-flash':
        raise ValueError('Flash-only candidate')
    previous = os.environ.get('MODEL_PROFILES')
    try:
        os.environ['MODEL_PROFILES'] = json.dumps(profiles)
        compiled = compile_catalog_release(cfg, graph, trial=True)
    finally:
        if previous is None:
            os.environ.pop('MODEL_PROFILES', None)
        else:
            os.environ['MODEL_PROFILES'] = previous
    code = [*sorted((ROOT / 'beta').glob('*.py')), Path(__file__),
            *[ROOT / 'scripts' / name for name in ('advisor_contact_completion_20261211.py',
              'advisor_mandarin_options_20261211.py', 'advisor_tip_terms_20261211.py')]]
    manifest = {
        'status': 'compiled_offline_not_accepted_not_active', 'digest': compiled['digest'],
        'model_spec': compiled['model_spec'],
        'sources_and_code': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths + code},
        'included': ['Existing date-memory/tool and receipt projection runtime',
                     'Contact completion method', 'Dec6 HTML Mandarin private option',
                     'Dec6 HTML private-product tip terms'],
        'excluded': ['Rejected operand-context runtime change', 'Legacy base catalogue restoration',
                     'Unproven method simplification', 'Real sending and deployment'],
        'scope': 'All integrations are explicit. Previous component tests are not combined quality acceptance. No budget reservation, model request, active release or database write.',
        'counts': {'entities': len(graph['entities']), 'financial_terms': len(graph.get('financial_terms', [])),
                   'prices': len(graph.get('prices', [])), 'introductions': len(graph.get('introductions', [])),
                   'materials': len(graph.get('materials', []))},
    }
    payloads = {'configuration.json': cfg, 'catalog.json': graph, 'source-review.json': review,
                'manifest.json': manifest}
    if OUT.exists():
        if all(read(OUT / name) == data for name, data in payloads.items()):
            print('Already assembled; identical immutable candidate: ' + manifest['digest'])
            return
        raise ValueError('Existing candidate differs; retain it and choose a new output directory')
    OUT.mkdir(parents=True)
    for name, data in payloads.items():
        (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'digest': manifest['digest'], 'status': manifest['status'], 'counts': manifest['counts']}, ensure_ascii=False))


if __name__ == '__main__':
    generate()
