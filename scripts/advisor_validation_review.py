"""Check every preserved attempt before reserving a new development phase."""
from pathlib import Path
from collections import Counter

from scripts.advisor_integrity_checks_view import attempt_paths, verified_batch
from scripts.advisor_integrity_metrics import verify_attempt
from scripts.advisor_replay_matrix import code_fingerprint
from scripts.advisor_quality_cycle import read, require, hashed
from scripts.advisor_validation_ledger import WORK, CAPS
from scripts.advisor_validation import BASELINE, HISTORY, F_CONFIG, F_CODE


def batches(stage):
    return sorted(p for p in (WORK/stage).iterdir() if p.is_dir() and (p/'D/manifest.json').is_file())


def reviews_for(stage):
    notes = read(WORK/stage/'reviews.json')
    result = []
    for folder in batches(stage):
        manifest, _, _ = verified_batch(folder)
        code = code_fingerprint(folder, manifest)
        cases = {c['source_conversation_id']:c for c in manifest['cases']}
        snap = read(folder/'candidate.json')
        if stage == 'baseline':
            require(code == F_CODE and snap['digest'] == F_CONFIG, 'Baseline changed')
        for p in attempt_paths(folder):
            cid = int(p.stem.split('-')[0])
            note = notes[folder.name+'/'+p.stem]
            attempt = verify_attempt(p, cases[cid], snap, note)
            require(type(note.get('critical')) is bool and
                    (note['grade'] != '不可接受' or note['critical']), 'Flag critical reviews')
            tape = read(p)
            require(tape.get('failure') or attempt['observed'], 'Include the scheduled lifecycle')
            bounded = [r.get('source_turn') for r in tape['dialogue']
                       if r.get('metrics',{}).get('completion_scope') == 'budget_limited']
            require(not bounded or note['grade'] not in ('可用','可润色'), 'Limited answer graded as success')
            result.append({**attempt, 'sha256':hashed(p), 'runtime':code,'path':p,
                           'critical':note['critical'],'evidence':note,'bounded':bounded})
    require(result and len(result)==len(notes) and {r['key'] for r in result}==set(notes), 'Orphan reviews')
    return result


def stage_gate(stage, rows, required):
    """Use the first complete run per input on a single final candidate.
    Neither interrupted runs nor earlier revisions disappear from the report.
    """
    require(rows, 'Need attempt evidence')
    last = rows[-1]
    first = {}
    for row in rows:
        if (row['version'],row['runtime']) != (last['version'],last['runtime']):
            continue
        require(not row['critical'] and row['grade'] != '不可接受', 'Critical issue on same version')
        if row['observed']:
            first.setdefault(row['cid'], row)
    require(set(required) <= first.keys(), f'{stage} lacks complete evidence')
    require(all(first[cid]['grade'] in ('可用','可润色') for cid in required), 'Unresolved evidence')
    return first


def require_pass(stage):
    from scripts.advisor_validation_revision import PAIRS, SALES
    order = list(CAPS)
    i = order.index(stage)
    require(i > 0, 'Missing preceding stage')
    previous = order[i-1]
    settled = read(WORK/previous/'settlement.json')
    require(settled['status'] == 'settled_allocation' and
            0 <= settled['cost_and_reservations_cny'] <= CAPS[previous], 'Unsettled')
    rows = reviews_for(previous)
    if stage == 'facts':
        require({r['cid'] for r in rows} == set(BASELINE), 'Check all four F replays')
        return
    # An explicit decision binds the last trial and reviewers' complete notes.
    decision = read(WORK/previous/'decision.json')
    if stage=='repair':
        require(previous=='facts' and decision.get('expand') is False
                and decision.get('unresolved_critical') is True
                and decision.get('review_sha256')==hashed(WORK/previous/'reviews.json')
                and decision['runtime']==rows[-1]['runtime'] and decision['version']==rows[-1]['version'],
                'Check earlier failed decision before limited repair')
        return
    expected = PAIRS+BASELINE if previous in ('facts','repair') else SALES
    require(decision.get('expand') is True and decision['review_sha256'] == hashed(WORK/previous/'reviews.json')
            and decision['runtime'] == rows[-1]['runtime'] and decision['version'] == rows[-1]['version']
            and decision.get('reasons') and not decision.get('unresolved_critical'),
            'Need reviewed permission for this exact evidence')
    return stage_gate(previous, rows, expected)


if __name__ == '__main__':
    import sys
    for name in sys.argv[1:]:
        rows = reviews_for(name)
        print(name, len(rows), 'grades',dict(Counter(r['grade'] for r in rows)),
              'critical', [r['key'] for r in rows if r['critical']])
