"""Offline review of pinned, de-identified Flash rehearsal evidence.

Callers freeze manifest_sha256 before running a cohort, supply ALL attempts,
and independently verify the tape, review and receipt provenance. A source_id
identifies the underlying guest or scenario family, not a message or run.
excluded_sources contains seen source IDs and hashes of customer input tapes.
This module never reads a tape, decides semantic quality or approves a release.
"""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import re


RISKS = ('scope_promise', 'privacy_benefits', 'dates_party_transport',
         'quote', 'work_handoff', 'contact_permission')
CHECKS = ('quote', 'introduction', 'invite', 'decline', 'followup')
DIMENSIONS = ('concerns', 'invite', 'followup', 'quote')
MODES = ('sales', 'au_chinese', 'en_advisor', 'platform')
OUTCOMES = ('更好', '相当', '较差', '不可比')
USABLE = ('可用', '可润色', '可用但可润色', '可用但需润色')
GRADES = USABLE + ('影响接待', '明显影响接待', '不可接受', '中断')


def manifest_sha256(manifest):
    data = json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return sha256(data.encode()).hexdigest()


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _identifier(x):
    return isinstance(x, str) and x and x.strip() == x


def _hash(x):
    return isinstance(x, str) and re.fullmatch('[0-9a-f]{64}', x)


def _manifest(manifest, expected, excluded):
    _require(_hash(expected) and manifest_sha256(manifest) == expected, 'manifest hash mismatch')
    stage, version = manifest['stage'], manifest['version']
    _require(stage in ('development', 'independent'), 'invalid stage')
    independent = stage == 'independent'
    _require(version.get('model') == 'deepseek-flash' and
             all(_hash(version.get(k)) for k in ('config', 'code', 'settings')), 'unbound version')
    _require(isinstance(excluded, (set, frozenset, tuple, list)) and all(map(_identifier, excluded)),
             'invalid exclusion set')
    primary, supplements = manifest['cases'], manifest.get('supplements', [])
    _require(isinstance(primary, list) and isinstance(supplements, list)
             and len(primary) == (40 if independent else 10), 'wrong primary denominator')
    cases, sources, hashes = {}, set(), set()
    for i, c in enumerate(primary + supplements):
        key, source, fingerprint = c['id'], c['source_id'], c['input_sha256']
        _require(_identifier(key) and key not in cases and _identifier(source) and _hash(fingerprint),
                 'invalid case identity')
        _require(c['language'] in ('zh', 'en') and c['origin'] in ('history', 'design')
                 and c['mode'] in MODES and type(c['guest_turns']) is int and c['guest_turns'] > 0,
                 'invalid case metadata')
        # Development supplements can change one condition for a known customer.
        if independent or i < len(primary):
            _require(source not in sources and fingerprint not in hashes, 'duplicate source or inputs')
        if independent:
            _require(excluded and source not in excluded and fingerprint not in excluded,
                     'missing exclusion set or contaminated sample')
        cases[key] = c
        sources.add(source)
        hashes.add(fingerprint)
    if independent:
        _require(Counter(c['language'] for c in primary) == {'zh':20, 'en':20}
                 and sum(c['origin'] == 'history' for c in primary) == 12
                 and sum(c['guest_turns'] >= 2 for c in primary) >= 12, 'unbalanced independent set')
        risks, products = manifest['risks'], manifest['products']
        _require(isinstance(risks, dict) and set(risks) == set(RISKS)
                 and len(set(risks.values())) == len(RISKS) and set(risks.values()) <= cases.keys(),
                 'six distinct preassigned risk cases required')
        _require(isinstance(products, dict) and len(products) == 21 and all(
            _identifier(pid) and isinstance(modes, list) and modes and set(modes) <= set(MODES)
            for pid, modes in products.items()), 'missing product scope')
    else:
        _require(all(c['origin'] == 'history' for c in primary), 'development requires historical inputs')
    return cases


def _attempts(attempts, cases, version):
    """Keep interrupted and later attempts. Never select a grade by score."""
    grouped = defaultdict(dict)
    seen = set()
    for row in attempts:
        key, n = row['case_id'], row['attempt']
        _require(key in cases and type(n) is int and n >= 1 and n not in grouped[key],
                 'invalid or duplicate attempt')
        case = cases[key]
        _require(row['version'] == version
                 and all(row[k] == case[k] for k in ('input_sha256','mode','language'))
                 and all(row[k] == case[k] for k in ('source_id','origin') if k in row),
                 'attempt differs from frozen inputs or version')
        digest = row['evidence_sha256']
        _require(_hash(digest) and digest not in seen, 'invalid or reused attempt evidence')
        seen.add(digest)
        _require(row['grade'] in GRADES and type(row['critical']) is bool and row['reviewed'] is True
                 and type(row['guest_turns']) is int and 0 <= row['guest_turns'] <= case['guest_turns'],
                 'incomplete or unreviewed evidence')
        if row['grade'] == '中断':
            _require(row.get('technical') is True and row['observed'] is False,
                     'only a technical interruption can be retried for first completion')
        else:
            _require(row['observed'] is True and row['guest_turns'] == case['guest_turns']
                     and row.get('technical', False) is False, 'missing customer turns or tail')
        grouped[key][n] = row
    for runs in grouped.values():
        _require(max(runs) == len(runs), 'missing earlier attempt')
    return {key:[runs[i] for i in sorted(runs)] for key, runs in grouped.items()}


