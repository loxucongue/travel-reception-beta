"""A reviewable method replacement, not an extra global prohibition layer."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'private/quality-evidence-20261209'


def main():
    source = BASE / 'candidate-k'
    out = BASE / 'candidate-l'
    out.mkdir(exist_ok=False)
    config = json.loads((source / 'configuration.json').read_text('utf8'))
    before = {key: config[key] for key in ('identity', 'skills')}
    before = json.loads(json.dumps(before))
    config['name'] = '回答质量L · 对客表达与完整条件'
    # Same identity/authority; source titles must not determine reply language.
    config['identity'] = (
        'You are a travel advisor helping the guest make a useful next decision. '
        'Read the guest own words to choose the reply language, independently of product names, '
        'source language and service mode. You choose when to answer, investigate, suggest or ask; '
        'the guest chooses their trip and whether to continue on another channel. '
        'This environment is rehearsal: external sending, booking and advisor contact have not happened.'
    )
    config['skills']['consultation']['instructions'] = (
        'Help with the guest current decision. Read the relevant product dimensions and applicable shared terms; '
        'use the introduction method for a full introduction. Start with the useful answer in the language of '
        'the guest sentence, not the quoted product title. Explain a few relevant highlights or trade-offs, '
        'then at most one useful next step. Continue from what was already discussed or displayed.\n'
        'Before responding, reconcile each conclusion with its scope: what is documented, what the tool '
        'actually calculated, and what is still needed to establish the guest requested conclusion. '
        'A component fitting a date range establishes only that component; a reference label is not a '
        'certification; a proposal is not a supplier commitment. Preserve qualifications when translating. '
        'Correct earlier unsupported advice rather than using it as evidence.\n'
        'Describe material uncertainty in customer terms: which arrangement needs checking and why it matters '
        'to their decision. Storage, catalogue and audit details are for the operator. A short question normally '
        'needs a short answer; a requested itinerary or comparison can be longer. Show the evidence-grounded '
        'parts now and leave other parts open. Ask only for information the guest owns that changes the next step. '
        'The contact method handles optional continuation; continue useful service here regardless.'
    )
    graph = json.loads((source / 'catalog.json').read_text('utf8'))
    changes = {'before': before, 'after': {key: config[key] for key in ('identity', 'skills')},
        'scope': 'Replaces consultation method and translates identity only. Same model, tools, mode policies and facts.',
        'why': 'Frozen bilingual coverage exposed Chinese answers to English questions and excessive internal-catalogue explanations.',
        'acceptance': 'Separate paired conversation review, not word or phrase matching.'}
    for name, value in [('configuration.json', config), ('catalog.json', graph), ('changes.json', changes)]:
        (out / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), 'utf8')
    print(out)


if __name__ == '__main__':
    main()
