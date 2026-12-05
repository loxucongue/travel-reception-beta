"""Release review uses recorded independent case decisions, not model scores."""
from beta.db import Record


def reviewed_metrics(db, evaluation):
    cases=evaluation.payload.get('cases',[])
    if not cases:raise ValueError('No completed cases to review')
    seen=set();accepted=0;critical=0
    for case in cases:
        key=(case['case_id'],case['repeat'])
        if key in seen:raise ValueError('Duplicate case results require a new evaluation')
        seen.add(key)
        if case.get('failure') or not case.get('dialogue') or not case.get('model_assessment'):
            raise ValueError('Incomplete case evidence must be rerun')
        verdict=case.get('human_assessment') or {}
        review=db.get(Record,verdict.get('review_id',''))
        if (not review or review.kind!='evaluation_review' or review.owner!=evaluation.id
                or (review.payload.get('case_id'),review.payload.get('repeat'))!=key
                or any(verdict.get(k)!=review.payload.get(k) for k in
                       ('acceptable','critical_failure','reason','reviewer'))):
            raise ValueError('Every case requires its own recorded independent review')
        if type(verdict.get('acceptable')) is not bool or type(verdict.get('critical_failure')) is not bool:
            raise ValueError('Invalid case review decision')
        critical+=int(verdict['critical_failure'])
        accepted+=int(verdict['acceptable'] and not verdict['critical_failure'])
    return {'acceptance_rate':accepted/len(cases),'critical_failures':critical,
            'human_reviewed_cases':len(cases)}


def reviewed_pass(db, evaluation):
    p=evaluation.payload
    if not (p.get('eligible') is True and p.get('business_review')=='approved'
            and p.get('complete_suite') and p.get('held_out_completed')):
        return False
    try:metrics=reviewed_metrics(db,evaluation)
    except ValueError:return False
    return metrics['critical_failures']==0 and metrics['acceptance_rate']>=.9
