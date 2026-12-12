"""Read-only checks on a single frozen arm. An offline review cannot authorize publication."""
from collections import Counter
from scripts.advisor_results_20261213 import collect, read
from scripts.advisor_validation_20261213 import RISKS

GRADES = ('可用', '可用但可润色', '明显影响接待', '不可接受')


def readiness(manifest, records, reviews):
    cases=[c for c in manifest['cases'] if c['origin']=='authored_branch']
    primary={c['source_conversation_id'] for c in cases}
    expected={(cid,n) for cid in primary for n in ((1,2,3) if cid in RISKS else (1,))}
    reasons=[]
    if (len(primary)!=40 or Counter(c['language'] for c in cases)!={'zh':20,'en':20}
            or sum(len(c['turns'])>1 for c in cases)<12 or sum(c['held_out'] for c in cases)!=8
            or not set(RISKS)<=primary):
        reasons.append('coverage')
    seen=set()
    technical=[]; critical=[]; missing=[]; grades=Counter()
    for r in records:
        pair=(r['case'],r['repeat'])
        if pair in seen:
            raise ValueError('Duplicate record')
        seen.add(pair)
        if r['faults']:
            technical.append(r['label'])
        report=reviews.get(r['label'])
        if (not report or report.get('grade') not in GRADES or report.get('digest')!=manifest['digest']
                or not isinstance(report.get('critical'),bool) or not report.get('reason')):
            missing.append(r['label'])
            continue
        if report['critical'] or report['grade']==GRADES[-1]:
            critical.append(r['label'])
        if pair in expected and pair[1]==1:
            grades[report['grade']]+=1
    passed=sum(grades[g] for g in GRADES[:2])
    if missing: reasons.append('unreviewed_records')
    if expected-seen: reasons.append('incomplete_runs')
    if technical: reasons.append('execution_review')
    if critical: reasons.append('critical_or_unacceptable')
    if passed<36: reasons.append('below_36_or_not_reviewed')
    return dict(distinct_recorded=len(primary & {cid for cid,n in seen if n==1}),
                expected_runs=len(expected), missing_runs=sorted(expected-seen),technical=technical,
                critical=critical, missing_grades=missing, primary_grades=dict(grades),
                reviewed_acceptable=passed, reasons=reasons, release_authorized=False)


def check(folder, reviews):
    return readiness(read(folder/'manifest.json'),collect(folder)['records'],reviews)