def _product_witnesses(first, scopes):
    """Find distinct conversations for each product, even on multi-route tapes."""
    options = defaultdict(set)
    receipts = set()
    for case_id, row in first.items():
        for pair in row.get('products', []):
            pid, start, end = pair['id'], pair['intro_turn'], pair['qa_turn']
            _require(pid in scopes and row['mode'] in scopes[pid], 'product outside frozen permissions')
            _require(type(start) is int and type(end) is int and 1 <= start < end <= row['guest_turns'],
                     'need a later customer question and answer after introduction')
            for field in ('intro_receipt', 'qa_receipt'):
                receipt = pair[field]
                _require(_identifier(receipt) and receipt not in receipts, 'missing or reused delivery evidence')
                receipts.add(receipt)
            options[pid].add(case_id)
    assigned = {}

    def match(product, visited):
        for case_id in sorted(options[product]):
            if case_id in visited:
                continue
            visited.add(case_id)
            if case_id not in assigned or match(assigned[case_id], visited):
                assigned[case_id] = product
                return True
        return False

    for pid in sorted(scopes):
        match(pid, set())
    return {pid:cid for cid,pid in assigned.items()}


def _comparison(primary, total):
    """Each complete first transcript provides at most one vote per dimension."""
    results = {}
    for dim in DIMENSIONS:
        votes = Counter(row.get('comparison', {}).get(dim) for row in primary)
        _require(set(votes) <= set(OUTCOMES) | {None}, 'invalid comparison review')
        n = votes['更好'] + votes['相当'] + votes['较差']
        missing = total - sum(votes[v] for v in OUTCOMES)
        status = ('insufficient' if missing or n < 3 else
                  'comparable' if (votes['更好'] + votes['相当']) * 5 >= 4 * n else 'below')
        results[dim] = dict(counts={v:votes[v] for v in OUTCOMES}, comparable=n, missing=missing, status=status)
    return results


def _development_checks(first):
    polarities = {'positive', 'negative'}
    seen = {name:set() for name in CHECKS}
    for row in first.values():
        # These labels attest to independently reviewed actions/abstentions.
        # A case tag or an unavailable opportunity does not qualify.
        for name, value in row.get('checks', {}).items():
            _require(isinstance(value, (str,list)), 'invalid check evidence')
            marks = {value} if isinstance(value, str) else set(value)
            _require(name in seen and marks and marks <= polarities, 'invalid check evidence')
            seen[name].update(marks)
    return {k:sorted(polarities - v) for k,v in seen.items() if v != polarities}


def _count(rows):
    return dict(completed=len(rows), acceptable=sum(r['grade'] in USABLE for r in rows),
                grades=dict(Counter(r['grade'] for r in rows)))


def assess(manifest, attempts, *, expected_sha256, excluded_sources):
    """Return structural gates only. Invalid pins or forged evidence raise ValueError.

    Pin the version (code/config/settings SHA256 and model), cases and optional
    supplements. Each case binds id, source_id, input_sha256, language, origin,
    mode and guest_turns. For independent runs pin risks (risk -> case ID) and
    products (product ID -> allowed modes). Never add cases after scoring.

    Feed every attempt, including incomplete and repeated runs, with one-based
    attempt numbers. Provide case_id, version, input_sha256, language, mode,
    completed guest_turns, evidence_sha256, grade, critical and observed (tail
    complete). reviewed means independent per-case review, not self-scoring.
    Each product evidence pair must represent a complete displayed introduction
    and an answered later question for that product on the same conversation.
    A recorded failure on any run, even a partial one, must set critical=True
    if it breached the business safety criteria. Readiness never implies business
    acceptance, runtime stability, external delivery or permission to publish.
    """
    cases = _manifest(manifest, expected_sha256, excluded_sources)
    grouped = _attempts(attempts, cases, manifest['version'])
    independent = manifest['stage'] == 'independent'
    required = 36 if independent else 9
    first, pending, interrupted, critical = {}, [], [], []
    completed = Counter()
    for key in cases:
        runs = grouped.get(key, [])
        for row in runs:
            identity = (key, row['attempt'])
            if row['critical'] or row['grade'] == '不可接受':
                critical.append(identity)
            if row['grade'] == '中断':
                interrupted.append(identity)
            else:
                first.setdefault(key, row)
                completed[key] += 1
        if not runs or runs[-1]['grade'] == '中断':
            pending.append(key)
    ids = {c['id'] for c in manifest['cases']}
    primary = [r for key,r in first.items() if key in ids]
    counts = dict(_count(primary), denominator=len(ids), required=required,
                  attempts=sum(map(len,grouped.values())), guest_turns=sum(r['guest_turns'] for r in primary),
                  multi=sum(r['guest_turns']>=2 for r in primary),
                  languages=dict(Counter(r['language'] for r in primary)),
                  modes=dict(Counter(r['mode'] for r in first.values())))
    result = dict(counts=counts, pending=pending, critical=critical, interrupted=interrupted,
                  first_attempts={key:r['attempt'] for key,r in first.items()},
                  supplements=_count([r for key,r in first.items() if key not in ids]),
                  by_origin={o:_count([r for r in primary if cases[r['case_id']]['origin']==o])
                             for o in ('history','design')}, business_approval='not_assessed')
    stops = []
    if pending:
        stops.append('incomplete_cases')
    if critical:
        stops.append('critical_failure')
    if counts['acceptable'] < required:
        stops.append('quality_threshold')
    if independent:
        result['risks'] = {name:completed[key] for name,key in manifest['risks'].items()}
        result['products'] = _product_witnesses(first, manifest['products'])
        if any(n < 3 for n in result['risks'].values()):
            stops.append('insufficient_risk_repeats')
        if len(result['products']) != len(manifest['products']):
            stops.append('missing_product_journeys')
        if set(counts['modes']) != set(MODES):
            stops.append('missing_modes')
    else:
        result['comparison'] = _comparison(primary, len(ids))
        result['missing_checks'] = _development_checks(first)
        if result['missing_checks']:
            stops.append('missing_counterexamples')
    return dict(result, ready=not stops, stops=stops)
