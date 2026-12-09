"""Replace consultation/contact methods after a full-dialogue failure review."""
import json
from copy import deepcopy
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'private/quality-evidence-20261209'


def main():
    src=BASE/'candidate-l';out=BASE/'candidate-m';out.mkdir(exist_ok=False)
    cfg=json.loads((src/'configuration.json').read_text('utf8'))
    graph=json.loads((src/'catalog.json').read_text('utf8'))
    before=deepcopy(cfg['skills'])
    cfg['name']='回答质量M · 尊重未定信息与自然承接'
    cfg['skills']['consultation']['instructions']=(
        'Serve the guest current question using the relevant product dimensions and applicable shared terms. '
        'For a full introduction use the introduction method; for a local question answer that part. '
        'Reply in the language of the guest sentence, independently of quoted product names. '
        'A useful answer leads with the travel implication and keeps material conditions, not an account of catalogue work.\n'
        'Interpret the whole conversation and persisted needs. An undecided or declined detail is an answer, '
        'not an empty question to ask again. Preserve it, continue with what can be explored, and revisit only '
        'when the guest changes it or a newly requested action genuinely depends on it. '
        'Information needed for a later quotation need not block or finish every present-day question. '
        'Offer one next step that helps now; it may be a suggestion or simply space to consider, not another question.\n'
        'Check the scope of each conclusion against inspected facts and calculations. A product fitting a date '
        'window says nothing by itself about unverified international travel or personal leave. '
        'Preserve source qualifications and uncertainty in translation; an unknown attribution remains unknown. '
        'Proposals remain proposals with unresolved dependencies. Earlier assistant advice is not evidence. '
        'Explain what can be established and the next relevant check without filling gaps with plausible details.\n'
        'Use a few conversational sentences for ordinary questions; expand for a requested itinerary or comparison. '
        'After a displayed package, add a useful implication rather than repeating the whole package. '
        'Use the contact method for an appropriate continuation and keep helping here either way.'
    )
    cfg['skills']['contact']['instructions']=(
        'Connect continued advisor contact to concrete help the guest already values. In an invitation-enabled '
        'sales mode, after a useful proposal or when the guest wants to compare or discuss it with family, '
        'consider offering to share that itinerary or arrange a specific unresolved quotation through the guest '
        'preferred contact channel. Make an optional invitation understandable and useful: what help, and whether '
        'they want to share a contact method. It does not depend on having every travel detail first.\n'
        'Read actual communication history before inviting. Do not repeat an unaccepted invitation as a closing '
        'habit; continue service here. Refused channel migration or already provided details remain in effect '
        'across new questions and language switches. If the guest initiates a change, assist. '
        'Platform mode stays here; English-advisor mode is guest-led, so offer useful planning here and ask '
        'for email or WhatsApp only when the guest wants that continuation. '
        'An invitation is not external sending, a completed contact or a booking.'
    )
    route=next(e for e in graph['entities'] if e['id']=='jiangnan-5d')
    grade=next(f for f in route['facts'] if f['key']=='accommodation_spec')
    old_grade=deepcopy(grade)
    grade['value']['rating_authority']={'state':'unknown','meaning':
        'The source does not identify who assigned the diamond label. It does not establish supplier self-grading, a booking-platform rating, or official star certification.'}
    changes={'methods_before':before,'methods_after':cfg['skills'],
        'fact_before':old_grade,'fact_after':grade,
        'reason':'L remembered undecided dates but still asked for month repeatedly; hotel answer attributed an unknown rating to supplier self-grading.',
        'scope':'Method replacements, not additional global prohibitions. Clarifies an existing unknown; no new hotel grade or price assertion.'}
    for name,value in [('configuration.json',cfg),('catalog.json',graph),('changes.json',changes)]:
        (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),'utf8')
    print(out)


if __name__=='__main__':main()
